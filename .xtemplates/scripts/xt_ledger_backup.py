"""T-5841: sao lưu và dựng lại sổ máy `.autopilot/`.

Sổ bị gitignore và riêng mỗi worktree nên `git worktree remove` xoá luôn. Bản sao nằm ở `<git-common-dir>/xt-ledger-backup/`:
chung cho mọi worktree, còn lại sau khi gỡ worktree, không bao giờ lên git, cùng vùng tin cậy với repo (thư mục 0700, tệp
0600) và guard đã cấm agent ghi tay vào thư mục git. Không sống sót khi xoá cả bản clone. Không có tuỳ chọn chỗ lưu hay tệp
nguồn tuỳ ý: chỉ đọc sổ ở gốc worktree thật và chỉ dựng từ kho này, nên không thành đường đưa bằng chứng tự viết vào sổ.

`backup [--root W | --all]` · `list` · `check [--root W]` (thoát 1: sổ chưa có bản sao, chạy trước `git worktree remove`) ·
`restore [--root W] [--snapshot KHOÁ/ID] [--overwrite]`. Thoát 2 khi không đọc/ghi được đầu vào.

Dựng lại: không đè sổ khác bản sao khi thiếu `--overwrite` (có cờ thì sao lưu sổ đang có trước, không xoá tệp thừa); không
dựng `verified.json` và giữ nguyên thời điểm của bằng chứng, nên việc dựng lại không được tính là vừa chạy Gate."""

from __future__ import annotations

import argparse
import base64
import dataclasses
import datetime as dt
import hashlib
import json
import os
import re
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # `xt` cạnh tệp này

import xt

STORE = "xt-ledger-backup"
FORMAT = 1
KEEP = 5
MARKER = "restored.json"
NEVER_RESTORED = xt.VERIFIED_FILE  # dấu "cây này đã kiểm xanh" phải do `loop verify` sinh lại
SELECTOR_RE = re.compile(r"[\w.-]+/[\w.-]+", re.ASCII)


class LedgerError(Exception):
    """Không đọc/ghi được đầu vào: exit 2."""


