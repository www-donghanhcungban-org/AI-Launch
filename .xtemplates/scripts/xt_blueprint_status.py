"""Đếm và chạy lại lệnh kiểm của blueprint (`xt.py blueprint-status`): đọc `BLUEPRINT.md` + backlog nó khai, miễn trừ, dòng sai
định dạng (T-5808, ADR-0090). Mô-đun không import `xt`: hàm cần phần lõi nhận `core` là mô-đun `xt` do nơi gọi truyền vào;
`xt.py` giữ lại các tên cũ (`xt.blueprint_status`, `xt.blueprint_checks`…). Chỉ stdlib."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Protocol, Tuple

import xt_waivers
from xt_blueprint_pair import pair_problem


class Core(Protocol):
    """Phần của `xt` mà nhóm này dùng; test AST ở `test_ops_setup_edges` giữ khớp hai phía."""

    FRONT_BLOCK_RE: re.Pattern[str]
    ITEM_RE: re.Pattern[str]
    LEVELS: Tuple[str, ...]
    LOOSE_ITEM_RE: re.Pattern[str]
    STALE_NOTE_RE: re.Pattern[str]
    _gate_command_key: Callable[[str], Tuple[bool, str]]
    _note_segment: Callable[[str], str]
    _record_timeout: Callable[[], Optional[int]]
    redact: Callable[[str], str]
    redact_tail: Callable[[str, int], str]
    run_gate_shell: Callable[[str, Path, int], Tuple[int, str]]


MUST_COUNT_RE = re.compile(r"^\|\s*MUST\s*\|\s*(\d+)\s*\|\s*$", re.M)
BACKLOG_KEY_RE = re.compile(r"^backlog:[ \t]*(\S+)[ \t]*$", re.M)  # BLUEPRINT.md khai file SHOULD/MAY (ADR-0012)
# Lý do miễn trừ: `— Miễn: <lý do>` (hoặc `(Miễn: …)`) ở phần ghi chú — sau `· Nguồn:` cuối nếu có, vì chữ của mục có thể
# tự chứa "— Miễn:" (LOOP-HARNESS-007).
WAIVER_RE = re.compile(r"(?:[—–-]|\()\s*Miễn\s*:\s*[^\s)]")
# `[~]` có hai nghĩa (LOOP-STOP-024, rà stored 23 2026-10-16): `— Không áp dụng: <điều kiện>` — mục không áp vào dự án
# (agent ghi được, kiểm lại được); `— Miễn: <lý do>` — mục CÓ áp dụng mà bỏ/hoãn: ở mức MUST phải kèm lời chủ dự án
# `Duyệt: "<trích nguyên văn>" <YYYY-MM-DD>` hoặc link tới comment/issue. Im lặng không phải duyệt.
NA_RE = re.compile(r"(?:[—–-]|\()\s*Không áp dụng\s*:\s*[^\s)]")
APPROVAL_RE = re.compile(r"Duyệt\s*:\s*(?:[\"“][^\"”]{3,}[\"”]\s*\(?\d{4}-\d{2}-\d{2}|https?://\S+)")
# Lệnh kiểm máy của mục `[x]` trong blueprint dự án: `— Kiểm: `<lệnh>`` ở phần ghi chú (sau `· Nguồn:` cuối) —
# `blueprint-status --run`/`loop verify` chạy lại, exit ≠ 0 = mục chưa đạt dù đã tick (LOOP-DESIGN-023). Chữ của mục
# dùng `→ Kiểm:` (mũi tên) nên không nhầm với ghi chú của dự án.
CHECK_CMD_RE = re.compile(r"(?:[—–-]|\()\s*Kiểm\s*:\s*`([^`\n]+)`")
CHECK_NOTE_END_RE = re.compile(r"\s(?:[—–-]{1,2}|\()\s*(?:Bằng chứng|Miễn|Không áp dụng|Thiếu)\s*:")  # ghi chú kế
CHECK_NOTE_RE = re.compile(
    r"(?:[—–-]|\()\s*Kiểm\s*:"
)  # có ghi chú Kiểm: mà không có lệnh trong backtick → lỗi, không im lặng


def blueprint_backlog(core: Core, path: Path, raw: str) -> Optional[Path]:
    """File SHOULD/MAY khai ở frontmatter `backlog:` của blueprint (ADR-0012), tính từ thư mục của blueprint."""
    fm = core.FRONT_BLOCK_RE.match(raw)
    m = BACKLOG_KEY_RE.search(fm[1]) if fm else None
    return path.parent / m[1] if m else None


def blueprint_files(core: Core, path: Path) -> List[Path]:
    """Blueprint + file backlog nó khai (nếu có) — mọi file mang mục có trạng thái/bằng chứng."""
    try:
        bl = blueprint_backlog(core, path, path.read_text(encoding="utf-8"))
    except OSError:
        return [path]
    return [path, bl] if bl else [path]


def blueprint_status(core: Core, path: Path, today: Optional[dt.date] = None) -> Dict[str, Any]:
    """Đếm blueprint + backlog nó khai; khai mà mất file, hay hai tệp thuộc hai lần ghép khác nhau →
    `bad_lines` (mục SHOULD/MAY không được mất im lặng)."""
    raw = path.read_text(encoding="utf-8")
    s = blueprint_status_text(core, raw, today=today)
    bl = blueprint_backlog(core, path, raw)
    rest = bl.read_text(encoding="utf-8") if bl and bl.is_file() else None
    if problem := pair_problem(path, raw, rest):
        s["bad_lines"].append(problem)
    if bl is None:
        return s
    if rest is None:
        s["bad_lines"].append(f"thiếu file backlog {bl.name} khai ở frontmatter")
        return s
    b = blueprint_status_text(core, rest, where=f"{bl.name} ", today=today)
    for lv in core.LEVELS:
        for k, v in b["levels"][lv].items():
            s["levels"][lv][k] += v
    for key in ("open_must", "bad_waivers", "bad_lines", "stale", "waiver_warnings", "empty_checks"):
        s[key] += b[key]
    s["unchecked_must_ratio"] = unchecked_must_stat(
        blueprint_checks(core, path)["unchecked_must"], s["levels"]["MUST"]["done"]
    )
    return s


def _scan_checks(core: Core, raw: str, fname: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Một file blueprint: (mục `[x]` có `— Kiểm:` → {"id","level","cmd","file"}, ID MUST `[x]` không có lệnh kiểm)."""
    checks: List[Dict[str, Any]] = []
    unchecked: List[str] = []
    for line in unicodedata.normalize("NFC", raw).splitlines():
        m = core.ITEM_RE.match(line)
        if not m or m["state"] not in "xX":
            continue
        seg = core._note_segment(line)
        if CHECK_NOTE_RE.search(seg):  # `cmd` rỗng = ghi chú Kiểm: sai dạng → run_blueprint_checks trả exit 2
            checks.append({"id": m["id"], "level": m["level"], "cmd": _check_cmd(seg), "file": fname})
        elif m["level"] == "MUST":
            unchecked.append(m["id"])
    return checks, unchecked


