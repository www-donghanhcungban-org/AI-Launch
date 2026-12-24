"""Màn Ghép blueprint: `GET /api/compose/options`, `GET /api/compose`, `POST /api/blueprint` (SPEC-app §3, T-1931).

Một nguồn sự thật với CLI: danh sách lấy từ `xt.load_docs` theo cùng nhóm `kind` như `xt.py list`, fact từ
`xt.FEATURE_FACTS`; xem trước bằng `xt.compose_split` (mặc định của `compose`, không `--full`, không `--include-may`);
ghi bằng `xt.compose_write` — đúng đường của `compose --out` (giữ tick/miễn trừ theo ID, ghi nguyên tử).

Form mở bằng cấu hình của blueprint đang có (`current`; không đọc được thì `current_error`). Có trạng thái sắp mất → 409
kèm danh sách ID, lý do và `confirm` (băm của đúng danh sách đó), không ghi gì (ADR-0183). Chỉ ghi khi request gửi lại
`confirm` khớp danh sách tính ở chính lần ghi. Không biết đã mất gì (thiếu một tệp của cặp) → `confirm: null`, không có
đường xác nhận; đích không phải blueprint cũng vậy.
"""

from __future__ import annotations

import hashlib
import json
import shlex
import threading
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, NamedTuple, Optional, Tuple, cast

from xt_app.server import Ctx, Routes
from xt_blueprint import StateLoss, check_target

MAX_MARKDOWN = 512 * 1024
DEFAULT_OUT = "BLUEPRINT.md"
LIST_KEYS = ("industry", "add", "feature")
BODY_KEYS = frozenset({"profile", "scale", "out", "include_may", "layout", "confirm", *LIST_KEYS})
LAYOUTS = ("split", "single")
# Cùng nhóm với `xt.py list profiles|industries|modules` (cmd_list).
MODULE_KINDS = ("module", "baseline", "standard")

Reply = Tuple[int, Dict[str, Any]]


class Params(NamedTuple):
    """Đầu vào của một lần ghép, như cờ của `compose`."""

    profile: str
    scale: str
    industry: List[str]
    add: List[str]
    feature: List[str]
    include_may: bool = False
    layout: str = "split"


# Hai lần ghi đồng thời cùng file: đọc bản cũ → ghép → ghi phải tuần tự, không thì lần sau làm mất tick của lần trước.
_WRITE_LOCK = threading.Lock()


def _bad(message: str) -> Reply:
    return 400, {"error": message}


def _config(ctx: Ctx) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """(cấu hình của `BLUEPRINT.md` đang có, lý do không đọc được). Chưa có blueprint → (None, None)."""
    target = _out_path(ctx, DEFAULT_OUT)
    if target is None:
        return None, f"{DEFAULT_OUT} hoặc backlog của nó là symlink hay thư mục"
    backlog = cast(Path, ctx.xt._backlog_path(target))
    try:
        if not (target.exists() and target.read_bytes().strip()):
            lost = backlog.exists() and backlog.read_bytes().strip()
            return None, f"còn {backlog.name} nhưng mất {target.name}" if lost else None
        check_target(ctx.xt, target)
        cfg = ctx.xt.blueprint_config(target)
    except (OSError, ValueError) as exc:
        return None, str(exc)
    if cfg is None or not cfg.profile or not cfg.scale:
        return None, f"không đọc được hồ sơ hoặc quy mô trong frontmatter của {target.name}"
    values = (cfg.profile, cfg.scale, cfg.industries, cfg.extra, cfg.features, cfg.include_may, cfg.layout)
    return Params(*values)._asdict(), None


def _options(ctx: Ctx) -> Reply:
    docs = sorted(ctx.xt.load_docs(ctx.framework)[0], key=lambda d: str(d.rel))

    def by_kind(kind: str) -> List[Dict[str, str]]:
        return [{"slug": str(d.meta.get("slug")), "title": str(d.title)} for d in docs if d.kind == kind]

    current, current_error = _config(ctx)
    return 200, {
        "current": current,
        "current_error": current_error,
        "profiles": by_kind("profile"),
        "industries": by_kind("industry"),
        "modules": [str(d.rel) for d in docs if d.kind in MODULE_KINDS],
        "features": [str(f) for f in ctx.xt.FEATURE_FACTS],
        "scales": [str(s) for s in ctx.xt.SCALES],
    }