@dataclasses.dataclass(frozen=True)
class Entry:
    data: bytes
    mtime_ns: int

    @property
    def sha(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


Files = dict[str, Entry]


@dataclasses.dataclass(frozen=True)
class Snapshot:
    selector: str
    source: str
    files: Files


@dataclasses.dataclass(frozen=True)
class Context:
    store: Path
    roots: list[Path]


def context(base: Path) -> Context:
    """Kho sao lưu và gốc sổ (dự án ở thư mục con → cùng thư mục con) của mọi worktree thuộc repo chứa `base`."""
    env = xt._perf_env()
    try:
        tree = xt._git_tree(base)
        prefix = xt._git(base, "rev-parse", "--show-prefix", env=env)
        trees = xt._worktree_roots(base, env)
    except OSError as exc:
        raise LedgerError(f"không chạy được git: {exc}") from exc
    if tree is None or prefix.returncode or trees is None:
        raise LedgerError(f"không liệt kê được worktree của {base} ({xt.WORKTREE_LIST_HINT})")
    sub = prefix.stdout.rstrip("\n")
    return Context(tree[1] / STORE, [(t / sub).resolve() for t in trees])


def pick_root(ctx: Context, asked: Path | None, base: Path) -> Path:
    root = (asked or xt.loop_root(base)).resolve()
    if root not in ctx.roots:
        raise LedgerError(f"{root} không phải gốc sổ của worktree nào trong repo này")
    return root


def key_of(root: Path) -> str:
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", root.name)
    return f"{name}-{hashlib.sha256(os.fsencode(root)).hexdigest()[:10]}"


def _skipped(name: str) -> bool:
    return name == MARKER or name.endswith(".lock") or (name.startswith(".") and name.endswith(".tmp"))


def scan(root: Path) -> tuple[Files, list[str]]:
    """(tệp sổ theo đường dẫn tương đối, symlink bị bỏ qua). Lỗi đọc ném OSError: bản sao thiếu tệp là bản sao sai."""
    top = xt.state_write_dir(root)  # `.autopilot` là symlink → OSError
    files: Files = {}
    links: list[str] = []
    pending = [top] if top.is_dir() else []
    while pending:
        with os.scandir(pending.pop()) as entries:
            for item in entries:
                path = Path(item.path)
                rel = path.relative_to(top).as_posix()
                if item.is_symlink():
                    links.append(rel)
                elif item.is_dir():
                    pending.append(path)
                elif item.is_file() and not _skipped(item.name):
                    files[rel] = Entry(path.read_bytes(), item.stat().st_mtime_ns)
    return dict(sorted(files.items())), sorted(links)


def digest_of(files: Files) -> str:
    body = "".join(f"{rel}\0{entry.sha}\n" for rel, entry in sorted(files.items()))
    return hashlib.sha256(body.encode("utf-8", "surrogateescape")).hexdigest()


def _write_bytes(path: Path, data: bytes, mtime_ns: int | None = None) -> None:
    """Ghi nguyên tử, quyền 0600 (mkstemp): không bao giờ rộng hơn bản gốc."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
        if mtime_ns is not None:
            os.utime(tmp, ns=(mtime_ns, mtime_ns))
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _safe_rel(rel: str) -> bool:
    path = PurePosixPath(rel)
    return not path.is_absolute() and ".." not in path.parts and path.as_posix() == rel and rel != "."


def load(path: Path) -> Snapshot:
    """Đọc một bản sao và kiểm băm từng tệp lẫn băm tổng; sai gì cũng là LedgerError."""
    selector = f"{path.parent.name}/{path.stem}"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if raw["format"] != FORMAT:
            raise ValueError("định dạng lạ")
        files: Files = {}
        for rel, item in raw["files"].items():
            entry = Entry(base64.b64decode(item["data"], validate=True), int(item["mtime_ns"]))
            if not _safe_rel(rel) or entry.sha != item["sha256"]:
                raise ValueError(f"tệp {rel!r} sai băm hoặc đường dẫn")
            files[rel] = entry
        if digest_of(files) != raw["digest"]:
            raise ValueError("sai băm tổng")
        return Snapshot(selector, str(raw["source"]), files)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise LedgerError(f"bản sao {selector} hỏng: {exc}") from exc


def _snapshots(ctx: Context, key: str) -> list[Path]:
    return sorted((ctx.store / key).glob("*.json"))


def backed_up(ctx: Context, root: Path, files: Files) -> bool:
    found = _snapshots(ctx, key_of(root))
    if not found:
        return False
    try:
        return digest_of(load(found[-1]).files) == digest_of(files)
    except LedgerError:
        return False


def save(ctx: Context, root: Path, files: Files, keep: int) -> str:
    """Ghi một bản sao mới (trừ khi bản mới nhất đã trùng nội dung), giữ `keep` bản gần nhất; trả lời báo."""
    if not files:
        return f"{root}: sổ trống, không sao lưu"
    if backed_up(ctx, root, files):
        return f"{root}: bản sao mới nhất đã trùng"
    folder = ctx.store / key_of(root)
    for part in (ctx.store, folder):
        part.mkdir(mode=0o700, exist_ok=True)
        part.chmod(0o700)
    payload = {
        "format": FORMAT,
        "source": str(root),
        "digest": digest_of(files),
        "files": {
            rel: {"sha256": e.sha, "mtime_ns": e.mtime_ns, "data": base64.b64encode(e.data).decode("ascii")}
            for rel, e in files.items()
        },
    }
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S%fZ")
    path = folder / f"{stamp}-{digest_of(files)[:12]}.json"
    _write_bytes(path, json.dumps(payload).encode("ascii"))
    for old in _snapshots(ctx, key_of(root))[:-keep]:
        old.unlink()
    return f"{root}: đã sao {len(files)} tệp → {folder.name}/{path.stem}"


def _backup(ctx: Context, root: Path, keep: int) -> None:
    files, links = scan(root)
    for rel in links:
        print(f"⚠ {root}: bỏ qua symlink: {rel}")
    print(save(ctx, root, files, keep))


def find(ctx: Context, root: Path, selector: str | None) -> Snapshot:
    if selector is None:
        mine = _snapshots(ctx, key_of(root))
        if not mine:
            raise LedgerError(f"chưa có bản sao của {root}; chọn bằng --snapshot theo `list`")
        return load(mine[-1])
    if not SELECTOR_RE.fullmatch(selector) or {".", ".."} & set(selector.split("/")):
        raise LedgerError(f"--snapshot phải có dạng KHOÁ/ID theo `list`, không phải {selector!r}")
    return load(ctx.store / f"{selector}.json")


def _differences(current: Files, wanted: Files) -> list[str]:
    found = []
    for rel, have in current.items():
        want = wanted.get(rel)
        if rel == NEVER_RESTORED:
            continue
        if want is None:
            found.append(f"{rel} (không có trong bản sao)")
        elif have.sha != want.sha:
            newer = have.mtime_ns > want.mtime_ns
            found.append(f"{rel} ({'mới hơn' if newer else 'khác'} bản sao)")
    return found


def restore(ctx: Context, root: Path, snap: Snapshot, overwrite: bool) -> int:
    wanted = {rel: e for rel, e in snap.files.items() if rel != NEVER_RESTORED}
    with xt._state_lock(root):
        current, links = scan(root)
        if links:
            raise LedgerError(f"sổ đích có symlink ({', '.join(links)}) — người xem rồi gỡ trước")
        different = _differences(current, wanted)
        if different and not overwrite:
            print(f"✗ {root}: sổ đang có khác bản sao {snap.selector}, không đè (thêm --overwrite nếu chắc):")
            print("\n".join(f"  - {line}" for line in different))
            return 1
        todo = [rel for rel, e in wanted.items() if rel not in current or current[rel].sha != e.sha]
        if not todo:
            print(f"{root}: không có gì để dựng từ {snap.selector}")
            return 0
        if different:
            print(save(ctx, root, current, KEEP))
        for rel in todo:
            *folders, name = rel.split("/")
            folder = xt.state_write_dir(root, *folders)
            folder.mkdir(parents=True, exist_ok=True)
            _write_bytes(folder / name, wanted[rel].data, wanted[rel].mtime_ns)
        note = {"at": xt.now_iso(), "snapshot": snap.selector, "source": snap.source, "files": todo}
        _write_bytes(xt.state_write_dir(root) / MARKER, json.dumps(note, ensure_ascii=False).encode("utf-8"))
    print(f"{root}: đã dựng {len(todo)} tệp từ {snap.selector}")
    print(f"Không dựng {NEVER_RESTORED}; bằng chứng giữ thời điểm cũ — chạy `xt.py loop verify --all` trước khi tin.")
    return 0


def check(ctx: Context, roots: Sequence[Path]) -> int:
    alone = 0
    for root in roots:
        files, _ = scan(root)
        if files and not backed_up(ctx, root, files):
            print(f"⚠ {root}: sổ duy nhất — {len(files)} tệp chưa có bản sao khớp; gỡ worktree này là mất")
            alone += 1
    if alone:
        print("→ chạy `xt_ledger_backup.py backup --all` trước `git worktree remove`")
        return 1
    print("✓ mọi sổ đang có đều có bản sao khớp")
    return 0


def show(ctx: Context) -> int:
    found = sorted(ctx.store.glob("*/*.json"))
    for path in found:
        try:
            snap = load(path)
            print(f"{snap.selector}  {len(snap.files)} tệp  từ {snap.source}")
        except LedgerError as exc:
            print(f"HỎNG  {exc}")
    print(f"{len(found)} bản sao ở {ctx.store}")
    return 0


def _run(args: argparse.Namespace) -> int:
    base = xt.project_dir()
    ctx = context(base)
    if args.command == "list":
        return show(ctx)
    if args.command == "check":
        return check(ctx, [pick_root(ctx, args.root, base)] if args.root else ctx.roots)
    if args.command == "restore":
        root = pick_root(ctx, args.root, base)
        return restore(ctx, root, find(ctx, root, args.snapshot), args.overwrite)
    if args.keep < 1:
        raise LedgerError("--keep phải từ 1")
    for root in ctx.roots if args.all else [pick_root(ctx, args.root, base)]:
        _backup(ctx, root, args.keep)
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="xt_ledger_backup.py", description="Sao lưu và dựng lại sổ .autopilot/")
    sub = parser.add_subparsers(dest="command", required=True)
    backup = sub.add_parser("backup", help="sao lưu sổ của một hay mọi worktree")
    which = backup.add_mutually_exclusive_group()
    which.add_argument("--root", type=Path, help="gốc worktree (mặc định: worktree đang đứng)")
    which.add_argument("--all", action="store_true", help="mọi worktree")
    backup.add_argument("--keep", type=int, default=KEEP, help=f"số bản giữ cho mỗi worktree (mặc định {KEEP})")
    sub.add_parser("list", help="các bản sao đang giữ")
    sub.add_parser("check", help="cảnh báo sổ chưa có bản sao").add_argument("--root", type=Path)
    again = sub.add_parser("restore", help="dựng lại sổ từ một bản sao")
    again.add_argument("--root", type=Path)
    again.add_argument("--snapshot", help="KHOÁ/ID theo `list` (mặc định: bản mới nhất của worktree)")
    again.add_argument("--overwrite", action="store_true", help="đè tệp khác bản sao (sao lưu sổ đang có trước)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _run(args)
    except (LedgerError, OSError) as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