def blueprint_checks(core: Core, path: Path) -> Dict[str, Any]:
    """Mục `[x]` của blueprint (+ backlog nó khai) có `— Kiểm: `<lệnh>``: `checks` [{"id","level","cmd","file"}] theo thứ
    tự mục; `unchecked_must`: ID MUST `[x]` không có lệnh kiểm — tick bằng lời/bằng chứng tĩnh, máy không chạy lại được."""
    checks: List[Dict[str, Any]] = []
    unchecked: List[str] = []
    for f in blueprint_files(core, path):
        try:
            raw = f.read_text(encoding="utf-8")
        except OSError:  # thiếu file backlog: blueprint_status đã báo ở bad_lines
            continue
        c, u = _scan_checks(core, raw, f.name)
        checks += c
        unchecked += u
    return {"checks": checks, "unchecked_must": unchecked}


def _check_cmd(seg: str) -> str:
    """Lệnh của ghi chú `— Kiểm: `<lệnh>``; "" (= đỏ khi chạy) khi sai dạng: không có lệnh trong backtick, nhiều ghi chú
    `Kiểm:`, hoặc thêm cặp backtick sau lệnh trong cùng ghi chú — chỉ chạy cặp đầu thì phần sau bị bỏ im lặng (xanh giả,
    review #106)."""
    c = CHECK_CMD_RE.search(seg)
    if c is None or len(CHECK_NOTE_RE.findall(seg)) > 1:
        return ""
    rest = CHECK_NOTE_END_RE.split(seg[c.end() :], maxsplit=1)[0]
    return "" if "`" in rest else c[1].strip()


