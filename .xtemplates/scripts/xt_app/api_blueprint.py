"""`GET /api/blueprint` — tiến độ BLUEPRINT.md (SPEC-app §3, màn F-004).

Đếm theo mức, `bad_lines`, `bad_waivers`, `waiver_warnings` lấy nguyên từ `xt.blueprint_status`; phần theo module chỉ đọc
lại cùng file bằng `xt.ITEM_RE` và heading `## `…`###### ` (module = heading gần nhất phía trên mục), không có parser riêng.
Danh sách mục mở được lọc (`level`, `q`) trên toàn bộ rồi mới cắt ở `MAX_OPEN` (R-61): `matched` là số thật.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple, Union, cast

from xt_app.server import Ctx, Routes

DEFAULT_PATH = "BLUEPRINT.md"
MAX_OPEN = 200
MAX_TEXT = 300
MAX_QUERY = 200
LEVELS = ("MUST", "SHOULD")  # mức lọc được; MAY không tính tiến độ
FIRST = ("IND-", "PRF-")  # mục ngành rồi mục hồ sơ lên đầu, còn lại giữ thứ tự trong file
PARAMS = frozenset({"path", "level", "q"})
NO_MODULE = "(chưa có module)"
HEADING_RE = re.compile(r"^#{2,6}[ \t]+(\S.*?)[ \t]*#*[ \t]*$")

Reply = Tuple[int, Dict[str, Any]]
Items = Dict[str, List[Dict[str, str]]]  # mức → mục mở, chữ chưa cắt


def _bad(message: str) -> Reply:
    return 400, {"error": message}


def _filter(ctx: Ctx) -> Union[str, Tuple[str, str]]:
    """`(level, q)` đã kiểm; sai → câu giải thích cho 400."""
    unknown = sorted(set(ctx.query) - PARAMS)
    if unknown:
        return "tham số lạ: " + ", ".join(unknown)
    if any(len(v) > 1 for v in ctx.query.values()):
        return "mỗi tham số chỉ được truyền một lần"
    level = ctx.query.get("level", [LEVELS[0]])[0]
    if level not in LEVELS:
        return "level phải là MUST hoặc SHOULD"
    q = unicodedata.normalize("NFC", ctx.query.get("q", [""])[0])
    if len(q) > MAX_QUERY:
        return f"q dài quá {MAX_QUERY} ký tự"
    if any(unicodedata.category(c) == "Cc" for c in q):
        return "q không được chứa ký tự điều khiển"
    return level, q.strip()


def _rel_path(ctx: Ctx) -> Optional[str]:
    """`path` từ query: POSIX tương đối, không `..`, đuôi `.md`; sai → None."""
    raw = (ctx.query.get("path") or [DEFAULT_PATH])[0]
    if not raw or "\\" in raw or "\x00" in raw:
        return None
    p = PurePosixPath(raw)
    if p.is_absolute() or ".." in p.parts or p.suffix != ".md":
        return None
    return p.as_posix()


def _inside(base: Path, target: Path) -> bool:
    return target.resolve().is_relative_to(base.resolve())


def _scan(ctx: Ctx, files: List[Path], bad_waivers: List[str]) -> Tuple[Dict[str, List[int]], Items]:
    """Một lượt qua blueprint + backlog: đếm theo module [must_done, must_total, should_done, should_total] và mục mở.
    `~` (miễn/không áp dụng) tính là đã giải quyết, trừ mục có trong `bad_waivers`: `--strict` đỏ vì nó nên còn mở."""
    invalid = {w.split(" ", 1)[0] for w in bad_waivers}  # `<ID> (dòng N: lý do)`
    item_re = ctx.xt.ITEM_RE
    modules: Dict[str, List[int]] = {}
    opened: Items = {level: [] for level in LEVELS}
    for f in files:
        try:
            raw = f.read_text(encoding="utf-8")
        except OSError:  # backlog khai mà thiếu: đã có ở bad_lines của blueprint_status
            continue
        module = NO_MODULE
        for line in unicodedata.normalize("NFC", raw).splitlines():
            h = HEADING_RE.match(line)
            if h:
                module = h[1]
                continue
            m = item_re.match(line)
            if not m or m["level"] == "MAY":
                continue
            row = modules.setdefault(module, [0, 0, 0, 0])
            k = 0 if m["level"] == "MUST" else 2
            row[k + 1] += 1
            if m["state"] in "xX" or m["state"] == "~" and m["id"] not in invalid:
                row[k] += 1
            else:
                opened[m["level"]].append({"id": m["id"], "module": module, "text": m["text"]})
    return modules, opened


def _short(text: str) -> str:
    """Cắt ở ranh giới từ và ghi "…" để người đọc biết câu còn tiếp."""
    return text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 1].rsplit(" ", 1)[0] + "…"


def _rank(item: Dict[str, str]) -> int:
    return next((n for n, prefix in enumerate(FIRST) if item["id"].startswith(prefix)), len(FIRST))


def _select(opened: Items, level: str, q: str) -> Dict[str, Any]:
    """Lọc trên mọi mục mở của `level`, xếp ngành/hồ sơ lên đầu, rồi mới cắt."""
    needle = q.casefold()
    hits = sorted(
        (it for it in opened[level] if needle in f"{it['id']} {it['module']} {it['text']}".casefold()),
        key=_rank,
    )
    return {
        "level": level,
        "q": q,
        "items": [{**it, "text": _short(it["text"])} for it in hits[:MAX_OPEN]],
        "matched": len(hits),
        "open_total": len(opened[level]),
        "truncated": len(hits) > MAX_OPEN,
    }


def _check_cmd(ctx: Ctx, rel: str) -> str:
    tool = "scripts/xt.py" if (ctx.base / "scripts" / "xt.py").is_file() else ".xtemplates/scripts/xt.py"
    return f"python3 {tool} blueprint-status {rel} --strict"


def _blueprint(ctx: Ctx) -> Reply:
    flt = _filter(ctx)
    if isinstance(flt, str):
        return _bad(flt)
    rel = _rel_path(ctx)
    if rel is None:
        return _bad("path phải là đường dẫn tương đối trong dự án, đuôi .md, không chứa '..'")
    target = ctx.base / rel
    if not _inside(ctx.base, target):
        return _bad("path nằm ngoài dự án")
    if not target.is_file():
        if "path" not in ctx.query:  # mặc định chưa có (dự án mới cài): 200 rỗng như /api/plan, smoke không đỏ
            return 200, {
                "path": None,
                "levels": None,
                "modules": [],
                **_select({level: [] for level in LEVELS}, *flt),
                "bad_lines": [],
                "bad_waivers": [],
                "waiver_warnings": [],
                "check_cmd": None,
            }
        return 404, {"error": f"không có file {rel}"}
    try:
        files = cast("List[Path]", ctx.xt.blueprint_files(target))
        if not all(_inside(ctx.base, f) for f in files):
            return _bad("backlog khai ở frontmatter nằm ngoài dự án")
        status = ctx.xt.blueprint_status(target)
        modules, opened = _scan(ctx, files, status["bad_waivers"])
    except (OSError, UnicodeDecodeError):
        return _bad(f"không đọc được {rel} (cần UTF-8)")
    return 200, {
        "path": rel,
        "levels": status["levels"],
        "modules": [
            {"module": k, "must_done": v[0], "must_total": v[1], "should_done": v[2], "should_total": v[3]}
            for k, v in modules.items()
        ],
        **_select(opened, *flt),
        "bad_lines": status["bad_lines"],
        "bad_waivers": status["bad_waivers"],
        "waiver_warnings": status["waiver_warnings"],
        "check_cmd": _check_cmd(ctx, rel),
    }


ROUTES: Routes = {("GET", "/api/blueprint"): _blueprint}