def _check_params(ctx: Ctx, profile: Any, scale: Any, lists: Dict[str, Any]) -> Optional[str]:
    if not isinstance(profile, str) or not profile:
        return "thiếu hồ sơ (profile)"
    if scale not in ctx.xt.SCALES:
        return f"quy mô phải là một trong {', '.join(ctx.xt.SCALES)}"
    for key, val in lists.items():
        if not isinstance(val, list) or not all(isinstance(v, str) for v in val):
            return f"{key} phải là danh sách chuỗi"
    return None


def _query_params(ctx: Ctx) -> Tuple[Optional[str], Params]:
    q = ctx.query
    bad = Params("", "", [], [], [])
    profile, scale = q.get("profile", []), q.get("scale", [])
    lists = {k: q.get(k, []) for k in LIST_KEYS}
    may, layout = q.get("include_may", ["false"]), q.get("layout", ["split"])
    if len(profile) != 1 or len(scale) != 1:
        return "cần đúng một profile và một scale", bad
    if may not in (["true"], ["false"]) or layout not in [[v] for v in LAYOUTS]:
        return "include_may là true hoặc false; layout là split hoặc single", bad
    err = _check_params(ctx, profile[0], scale[0], lists)
    params = Params(profile[0], scale[0], lists["industry"], lists["add"], lists["feature"], may == ["true"], layout[0])
    return err, params


def _count_levels(ctx: Ctx, *texts: str) -> Dict[str, int]:
    counts = {lv: 0 for lv in ctx.xt.LEVELS}
    for text in texts:
        for line in text.splitlines():
            m = ctx.xt.ITEM_RE.match(line)
            if m:
                counts[m["level"]] += 1
    return counts


def _truncate(text: str) -> Tuple[str, bool]:
    raw = text.encode("utf-8")
    if len(raw) <= MAX_MARKDOWN:
        return text, False
    return raw[:MAX_MARKDOWN].decode("utf-8", errors="ignore"), True


def _command(ctx: Ctx, p: Params) -> str:
    """Lệnh `compose` tương đương, chạy ở gốc dự án (dự án đích: `.xtemplates/scripts/xt.py`; repo khung: `scripts/xt.py`)."""
    head = str(ctx.xt.xt_cmd(ctx.base))
    default_framework = (ctx.base / head.split()[1]).resolve().parent.parent / "framework"
    args: List[str] = []
    if ctx.framework.resolve() != default_framework:
        args += ["--framework", str(ctx.framework.resolve())]
    args += ["compose", "--profile", p.profile, "--scale", p.scale]
    for flag, values in (("--industry", p.industry), ("--add", p.add), ("--feature", p.feature)):
        args += [x for v in values for x in (flag, v)]
    args += ["--include-may"] * p.include_may + ["--full"] * (p.layout == "single")
    return f"{head} {shlex.join([*args, '--out', DEFAULT_OUT])}"


def _preview(ctx: Ctx, p: Params, promoted: List[str]) -> Tuple[str, str]:
    """(tệp chính, backlog) như `compose` sẽ ghi; bản một tệp thì backlog rỗng."""
    head = (ctx.framework, p.profile, p.industry, p.scale, p.include_may)
    kw: Dict[str, Any] = {"extra": p.add, "features": p.feature, "promoted": promoted}
    if p.layout == "single":
        return cast(str, ctx.xt.compose(*head, **kw)), ""
    return cast(Tuple[str, str], ctx.xt.compose_split(*head, **kw))


def _compose(ctx: Ctx) -> Reply:
    err, params = _query_params(ctx)
    if err is not None:
        return _bad(err)
    promoted: List[str] = []
    try:
        main, backlog = _preview(ctx, params, promoted)
    except (SystemExit, ValueError, KeyError) as exc:
        return _bad(str(exc))
    markdown, truncated = _truncate(main)
    return 200, {
        "counts": _count_levels(ctx, main, backlog),
        "markdown": markdown,
        "truncated": truncated,
        "promoted": [str(i) for i in promoted],
        "command": _command(ctx, params),
    }


def _out_path(ctx: Ctx, out: Any) -> Optional[Path]:
    """Đường ghi trong dự án: chuỗi POSIX tương đối, đuôi `.md`, không `..`/thành phần ẩn/`\\`; sau resolve nằm trong
    `ctx.base`; file chính và backlog không là symlink hay thư mục. Sai → None."""
    if not isinstance(out, str) or not out.endswith(".md") or "\\" in out or "\x00" in out:
        return None
    rel = PurePosixPath(out)
    if rel.is_absolute() or any(part.startswith(".") for part in rel.parts):
        return None
    base = ctx.base.resolve()
    target = (base / rel).resolve()
    if base not in target.parents:
        return None
    backlog = cast(Path, ctx.xt._backlog_path(target))
    if any(p.is_symlink() or p.is_dir() for p in (base / rel, target, backlog)):
        return None
    return target