def run_blueprint_checks(core: Core, checks: List[Dict[str, Any]], base: Path, timeout: int) -> List[Dict[str, Any]]:
    """Chạy lệnh kiểm của các mục trong thư mục `base` = thư mục chứa blueprint (mỗi lệnh một lần, mục cùng lệnh dùng
    chung kết quả): [{"id","cmd","exit_code","output_tail"}] theo thứ tự mục; `cmd`/`output_tail` đã qua `redact`.
    Lệnh rỗng (ghi chú `Kiểm:` không có lệnh trong một cặp backtick) → exit 2, không chạy."""
    done: Dict[Tuple[bool, str], Tuple[int, str]] = {}
    out: List[Dict[str, Any]] = []
    for c in checks:
        cmd = c["cmd"]
        if not cmd:
            hit = (2, "ghi chú `Kiểm:` phải có đúng một lệnh trong một cặp backtick (nhiều lệnh gộp bằng `&&`)")
        else:
            key = core._gate_command_key(cmd)
            if key not in done:
                code, text = core.run_gate_shell(cmd, base, timeout)
                done[key] = (code, core.redact_tail(text, 20))
            hit = done[key]
        out.append({"id": c["id"], "cmd": core.redact(cmd), "exit_code": hit[0], "output_tail": hit[1]})
    return out


def _stale_ids(core: Core, text: str) -> List[str]:
    """Mục còn `[ ]` mang `— Cũ (rev …)`: yêu cầu đổi so với bản đã tick (`carry_states`), chưa làm lại theo yêu cầu mới."""
    return [
        m["id"]
        for m in map(core.ITEM_RE.match, text.splitlines())
        if m and m["state"] == " " and core.STALE_NOTE_RE.search(m[0])
    ]


def unchecked_must_stat(unchecked: List[str], done: int) -> Dict[str, Any]:
    """{"count": MUST `[x]` không có `— Kiểm:` (danh sách `unchecked_must` của `blueprint_checks`), "total": MUST `[x]`,
    "ratio"} (total 0 → 0.0)."""
    count = len(unchecked)
    total = done
    return {"count": count, "total": total, "ratio": round(count / total, 2) if total else 0.0}


def _waiver_problem(level: str, seg: str) -> Optional[str]:
    """Lý do `[~]` không hợp lệ (hậu tố cho thông báo) hoặc None. `Không áp dụng` thuần hợp lệ; `Miễn` ở MUST cần
    `Duyệt:`; lẫn cả hai không hợp lệ (NA không được dùng làm đường vòng qua `Duyệt:`, LOOP-STOP-024)."""
    na, waiver = bool(NA_RE.search(seg)), bool(WAIVER_RE.search(seg))
    if na and waiver:
        return ": lẫn `Không áp dụng` và `Miễn` — chọn một (đúng là không áp dụng thì bỏ `Miễn`; có áp dụng mà bỏ thì bỏ `Không áp dụng` và thêm `Duyệt:`)"
    if not (na or waiver):
        return ""
    if level == "MUST" and waiver and not APPROVAL_RE.search(seg):
        return ": MUST `Miễn` thiếu `Duyệt:` của chủ dự án"
    return None


