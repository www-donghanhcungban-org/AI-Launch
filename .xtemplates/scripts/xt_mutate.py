"""Đột biến AST bằng stdlib: lệnh `xt.py mutate-guard` (T-3655, AUD-TEST-051) và bộ đo mutation cho hàm thuần critical
(T-5410, SPEC-deterministic-engineering DE-I06/DE-I11).

`mutate-guard` chuyển nguyên từ `xt.py` (trần dòng), contract không đổi: exit 0 khi mọi mutant bị giết, 1 khi còn mutant
sống, 2 khi không có chỗ đột biến hoặc bộ test đỏ/treo lúc chưa đột biến; mutant treo hay bộ chạy lỗi đều tính là bị giết.
`measure` chạy SONG SONG với contract đó (không thay): mỗi mutant một tiến trình con `python3 xt_mutate.py <spec JSON>`,
kết quả tách `killed`/`survived`/`timeout`/`error` (lỗi bộ chạy: mutant hay module test không nạp được, không có test nào
chạy, tiến trình con chết với mã lạ). Điểm = killed / (killed + survived); `legacy` ghi lại cách contract cũ tính.
`mutate-guard --changed-since REF` (chỉ chỗ nằm trên dòng đổi của các tệp trọng yếu, `CRITICAL`) và `--sample N` (lấy mẫu
có hạt giống trên cả guard, kể cả mức module) dùng cùng tiến trình con của `measure` (T-5822): chỉ báo cáo (exit 0; `--strict`
mới exit 1), có trần `--budget` giây và nói còn bao nhiêu đột biến chưa xét.
Kết quả và đề xuất: `docs/ops/MUTATION-POLICY-PILOT.md`. Module không import xt (nhận `core` khi đăng ký lệnh).
"""

from __future__ import annotations

import argparse
import ast
import concurrent.futures
import io
import json
import os
import random
import re
import subprocess
import sys
import time
import types
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any, Final, NamedTuple

Word = str | bool  # hằng được thay: chữ quyết định hoặc bool
# --- mutate-guard (T-3655, AUD-TEST-051): coverage 100 % chưa chứng minh test bắt được đổi CHÍNH SÁCH của guard ---------
MUTATE_FUNCS = ("decide", "policy_action", "apply_policy", "_strict_why")
MUTATE_TESTS = ("tests.test_guard_corpus", "tests.test_guard_strict", "tests.test_guard_audit1019")
# Chữ quyết định của guard → chữ thay: `deny/ask/allow` → `""`, `""` → `"deny"`.
GUARD_SWAPS: Final[Mapping[Word, Word]] = {"deny": "", "ask": "", "allow": "", "": "deny"}
MUTATE_FLIP: dict[type, type] = {
    ast.And: ast.Or,
    ast.Or: ast.And,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
}

# --- đo mutation hàm thuần critical (T-5410): quyết định merge của `xt_merge_actor` (T-5407) -----------------------------
POLICY_FUNCS = ("check_verdict", "hold_stale", "actor_of")
# Verdict/bên merge → giá trị khác cùng miền; bool đảo. Khoá dict (`verdict`, `eligible`…) không đột biến.
POLICY_SWAPS: Final[Mapping[Word, Word]] = {
    "merge": "human",
    "wait": "human",
    "human": "merge",
    "session": "steward",
    "steward": "session",
    True: False,
    False: True,
}
SWAPS: Final[Mapping[str, Mapping[Word, Word]]] = {"guard": GUARD_SWAPS, "policy": POLICY_SWAPS}
EVERYWHERE = "*"  # tên hàm: đột biến cả tệp, gồm mức module
# Tệp trọng yếu của lượt theo dòng đổi: (bảng thay, bộ test). Thêm tệp thì thêm cả `paths` của mutation.yml.
CRITICAL: Final[Mapping[str, tuple[str, tuple[str, ...]]]] = {
    ".claude/hooks/guard.py": ("guard", MUTATE_TESTS),
    "scripts/xt_merge_actor.py": (
        "policy",
        ("tests.test_policy_types", "tests.test_policy_properties", "tests.test_merge_actor"),
    ),
    "scripts/xt_policy_types.py": ("policy", ("tests.test_policy_types", "tests.test_policy_properties")),
    "scripts/xt_review_claim.py": ("policy", ("tests.test_review_claim",)),
    "scripts/xt_review_ceiling.py": ("policy", ("tests.test_review_ceiling_strict", "tests.test_xt_tiers")),
}
SCOPED_BUDGET = 900.0  # giây, trần mặc định của lượt theo dòng đổi và lấy mẫu
HUNK_RE = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", re.M)
OUTCOMES: Final = ("killed", "survived", "timeout", "error")
SURVIVED, KILLED, RUNNER_ERROR = 0, 1, 3  # mã thoát của tiến trình con `main`


