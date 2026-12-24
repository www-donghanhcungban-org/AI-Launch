"""Sổ từ chối của bộ phân loại Auto (T-5261, D-721): hook `PermissionDenied` ghi mỗi lần một dòng siêu dữ liệu vào
`.autopilot/denials.jsonl` (Git bỏ qua). Chỉ quan sát: không bao giờ in `retry`, không chặn, mọi lỗi nuốt (fail-open).
Không lưu nguyên `tool_input` (lệnh bị chặn dễ chứa bí mật): chỉ họ lệnh lấy từ danh sách khai sẵn, cùng băm của lời
gọi. Số đếm là ước lượng chặn trên: sổ không thấy lần gọi được cho qua nên không biết chuỗi liên tiếp thật.

Cuối tệp là thống kê nhật ký quyết định của hook guard (`.autopilot/guard-log.jsonl`) cho `loop stats`."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
from collections import Counter
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any

Doc = dict[str, Any]
SCHEMA = 1
FILE = "denials.jsonl"
LABEL_RE = re.compile(r"\[([^\[\]\n]{1,80})\]")  # nhãn đầu tiên trong `[...]` của lý do
UNAVAILABLE = "Classifier unavailable"
# Stop hook đếm theo phiên hiện tại (cả hai ngưỡng hộp thoại của Auto tính trong phiên, không theo sổ cộng dồn mọi phiên):
REMIND_SESSION = 3  # nhắc từ 3 lần (ngưỡng hộp thoại: 3 liên tiếp; số của sổ là chặn trên của chuỗi liên tiếp)
REMIND_TOTAL = 20  # từ 20 lần lời nhắc nói rõ đã chạm ngưỡng 20 cộng dồn trong phiên
SCAN_CAP = 5000  # chỉ đọc 5000 dòng cuối của sổ


def _text(value: object, cap: int = 200) -> str:
    return value[:cap] if isinstance(value, str) else ""


def kind_of(reason: str) -> tuple[str, str]:
    """(loại, nhãn): `unavailable` khi bộ phân loại không chạy; `verdict` khi lý do có nhãn `[...]`; còn lại `no_verdict`."""
    if UNAVAILABLE in reason:
        return "unavailable", ""
    hit = LABEL_RE.search(reason)
    return ("verdict", hit.group(1).strip()) if hit else ("no_verdict", "")


def program_of(tool: str, tool_input: object) -> str:
    """Họ lệnh của lời gọi shell, theo thứ tự trong lệnh, nối bằng ` · `; tool khác → rỗng. Mỗi họ ghép từ danh sách khai sẵn
    của `guard_log.py` (chữ khác thành `khác`) nên bí mật nằm ở chỗ của tên chương trình (`$pw='…'; gh`, `'…' | docker login`)
    không vào sổ. Dự án không có tệp đó, hay tệp hỏng → rỗng, không quay về chép chữ của lệnh."""
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if tool not in ("Bash", "PowerShell") or not isinstance(command, str):
        return ""
    here = Path(__file__).resolve()
    # tệp này nằm ở `scripts/` của khung hoặc `.xtemplates/scripts/` của dự án
    hooks = [here.parents[up] / ".claude" / "hooks" / "guard_log.py" for up in (1, 2)]
    space: Doc = {"__name__": "guard_log"}
    try:
        path = next(p for p in hooks if p.is_file())
        exec(compile(path.read_bytes(), str(path), "exec", dont_inherit=True), space)
        return " · ".join(space["shell_families"](command, tool == "PowerShell"))
    except (Exception, SystemExit):
        return ""


def digest(tool: str, tool_input: object) -> str:
    """Băm (16 ký tự hex) của tên tool và đầu vào — nhận ra lần thử lặp mà không lưu nội dung."""
    try:
        raw = json.dumps([tool, tool_input], sort_keys=True, ensure_ascii=False, default=str)
    except (ValueError, RecursionError):
        raw = repr(tool)
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:16]


def build(core: ModuleType, payload: Doc, at: str) -> Doc:
    """Bản ghi một lần từ chối từ payload `PermissionDenied` (hooks: `tool_name`, `tool_input`, `reason`, `session_id`,
    `agent_id`/`agent_type` khi trong subagent, `permission_mode`)."""
    tool = _text(payload.get("tool_name"), 120) or "?"
    kind, label = kind_of(_text(payload.get("reason"), 2000))
    agent = _text(payload.get("agent_id"), 80)
    return {
        "schema": SCHEMA,
        "at": at,
        "session": _text(payload.get("session_id"), 80),
        "agent": agent or "main",
        "agent_type": _text(payload.get("agent_type"), 80),
        "mode": _text(payload.get("permission_mode"), 40),
        "tool": tool,
        "kind": kind,
        "label": str(core.redact(label)),
        "program": program_of(tool, payload.get("tool_input")),
        "digest": digest(tool, payload.get("tool_input")),
    }


def record(core: ModuleType, base: Path, payload_text: str, seen: dict[str, int] | None = None) -> None:
    """Ghi một dòng; payload rỗng, không phải object JSON, lỗi I/O hay lỗi mã hoá → bỏ qua (hook luôn exit 0, không in
    gì). Ghi `ensure_ascii` để surrogate lẻ trong payload vẫn thành dòng UTF-8 hợp lệ. `seen`: số dòng mà hook đã ghi
    trong lượt theo digest — dòng trùng mang `dup` và trừ một (AUD-HAR-729)."""
    if not payload_text.strip():
        return
    try:
        payload = json.loads(payload_text)
    except (ValueError, RecursionError):
        return
    if not isinstance(payload, dict):
        return
    try:
        (base / ".autopilot").mkdir(exist_ok=True)
        row = build(core, payload, core.now_iso())
        if seen and seen.get(row["digest"], 0) > 0:
            seen[row["digest"]] -= 1
            row["dup"] = True
        core._append_line(base, FILE, json.dumps(row, ensure_ascii=True, sort_keys=True))
    except (OSError, ValueError):  # ValueError: UnicodeEncodeError khi lớp ghi gặp ký tự không mã hoá được
        return


def read(base: Path) -> list[Doc]:
    """Các bản ghi hợp lệ của sổ (tối đa `SCAN_CAP` dòng cuối); thiếu/hỏng → rỗng."""
    try:
        lines = (base / ".autopilot" / FILE).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    rows = []
    for line in lines[-SCAN_CAP:]:
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(row, dict) and row.get("schema") == SCHEMA:
            rows.append(row)
    return rows


def summary(base: Path, session: str = "") -> Doc:
    """Tổng của sổ, số của phiên (`session`, mặc định phiên của dòng cuối) — chặn trên của chuỗi liên tiếp — và số theo
    nhãn. Không có `remaining`: ngưỡng thật đếm cả lần cho qua mà sổ không thấy. Dòng `dup` (stream ghi lại lần hook đã
    ghi) không đếm."""
    rows = [r for r in read(base) if not r.get("dup")]
    cur = session or (str(rows[-1].get("session") or "") if rows else "")
    labels: dict[str, int] = {}
    for row in rows:
        key = str(row.get("label") or row.get("kind") or "?")
        labels[key] = labels.get(key, 0) + 1
    in_session = [r for r in rows if cur and r.get("session") == cur]
    return {
        "total": len(rows),
        "session": cur,
        "session_total": len(in_session),
        "subagent_total": sum(1 for r in in_session if r.get("agent") != "main"),
        "labels": dict(sorted(labels.items(), key=lambda kv: (-kv[1], kv[0]))),
        "last_at": rows[-1].get("at") if rows else None,
        "upper_bound": True,
    }


def status_notes(base: Path, session: str = "") -> list[str]:
    """Một dòng cho `loop status`; sổ rỗng → không dòng."""
    s = summary(base, session)
    if not s["total"]:
        return []
    top = ", ".join(f"{k} ×{v}" for k, v in list(s["labels"].items())[:3])
    return [
        f"bộ phân loại Auto đã từ chối {s['total']} lần (phiên này ≤ {s['session_total']}, subagent "
        f"{s['subagent_total']}; ước lượng chặn trên, gần nhất {s['last_at']}): {top}"
    ]


def stop_reminder(base: Path, session: str = "") -> str:
    """Lời nhắc (có dấu cách đầu, nối sau lý do của Stop hook) khi phiên này có ≥ `REMIND_SESSION` lần bị chặn; rỗng khi
    chưa. Chỉ đếm phiên: lần chặn của phiên cũ không làm phiên mới bị nhắc."""
    n = summary(base, session)["session_total"]
    if n < REMIND_SESSION:
        return ""
    risk = (
        f"đã chạm ngưỡng {REMIND_TOTAL} lần cộng dồn trong phiên, Auto có thể đang treo ở hộp thoại"
        if n >= REMIND_TOTAL
        else f"Auto có thể treo ở hộp thoại sau {REMIND_SESSION} lần liên tiếp hoặc {REMIND_TOTAL} lần cộng dồn trong phiên"
    )
    return (
        f" ⚠ bộ phân loại Auto đã từ chối {n} lần trong phiên này — bị chặn là kết luận (LOOP-STOP-025): không thử biến "
        f"thể, `loop defer`/`loop block`; {risk}."
    )


def _events(text: str) -> list[Doc]:
    """Các dòng JSON-object của đầu ra stream-json; dòng hỏng/không phải object bị bỏ qua."""
    out = []
    for line in text.splitlines():
        try:
            ev = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(ev, dict):
            out.append(ev)
    return out


def stream_denials(text: str) -> list[Doc]:
    """Từ chối quyền trong đầu ra stream-json của `claude -p` (T-5264): sự kiện `result` có `permission_denials`. Chỉ để
    giải thích lý do dừng, không quyết tiến triển."""
    found: list[Doc] = []
    for ev in _events(text):
        items = ev.get("permission_denials") if ev.get("type") == "result" else None
        if isinstance(items, list):
            found.extend(d for d in items if isinstance(d, dict))
    return found


def stream_result(text: str) -> str:
    """Lời kết của agent (`result` của sự kiện `result` cuối); không có → rỗng."""
    out = ""
    for ev in _events(text):
        if ev.get("type") == "result" and isinstance(ev.get("result"), str):
            out = str(ev["result"])
    return out


def _run_tag() -> str:
    """Nhãn phiên của một lần `loop run` (theo pid): các từ chối của lần chạy này gom dưới nhãn đó trong sổ."""
    return f"loop-run-{os.getpid()}"


def stall_note(base: Path) -> str:
    """Dòng (có xuống dòng) giải thích khi `loop run` dừng vì không tiến triển mà agent bị từ chối quyền; không có → rỗng."""
    rows = [r for r in read(base) if r.get("session") == _run_tag()]
    if not rows:
        return ""
    names = ", ".join(sorted({str(r.get("tool", "?")) for r in rows}))
    return f"  ⚠ bộ phân loại/quyền đã từ chối {len(rows)} lần ({names}) — bị chặn là kết luận (LOOP-STOP-025)\n"


def run_turn(core: ModuleType, cmd: list[str], base: Path, timeout: float | None) -> bool:
    """Một lượt `claude -p` ở stream-json: in lời kết, ghi mỗi từ chối vào sổ dưới nhãn của lần chạy. Trả True để nơi
    gọi biết lượt đã chạy (stub khi thiếu module trả None → nơi gọi tự chạy agent; AUD-HAR-733). Quá giờ: phần đầu ra đã
    nhận vẫn được xử lý rồi ném lại `TimeoutExpired` cho nơi gọi (AUD-HAR-732) — sự kiện `result` thường chưa tới nên
    thường không còn gì; từ chối giữa lượt do hook `PermissionDenied` ghi."""
    since = core.now_iso()
    try:
        proc = subprocess.run(
            cmd, cwd=base, timeout=timeout, check=False, stdout=subprocess.PIPE, text=True, errors="replace"
        )
    except subprocess.TimeoutExpired as exc:
        _finish(core, base, _partial(exc.stdout), since)
        raise
    _finish(core, base, proc.stdout, since)
    return True


def _partial(raw: object) -> str:
    """Đầu ra dở của `TimeoutExpired` (POSIX: bytes chưa giải mã dù `text=True`; Windows: chuỗi; chưa có gì: None)."""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", "replace")
    return raw if isinstance(raw, str) else ""


def _hook_rows(base: Path, since: str) -> dict[str, int]:
    """Số dòng theo digest mà hook `PermissionDenied` ghi từ lúc lượt bắt đầu (phiên khác nhãn của lần chạy)."""
    seen: dict[str, int] = {}
    for row in read(base):
        if str(row.get("at") or "") >= since and row.get("session") != _run_tag():
            key = str(row.get("digest") or "")
            seen[key] = seen.get(key, 0) + 1
    return seen


def _finish(core: ModuleType, base: Path, out: str, since: str) -> None:
    """In lời kết (nếu có) và ghi mỗi từ chối của đầu ra stream-json vào sổ dưới nhãn của lần chạy."""
    if text := stream_result(out):
        print(text, flush=True)
    seen = _hook_rows(base, since)
    for d in stream_denials(out):
        payload = {**d, "reason": "permission_denials (loop run)", "session_id": _run_tag()}
        record(core, base, json.dumps(payload), seen)


GUARD_LOG = "guard-log.jsonl"  # hook guard nối mỗi quyết định (AUD-HAR-199) — tên giữ GIỐNG `guard.GUARD_LOG`
NO_FAMILY = "chưa ghi họ lệnh"  # dòng cũ, hoặc `guard_log.py` vắng lúc ghi
TOP_ROWS = 5


def _word(value: object) -> str:
    return value if isinstance(value, str) else ""


def _guard_rows(base: Path, since: datetime | None) -> list[Doc]:
    """Các dòng của nhật ký guard từ mốc `since` (None = mọi dòng); thiếu tệp → rỗng, dòng hỏng bị bỏ."""
    path = base / ".autopilot" / GUARD_LOG
    text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    floor = since.timestamp() if since else -math.inf
    return [r for r in _events(text) if isinstance(r.get("ts"), int) and r["ts"] >= floor]


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def _table(denied: Counter[str], totals: Mapping[str, int]) -> dict[str, Doc]:
    """Nhãn → số chặn, tổng và tỷ lệ; nhóm chặn nhiều đứng trước."""
    ranked = sorted(totals, key=lambda k: (-denied[k], -totals[k], k))
    return {k: {"deny": denied[k], "total": totals[k], "rate": _ratio(denied[k], totals[k])} for k in ranked}


def _families(row: Doc) -> set[str]:
    value = row.get("families")
    return {f for f in value if isinstance(f, str) and f} if isinstance(value, list) else {NO_FAMILY}


def _retried(rows: list[Doc]) -> int:
    """Số lời gọi lặp lại y nguyên (cùng phiên, cùng băm) một lời gọi mà lần gần nhất bị chặn. Đổi một chữ, kể cả phần mô
    tả của lời gọi, là băm khác nên không đếm; dòng không có băm không đếm."""
    denied: dict[tuple[str, str], bool] = {}
    count = 0
    for row in rows:
        key = (_word(row.get("session")), _word(row.get("digest")))
        if key[1]:
            count += denied.get(key, False)
            denied[key] = row.get("decision") == "deny"
    return count


def guard_stats(base: Path, since: datetime | None) -> Doc:
    """Số quyết định, số chặn và BUDGET của hook guard (AUD-HAR-199), tỷ lệ chặn theo mã lý do và theo họ lệnh, số lần thử
    lại y nguyên. Mã quyết định luôn kết luận nên mẫu số của mã là mọi quyết định; mẫu số của họ là các dòng có họ đó, lệnh
    ghép tính cho mọi họ có trong nó. Nhật ký không biết lần chặn nào là oan nên không có số chặn oan ở đây."""
    rows = _guard_rows(base, since)
    blocked = [r for r in rows if r.get("decision") == "deny"]
    deny = len(blocked)
    codes = Counter(_word(r.get("code")) or "?" for r in blocked)
    budget = sum(r.get("code") == "BUDGET" for r in rows)
    return {
        "decisions": len(rows),
        "deny": deny,
        "budget": budget,
        "deny_rate": _ratio(deny, len(rows)),
        "budget_rate": _ratio(budget, len(rows)),
        "sessions": len({_word(r.get("session")) for r in rows}),
        "by_code": _table(codes, dict.fromkeys(codes, len(rows))),
        "by_family": _table(
            Counter(f for r in blocked for f in _families(r)), Counter(f for r in rows for f in _families(r))
        ),
        "retried": _retried(rows),
    }


def _percent(rate: float | None) -> str:
    return "—" if rate is None else f"{rate:.0%}"


def _top(table: dict[str, Doc]) -> str:
    """Các nhóm có lần bị chặn, tối đa `TOP_ROWS`: `nhãn chặn/tổng (tỷ lệ)`."""
    shown = [f"{k} {v['deny']}/{v['total']} ({_percent(v['rate'])})" for k, v in table.items() if v["deny"]]
    more = [f"còn {len(shown) - TOP_ROWS} nhóm (`--json`)"] if len(shown) > TOP_ROWS else []
    return " · ".join(shown[:TOP_ROWS] + more)


def guard_lines(stats: Doc) -> list[str]:
    """Các dòng của `loop stats`: tổng, rồi khi có lần chặn thì thêm tỷ lệ theo mã, theo họ lệnh và số lần thử lại."""
    lines = [
        f"Guard: {stats['decisions']} quyết định · chặn {stats['deny']} ({_percent(stats['deny_rate'])}) · "
        f"BUDGET {stats['budget']} ({_percent(stats['budget_rate'])}) · {stats['sessions']} phiên (AUD-HAR-199)"
    ]
    if stats["deny"]:
        lines += [
            f"  chặn theo mã, trên mọi quyết định: {_top(stats['by_code'])}",
            f"  chặn/tổng theo họ lệnh (lệnh ghép tính cho mọi họ có trong nó): {_top(stats['by_family'])}",
            f"  bị chặn rồi thử lại y nguyên: {stats['retried']} lần",
            "  đây là tỷ lệ chặn, không phải tỷ lệ chặn oan: nhật ký không biết lần chặn nào là oan",
        ]
    return lines