def _waiver_check(level: str, seg: str, today: dt.date) -> Tuple[Optional[str], List[str]]:
    """(lý do miễn trừ không hợp lệ hoặc None, điều chỉ cảnh báo). Hạn chỉ xét ở `Miễn`, sau khi dạng đã hợp lệ."""
    problem = _waiver_problem(level, seg)
    if problem is not None or not WAIVER_RE.search(seg):
        return problem, []
    problem = xt_waivers.due_problem(seg, today)
    return problem, [] if problem else xt_waivers.warnings(level, seg)


def blueprint_status_text(core: Core, raw: str, where: str = "", today: Optional[dt.date] = None) -> Dict[str, Any]:
    today = today or dt.date.today()  # cổng không truyền `today`: chỉ `blueprint-status --today` thay được ngày
    waiver_warnings: List[str] = []
    total = {lv: {"open": 0, "done": 0, "waived": 0} for lv in core.LEVELS}
    bad_waivers: List[str] = []
    open_must: List[str] = []
    bad_lines: List[str] = []
    text = unicodedata.normalize("NFC", raw)
    for n, line in enumerate(text.splitlines(), start=1):
        m = core.ITEM_RE.match(line)
        if not m:
            if core.LOOSE_ITEM_RE.match(
                line
            ):  # ô lạ/thụt lề/thiếu backtick: không đếm được → không được coi là "không có"
                bad_lines.append(f"{where}dòng {n}: {line.strip()[:60]}")
            continue
        st = m["state"]
        lv = m["level"]
        if st == " ":
            total[lv]["open"] += 1
            if lv == "MUST":
                open_must.append(m["id"])
        elif st == "~":
            total[lv]["waived"] += 1
            problem, notes = _waiver_check(lv, core._note_segment(line), today)
            if problem is not None:
                bad_waivers.append(f"{m['id']} ({where}dòng {n}{problem})")
            waiver_warnings += [f"{m['id']} ({where}dòng {n}: {note})" for note in notes]
        else:
            total[lv]["done"] += 1
    if not where and not bad_lines and not sum(sum(total[lv].values()) for lv in core.LEVELS):
        bad_lines.append(
            "không nhận diện được mục checklist nào (ID phải trong backtick: `- [ ] `ABC-001` **MUST** …`)"
        )
    hm = MUST_COUNT_RE.search(text)
    expected = int(hm.group(1)) if hm else None
    counted = sum(total["MUST"].values())
    if expected is not None and counted < expected:  # mục MUST bị xoá khỏi file: bảng đầu trang vẫn nhớ tổng
        bad_lines.append(f"chỉ thấy {counted}/{expected} mục MUST so với bảng đầu trang (mục bị xoá?)")
    checks, unchecked = _scan_checks(core, raw, "")
    return {
        "levels": total,
        "unchecked_must_ratio": unchecked_must_stat(unchecked, total["MUST"]["done"]),
        "waiver_warnings": waiver_warnings,
        "empty_checks": [c["id"] for c in checks if xt_waivers.is_empty_check(c["cmd"])],
        "open_must": open_must,
        "bad_waivers": bad_waivers,
        "bad_lines": bad_lines,
        "stale": _stale_ids(core, text),
    }


def _blueprint_run(core: Core, path: Path) -> Optional[Dict[str, Any]]:
    """`--run`: chạy lệnh kiểm của mục `[x]` trong thư mục chứa blueprint → {"checks", "failed_checks", "unchecked_must"};
    None khi không chạy được (đã in lỗi)."""
    timeout = core._record_timeout()
    if timeout is None:
        return None
    bp = path.resolve()
    found = blueprint_checks(core, bp)
    runs = run_blueprint_checks(core, found["checks"], bp.parent, timeout)
    failed = [r["id"] for r in runs if r["exit_code"] != 0]
    return {"checks": runs, "failed_checks": failed, "unchecked_must": found["unchecked_must"]}