class MutationInputError(Exception):
    """Không đo được: không có chỗ đột biến, hoặc bộ test không xanh khi chưa đột biến."""


class GuardMutator(ast.NodeTransformer):
    """Đột biến chính sách trong các hàm `funcs` (kể cả hàm lồng): hằng chữ/bool có trong `swaps` → giá trị thay (mặc định
    chữ quyết định của guard, `GUARD_SWAPS`), bỏ `not`, đảo `and↔or`, `==↔!=`, `in↔not in`, `is↔is not`. `target` = thứ
    tự chỗ đột biến được áp (−1 = chỉ đếm); `sites` = mô tả từng chỗ theo thứ tự duyệt — lần đếm và lần áp duyệt cùng thứ
    tự nên số khớp nhau."""

    def __init__(self, funcs: Sequence[str], target: int = -1, swaps: Mapping[Word, Word] = GUARD_SWAPS) -> None:
        self.funcs, self.target, self.depth, self.swaps = set(funcs), target, int(EVERYWHERE in funcs), swaps
        self.sites: list[str] = []
        self.spans: list[range] = []  # dòng của từng chỗ, cùng thứ tự `sites`

    def _site(self, node: ast.AST, desc: str, make: Callable[[], ast.AST]) -> ast.AST:
        self.sites.append(f"dòng {getattr(node, 'lineno', 0)}: {desc}")
        first = getattr(node, "lineno", 0)
        self.spans.append(range(first, (getattr(node, "end_lineno", None) or first) + 1))
        return ast.copy_location(make(), node) if len(self.sites) - 1 == self.target else node

    def _swap(self, value: object) -> Word | None:
        """Giá trị thay của hằng `value`; chỉ chữ và bool (`1 == True` nên số nguyên không được tra bảng)."""
        if not isinstance(value, (str, bool)) or value not in self.swaps:
            return None
        return self.swaps[value]

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        inside = int(node.name in self.funcs)
        self.depth += inside
        self.generic_visit(node)
        self.depth -= inside
        return node

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        new = self._swap(node.value) if self.depth else None
        if new is None:
            return node
        return self._site(node, f"{node.value!r} → {new!r}", lambda: ast.Constant(new))

    def visit_UnaryOp(self, node: ast.UnaryOp) -> ast.AST:
        self.generic_visit(node)
        if not self.depth or not isinstance(node.op, ast.Not):
            return node
        return self._site(node, "bỏ `not`", lambda: node.operand)

    def visit_BoolOp(self, node: ast.BoolOp) -> ast.AST:
        self.generic_visit(node)
        flip = MUTATE_FLIP[type(node.op)]
        if not self.depth:
            return node
        return self._site(node, f"{type(node.op).__name__} → {flip.__name__}", lambda: ast.BoolOp(flip(), node.values))

    def visit_Compare(self, node: ast.Compare) -> ast.AST:
        self.generic_visit(node)
        flip = MUTATE_FLIP.get(type(node.ops[0]))
        if not self.depth or flip is None or len(node.ops) != 1:
            return node
        op = flip
        return self._site(
            node,
            f"{type(node.ops[0]).__name__} → {op.__name__}",
            lambda: ast.Compare(node.left, [op()], node.comparators),
        )


def _install_mutant(path: Path, mutator: GuardMutator) -> None:
    """Nạp `path` đã đột biến làm module `<tên file>` (test `import <tên>` nhận bản này)."""
    tree = mutator.visit(ast.parse(path.read_text(encoding="utf-8"), str(path)))
    mod = types.ModuleType(path.stem)
    mod.__file__ = str(path)
    sys.modules[path.stem] = mod
    exec(compile(ast.fix_missing_locations(tree), str(path), "exec"), mod.__dict__)