def _not_blueprint(ctx: Ctx, target: Path) -> Optional[str]:
    """File có sẵn mà không phải blueprint/backlog do `compose` sinh (front-matter `kind`) → tên file đó; app chỉ ghi
    blueprint (ADR-0038 §2, AUD-SEC-103), không ghi đè README/AGENTS/ADR… Chưa có file → None."""
    backlog = cast(Path, ctx.xt._backlog_path(target))
    for path, kind in ((target, "blueprint"), (backlog, "blueprint-backlog")):
        if not path.exists():
            continue
        try:
            meta = ctx.xt.parse_frontmatter(path.read_text(encoding="utf-8"))[0]
        except (UnicodeDecodeError, ValueError):
            meta = {}
        if meta.get("kind") != kind:
            return path.name
    return None


def _confirm_token(loss: StateLoss) -> Optional[str]:
    """Băm của đúng danh sách sắp mất (lý do + ID). Có lý do không kèm ID (không biết mất gì) → None: không xác nhận được."""
    if not all(ids for _, ids in loss.losses):
        return None
    blob = json.dumps([[why, sorted(ids)] for why, ids in loss.losses], ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _conflict(loss: StateLoss) -> Reply:
    return 409, {
        "error": str(loss),
        "removed": loss.removed,
        "losses": [{"why": why, "ids": ids} for why, ids in loss.losses],
        "confirm": _confirm_token(loss),
    }


def _write_params(ctx: Ctx, body: Dict[str, Any]) -> Tuple[Optional[str], Params]:
    bad = Params("", "", [], [], [])
    unknown = sorted(set(body) - BODY_KEYS)
    if unknown:
        return "tham số lạ: " + ", ".join(unknown), bad
    lists = {k: body.get(k, []) for k in LIST_KEYS}
    may, layout = body.get("include_may", False), body.get("layout", "split")
    if not isinstance(may, bool) or layout not in LAYOUTS:
        return "include_may là true hoặc false; layout là split hoặc single", bad
    if not isinstance(body.get("confirm", ""), str):
        return "confirm phải là chuỗi máy chủ đã trả", bad
    err = _check_params(ctx, body.get("profile"), body.get("scale"), lists)
    if err is not None:
        return err, bad
    params = Params(body["profile"], body["scale"], lists["industry"], lists["add"], lists["feature"], may, layout)
    return None, params


def _blueprint(ctx: Ctx) -> Reply:
    body = ctx.body or {}
    err, p = _write_params(ctx, body)
    if err is not None:
        return _bad(err)
    target = _out_path(ctx, body.get("out", DEFAULT_OUT))
    if target is None:
        return _bad("out phải là đường tương đối .md trong dự án (không .., không file ẩn, không symlink)")
    other = _not_blueprint(ctx, target)
    if other is not None:
        return _bad(f"{other} có sẵn và không phải blueprint (front-matter `kind`) — app chỉ ghi blueprint")
    base = ctx.base.resolve()

    def confirmed(loss: StateLoss) -> bool:
        token = _confirm_token(loss)
        return token is not None and body.get("confirm") == token

    try:
        with _WRITE_LOCK:
            res = ctx.xt.compose_write(
                ctx.framework,
                p.profile,
                p.industry,
                p.scale,
                p.include_may,
                target,
                extra=p.add,
                features=p.feature,
                full=p.layout == "single",
                quiet=True,
                confirmed=confirmed,
            )
    except StateLoss as exc:
        return _conflict(exc)
    except (SystemExit, ValueError, KeyError) as exc:
        return _bad(str(exc))
    return 200, {
        "written": [Path(f).relative_to(base).as_posix() for f in res["written"]],
        "kept": int(res["kept"]),
        "dropped": int(res["dropped"]),
        "stale": int(res["stale"]),
        "removed": [str(i) for i in res["removed"]],
    }


ROUTES: Routes = {
    ("GET", "/api/compose/options"): _options,
    ("GET", "/api/compose"): _compose,
    ("POST", "/api/blueprint"): _blueprint,
}

SMOKE = {"/api/compose": "profile=cli-tool&scale=S"}