def _print_blueprint_run(run: Dict[str, Any]) -> None:
    for r in run["checks"]:
        print(f"{'✓' if r['exit_code'] == 0 else '✗'} Kiểm {r['id']}: exit {r['exit_code']} `{r['cmd']}`")
    if run["failed_checks"]:
        print("✗ Lệnh kiểm ĐỎ — mục đã tick nhưng chưa đạt: " + ", ".join(run["failed_checks"]))
    if run["unchecked_must"]:
        ids = run["unchecked_must"]
        print(f"ℹ {len(ids)} mục MUST đạt không có lệnh kiểm máy (ghi `— Kiểm: `<lệnh>``): " + ", ".join(ids[:15]))


def _print_waiver_warnings(s: Dict[str, Any]) -> None:
    """Hai điều bản này chỉ cảnh báo (không đổi mã thoát): miễn trừ thiếu hạn và lệnh kiểm không kiểm gì."""
    if s["waiver_warnings"]:
        print("⚠ Miễn trừ cần bổ sung (chỉ cảnh báo ở bản này): " + ", ".join(s["waiver_warnings"]))
    if ids := s["empty_checks"]:
        print(f"⚠ {len(ids)} mục có lệnh kiểm không kiểm gì (chỉ cảnh báo ở bản này): " + ", ".join(ids[:15]))


def _print_unchecked_must(u: Dict[str, Any]) -> None:
    if u["count"]:  # count 0: im lặng
        print(f"unchecked_must: {u['count']}/{u['total']} MUST đạt không có lệnh kiểm (tỉ lệ {u['ratio']})")


def _status_of(core: Core, args: argparse.Namespace) -> Dict[str, Any]:
    if args.file == "-":
        return blueprint_status_text(core, sys.stdin.read(), today=args.today)
    return blueprint_status(core, Path(args.file), args.today)


def cmd_blueprint_status(core: Core, args: argparse.Namespace) -> int:
    if args.run and args.file == "-":
        print(
            "✗ --run cần file blueprint thật (lệnh kiểm chạy trong thư mục chứa nó), không đọc được từ stdin",
            file=sys.stderr,
        )
        return 2
    s = _status_of(core, args)
    run = (
        _blueprint_run(core, Path(args.file)) if args.run else {"checks": [], "failed_checks": [], "unchecked_must": []}
    )
    if run is None:
        return 2
    ok = not s["open_must"] and not s["bad_waivers"] and not s["bad_lines"] and not run["failed_checks"]
    if args.json:  # hợp đồng máy đọc: {"levels", "open_must", "bad_waivers", "bad_lines", "stale", "checks", "failed_checks", "unchecked_must", "ok"}
        print(json.dumps({**s, **run, "ok": ok}, ensure_ascii=False))
        return 0 if ok or not args.strict else 1
    for lv in core.LEVELS:
        c = s["levels"][lv]
        print(f"{lv:<7} đạt {c['done']:>4} · miễn {c['waived']:>4} · chưa {c['open']:>4}")
    if s["bad_waivers"]:
        print("✗ Miễn trừ không hợp lệ (thiếu lý do; MUST `Miễn` cần `Duyệt:`): " + ", ".join(s["bad_waivers"]))
    _print_waiver_warnings(s)
    for b in s["bad_lines"]:
        print(f"✗ Sai định dạng/thiếu mục: {b}")
    _print_unchecked_must(s["unchecked_must_ratio"])
    if s["open_must"]:
        print(f"Còn {len(s['open_must'])} mục MUST chưa đạt: " + ", ".join(s["open_must"][:15]))
    if s["stale"]:
        print(f"⚠ {len(s['stale'])} mục đổi yêu cầu (`— Cũ (rev …)`), chưa làm lại: " + ", ".join(s["stale"][:15]))
    if args.run:
        _print_blueprint_run(run)
    return 0 if ok or not args.strict else 1