def _mutant_run(guard: Path, funcs: Sequence[str], target: int, tests: Sequence[str], root: Path) -> int:
    """MỘT mutant trong tiến trình này: nạp guard đã đột biến làm module `<tên file>` (test `import guard` nhận bản này)
    rồi chạy `tests`; 0 = test vẫn xanh (mutant SỐNG), 1 = test đỏ (bị giết)."""
    import unittest  # chỉ tiến trình con của mutate-guard cần

    _install_mutant(guard, GuardMutator(funcs, target))
    sys.path[:0] = [str(root), str(guard.parent)]
    suite = unittest.defaultTestLoader.loadTestsFromNames(list(tests))
    return 0 if unittest.TextTestRunner(stream=io.StringIO(), failfast=True).run(suite).wasSuccessful() else 1


def _mutant_outcome(cmd: list[str], root: Path, timeout: float) -> str:
    try:
        r = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return "timeout"  # tính là bị giết (test treo khi chính sách đổi — vẫn là phát hiện)
    return "survived" if r.returncode == 0 else "killed"


def cmd_mutate_guard(core: ModuleType, args: argparse.Namespace) -> int:
    """`mutate-guard`: đột biến chính sách của guard, mỗi mutant một tiến trình con chạy bộ test guard. Exit 0 khi mọi
    mutant bị giết; 1 khi còn mutant sống (test chưa khoá hành vi đó); 2 khi không có chỗ đột biến hoặc bộ test đỏ ngay
    khi chưa đột biến. Chỉ stdlib (thay mutmut — spike 2026-10-26 không chấm được, `docs/archive/ops/MUTATION-2026-10-26.md`)."""
    base = core.project_dir()
    guard = Path(args.guard) if args.guard else base / ".claude" / "hooks" / "guard.py"
    funcs, tests = [f for f in args.functions.split(",") if f], [t for t in args.tests.split(",") if t]
    if args.run_one is not None:
        return _mutant_run(guard.resolve(), funcs, args.run_one, tests, base)
    if args.changed_since is not None or args.sample is not None:
        return _cmd_scoped(base, guard, tests, args)
    counter = GuardMutator(funcs)
    counter.visit(ast.parse(guard.read_text(encoding="utf-8"), str(guard)))
    sites = counter.sites
    if not sites:
        print(f"mutate-guard: không có chỗ đột biến trong {', '.join(funcs)} của {guard}", file=sys.stderr)
        return 2
    if args.list:
        print("\n".join(f"{i:3}  {s}" for i, s in enumerate(sites)))
        return 0
    head = [sys.executable, core.self_entry(), "mutate-guard", "--guard", str(guard.resolve())]
    head += ["--functions", ",".join(funcs), "--tests", ",".join(tests), "--run-one"]
    if _mutant_outcome([*head, "-1"], base, args.timeout) != "survived":
        print("mutate-guard: bộ test đỏ hoặc treo khi CHƯA đột biến — sửa test trước", file=sys.stderr)
        return 2
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs or os.cpu_count() or 2)) as pool:
        outcomes = list(pool.map(lambda i: _mutant_outcome([*head, str(i)], base, args.timeout), range(len(sites))))
    alive = [s for s, o in zip(sites, outcomes) if o == "survived"]
    if args.json:
        print(json.dumps({"guard": str(guard), "mutants": len(sites), "survived": alive, "outcomes": outcomes}))
    else:
        print(f"mutate-guard: {len(sites)} mutant · giết {len(sites) - len(alive)} · sống {len(alive)}")
        print("\n".join(f"  ✗ sống — {s}" for s in alive))
    return 1 if alive else 0


def add_parsers(sub: Any, core: ModuleType) -> None:
    pmg = sub.add_parser(
        "mutate-guard", help="đột biến chính sách guard, chạy bộ test guard mỗi mutant — exit 1 khi còn mutant sống"
    )
    pmg.add_argument("--guard", help="file guard (mặc định .claude/hooks/guard.py của dự án)")
    pmg.add_argument("--functions", default=",".join(MUTATE_FUNCS), help="hàm được đột biến, cách nhau dấu phẩy")
    pmg.add_argument("--tests", default=",".join(MUTATE_TESTS), help="tên test unittest, cách nhau dấu phẩy")
    pmg.add_argument("--jobs", type=int, help="số mutant song song (mặc định: theo số nhân)")
    pmg.add_argument("--timeout", type=float, default=300, help="giây tối đa mỗi mutant (quá = bị giết)")
    pmg.add_argument("--list", action="store_true", help="chỉ liệt kê chỗ đột biến")
    pmg.add_argument("--json", action="store_true", help="in JSON {guard, mutants, survived, outcomes}")
    scope = pmg.add_mutually_exclusive_group()
    scope.add_argument("--changed-since", metavar="REF", help="chỉ dòng đổi so với REF trong các tệp trọng yếu")
    scope.add_argument("--sample", type=int, metavar="N", help="lấy mẫu N chỗ trên cả guard")
    pmg.add_argument("--seed", type=int, help="hạt giống của --sample (mặc định: theo giờ, luôn in ra)")
    pmg.add_argument("--budget", type=float, default=SCOPED_BUDGET, help="trần giây của --changed-since/--sample")
    pmg.add_argument("--strict", action="store_true", help="--changed-since/--sample: exit 1 khi còn mutant sống")
    pmg.add_argument("--run-one", type=int, help=argparse.SUPPRESS)  # tiến trình con: một mutant (−1 = gốc)
    pmg.set_defaults(fn=lambda a: cmd_mutate_guard(core, a))


# --- đo song song (T-5410) ------------------------------------------------------------------------------------------------


def run_one(
    target: Path, funcs: Sequence[str], index: int, tests: Sequence[str], root: Path, swaps: str = "policy"
) -> int:
    """MỘT mutant (−1 = gốc) của bộ đo trong tiến trình này: `SURVIVED` khi test xanh, `KILLED` khi đỏ, `RUNNER_ERROR`
    khi mutant hay module test không nạp được hoặc không test nào chạy (không kết luận được về mutant)."""
    import unittest  # chỉ tiến trình con cần

    sys.path[:0] = [str(root), str(target.parent)]
    loader = unittest.TestLoader()
    try:
        _install_mutant(target, GuardMutator(funcs, index, SWAPS[swaps]))
        suite = loader.loadTestsFromNames(list(tests))
    except BaseException:  # lỗi lúc import; `sys.exit` của mutant mức module không được thành mã 0 = "sống"
        return RUNNER_ERROR
    if loader.errors:
        return RUNNER_ERROR
    result = unittest.TextTestRunner(stream=io.StringIO(), failfast=True).run(suite)
    if not result.testsRun:
        return RUNNER_ERROR
    return SURVIVED if result.wasSuccessful() else KILLED


def main(argv: Sequence[str]) -> int:
    """Tiến trình con của `measure`: `argv[0]` là spec JSON {target, funcs, index, tests, root, swaps?}; lỗi bất kỳ ở đây (spec
    hỏng…) là lỗi bộ chạy, không phải mutant bị giết."""
    try:
        spec: dict[str, Any] = json.loads(argv[0])
        return run_one(
            Path(spec["target"]),
            spec["funcs"],
            spec["index"],
            spec["tests"],
            Path(spec["root"]),
            spec.get("swaps", "policy"),
        )
    except Exception:
        return RUNNER_ERROR


def _outcome(cmd: list[str], root: Path, timeout: float) -> str:
    try:
        r = subprocess.run(
            cmd, cwd=root, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired:
        return "timeout"
    return {SURVIVED: "survived", KILLED: "killed"}.get(r.returncode, "error")


def summarize(
    target: Path, funcs: Sequence[str], tests: Sequence[str], sites: Sequence[str], outcomes: Sequence[str]
) -> dict[str, Any]:
    """Báo cáo đo: số theo loại, điểm trên mutant có kết luận (None khi không có), và `legacy` = cách `mutate-guard` tính
    (mọi kết quả khác `survived` là bị giết; exit 1 khi còn mutant sống)."""
    by = {kind: [s for s, o in zip(sites, outcomes) if o == kind] for kind in OUTCOMES}
    killed, alive = len(by["killed"]), len(by["survived"])
    return {
        "target": str(target),
        "functions": list(funcs),
        "tests": list(tests),
        "mutants": len(sites),
        "killed": killed,
        "survived": by["survived"],
        "timeout": by["timeout"],
        "error": by["error"],
        "score": round(killed / (killed + alive), 4) if killed + alive else None,
        "legacy": {"killed": len(sites) - alive, "survived": alive, "exit": 1 if alive else 0},
    }


def measure(
    target: Path, funcs: Sequence[str], tests: Sequence[str], root: Path, timeout: float, jobs: int
) -> dict[str, Any]:
    """Đo mutation của `funcs` trong `target` bằng bộ test `tests` (tên unittest, nạp từ `root`); song song `jobs`
    tiến trình con, mỗi cái tối đa `timeout` giây. Văng `MutationInputError` khi không đo được."""
    counter = GuardMutator(funcs, swaps=POLICY_SWAPS)
    counter.visit(ast.parse(target.read_text(encoding="utf-8"), str(target)))
    if not counter.sites:
        raise MutationInputError(f"không có chỗ đột biến trong {', '.join(funcs)} của {target}")
    spec = {"target": str(target.resolve()), "funcs": list(funcs), "tests": list(tests), "root": str(root)}
    head = [sys.executable, str(Path(__file__).resolve())]

    def run(index: int) -> str:
        return _outcome([*head, json.dumps({**spec, "index": index})], root, timeout)

    if (baseline := run(-1)) != "survived":
        raise MutationInputError(f"bộ test không xanh khi chưa đột biến: {baseline}")
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        outcomes = list(pool.map(run, range(len(counter.sites))))
    return summarize(target, funcs, tests, counter.sites, outcomes)


def render(report: Mapping[str, Any]) -> str:
    score = "—" if report["score"] is None else f"{report['score']:.2f}"
    lines = [
        f"mutation {Path(report['target']).name} ({', '.join(report['functions'])}): {report['mutants']} mutant ·"
        f" giết {report['killed']} · sống {len(report['survived'])} · treo {len(report['timeout'])} ·"
        f" lỗi bộ chạy {len(report['error'])} · điểm {score}"
    ]
    for kind, label in (("survived", "sống"), ("timeout", "treo"), ("error", "lỗi bộ chạy")):
        lines += [f"  ✗ {label} — {s}" for s in report[kind]]
    return "\n".join(lines)


# --- theo dòng đổi và lấy mẫu (T-5822) ---------------------------------------------------------------------------------


class Pick(NamedTuple):
    """Một đột biến được chọn: tệp, bảng thay, bộ test, thứ tự chỗ trong tệp và nhãn để báo."""

    path: Path
    swaps: str
    tests: tuple[str, ...]
    site: int
    label: str


def _sites(path: Path, swaps: str) -> GuardMutator:
    counter = GuardMutator([EVERYWHERE], swaps=SWAPS[swaps])
    counter.visit(ast.parse(path.read_text(encoding="utf-8"), str(path)))
    return counter


def _picks(path: Path, label: str, swaps: str, tests: tuple[str, ...], counter: GuardMutator) -> list[Pick]:
    return [Pick(path, swaps, tests, i, f"{label}: {site}") for i, site in enumerate(counter.sites)]


def changed_lines(root: Path, ref: str, rel: str) -> set[int]:
    """Dòng của `rel` (bản đang có) đổi so với gốc chung với `ref`; hunk chỉ xoá tính hai dòng sát chỗ xoá."""
    if ref.startswith("-"):
        raise MutationInputError(f"ref không hợp lệ: {ref}")
    cmd = ["git", "diff", "--merge-base", "--unified=0", "--no-color", "--no-ext-diff", "--no-textconv", ref, "--", rel]
    try:
        done = subprocess.run(cmd, cwd=root, capture_output=True, text=True, errors="replace", check=False, timeout=60)
    except subprocess.TimeoutExpired as exc:
        raise MutationInputError(f"git diff với {ref} quá {exc.timeout:g} s") from exc
    if done.returncode != 0:
        raise MutationInputError(f"git diff với {ref} thất bại: {done.stderr.strip()}")
    lines: set[int] = set()
    for start, count in HUNK_RE.findall(done.stdout):
        first, size = int(start), int(count or 1)
        lines.update(range(first, first + size) if size else (first, first + 1))
    return lines


def _changed_picks(root: Path, ref: str) -> tuple[list[Pick], int]:
    """(đột biến trên dòng đổi, tổng số chỗ của các tệp có đổi)."""
    picks: list[Pick] = []
    total = 0
    for rel, (swaps, tests) in CRITICAL.items():
        lines = changed_lines(root, ref, rel)
        if not lines or not (root / rel).is_file():
            continue
        counter = _sites(root / rel, swaps)
        total += len(counter.sites)
        every = _picks(root / rel, rel, swaps, tests, counter)
        picks += [p for p, span in zip(every, counter.spans) if not lines.isdisjoint(span)]
    return picks, total


def _sample_picks(guard: Path, tests: tuple[str, ...], size: int, seed: int) -> tuple[list[Pick], int]:
    if size < 1:
        raise MutationInputError("--sample phải từ 1")
    every = _picks(guard, guard.name, "guard", tests, _sites(guard, "guard"))
    if not every:
        raise MutationInputError(f"không có chỗ đột biến trong {guard}")
    return random.Random(seed).sample(every, min(size, len(every))), len(every)


def examine(picks: Sequence[Pick], root: Path, timeout: float, jobs: int, deadline: float) -> list[str | None]:
    """Kết quả từng đột biến; None = chưa xét vì hết giờ (kể cả lượt bị trần thời gian cắt: không tính là bị giết).
    Mỗi tệp chạy bộ test khi CHƯA đột biến trước; không xanh → `MutationInputError`."""

    def run(job: tuple[Pick, int]) -> str | None:
        pick, index = job
        left = deadline - time.monotonic()
        if left <= 0:
            return None
        spec = {"target": str(pick.path), "funcs": [EVERYWHERE], "index": index, "tests": list(pick.tests)}
        spec |= {"root": str(root), "swaps": pick.swaps}
        head = [sys.executable, str(Path(__file__).resolve())]
        outcome = _outcome([*head, json.dumps(spec)], root, min(timeout, left))
        return None if outcome == "timeout" and left < timeout else outcome

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        bases = list({(p.path, p.tests): p for p in picks}.values())
        for pick, baseline in zip(bases, pool.map(run, [(p, -1) for p in bases])):
            if baseline not in ("survived", None):
                raise MutationInputError(f"bộ test của {pick.path.name} không xanh khi chưa đột biến: {baseline}")
        return list(pool.map(run, [(p, p.site) for p in picks]))


def render_scoped(report: Mapping[str, Any]) -> str:
    lines = [
        f"mutate-guard ({report['scope']}): {report['mutants']} đột biến · đã xét {report['mutants'] - report['unvisited']}"
        f" · giết {report['killed']} · sống {len(report['survived'])} · treo {len(report['timeout'])}"
        f" · lỗi bộ chạy {len(report['error'])} (tệp có {report['sites']} chỗ)"
    ]
    for kind, label in (("survived", "sống"), ("timeout", "treo"), ("error", "lỗi bộ chạy")):
        lines += [f"  ✗ {label} — {s}" for s in report[kind]]
    if report["unvisited"]:
        lines.append(f"⏱ hết giờ ({report['budget']:g} s): còn {report['unvisited']} đột biến chưa xét")
    return "\n".join(lines)


def _cmd_scoped(root: Path, guard: Path, tests: Sequence[str], args: argparse.Namespace) -> int:
    """Lượt theo dòng đổi hoặc lấy mẫu: chỉ báo cáo; 2 khi đầu vào sai hay bộ test đỏ sẵn."""
    deadline = time.monotonic() + args.budget
    seed = None
    try:
        if args.sample is None:
            scope = f"dòng đổi so với {args.changed_since}"
            picks, total = _changed_picks(root, args.changed_since)
        else:
            seed = int(time.time()) if args.seed is None else args.seed
            scope = f"mẫu {args.sample}, hạt giống {seed}"
            print(f"mutate-guard: {scope}", flush=True)  # còn trong log kể cả khi job bị cắt
            picks, total = _sample_picks(guard.resolve(), tuple(tests), args.sample, seed)
        outcomes = examine(picks, root, args.timeout, args.jobs or os.cpu_count() or 2, deadline)
    except MutationInputError as exc:
        print(f"mutate-guard: {exc}", file=sys.stderr)
        return 2
    by = {kind: [p.label for p, o in zip(picks, outcomes) if o == kind] for kind in OUTCOMES}
    report = {
        "scope": scope,
        "seed": seed,
        "budget": args.budget,
        "sites": total,
        "mutants": len(picks),
        "selected": [p.label for p in picks],
        "unvisited": outcomes.count(None),
        **by,
        "killed": len(by["killed"]),
    }
    print(json.dumps(report, ensure_ascii=False) if args.json else render_scoped(report))
    return 1 if args.strict and by["survived"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
