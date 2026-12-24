"""So `BLUEPRINT.md` của dự án với khung đang cài (R-11, T-5810): mục thêm, bớt, đổi chữ, đổi mức và lệnh ghép lại. Chỉ đọc,
chỉ cảnh báo; `doctor`, `release-check`, `install.py` dùng chung. Mô-đun không import `xt`: nhận `core` là mô-đun `xt`. Chỉ
stdlib."""

from __future__ import annotations

import os
import shlex
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Protocol

import xt_blueprint as blueprint
import xt_blueprint_pair as pairs

REASON_MAX = 200  # lỗi khung có thể liệt kê hàng chục dòng; cảnh báo chỉ một dòng


class Core(blueprint.Core, Protocol):
    """Phần của `xt` mà nhóm này dùng; test AST ở `test_ops_setup_edges` giữ khớp hai phía."""

    read_state: Callable[[Path], Optional[Dict[str, Any]]]


class Drift(NamedTuple):
    """Lệch của blueprint so với khung. `problem` khác rỗng: không so được, các danh sách không có nghĩa."""

    added: List[str] = []
    removed: List[str] = []
    reworded: List[str] = []
    releveled: List[str] = []
    built: str = ""
    installed: str = ""
    problem: str = ""


def compare(core: Core, path: Path, root: Path) -> Optional[Drift]:
    """None: không có blueprint, hoặc khớp khung ở `root`. Không đọc hay dựng lại được cấu hình → `Drift(problem=…)`."""
    if not path.is_file():
        return None
    try:
        return _compare(core, path, root)
    except (OSError, ValueError, SystemExit) as exc:  # SystemExit: khung lỗi, hồ sơ/ngành/module không còn
        return Drift(problem=" ".join(str(exc).split())[:REASON_MAX])


def _read_pair(core: Core, path: Path, cfg: blueprint.Config) -> List[str]:
    """[tệp chính, backlog (rỗng với bản một tệp)]; cặp thiếu hay lệch → ValueError."""
    main = path.read_bytes().decode("utf-8")
    declared = core.blueprint_files(path)[1:]
    if cfg.layout == "split" and not (declared and declared[0].is_file()):
        raise ValueError("thiếu backlog của bản hai tệp")
    backlog = declared[0].read_bytes().decode("utf-8") if declared else None
    if problem := pairs.pair_problem(path, main, backlog):
        raise ValueError(problem)
    return [main, backlog or ""]


def _compare(core: Core, path: Path, root: Path) -> Optional[Drift]:
    cfg = blueprint.blueprint_config(core, path)
    if cfg is None or not cfg.profile or not cfg.scale:
        raise ValueError("không đọc được hồ sơ hoặc quy mô ở frontmatter")
    main, backlog = _read_pair(core, path, cfg)
    features = blueprint.norm_features(core, cfg.features)
    given = cfg._replace(features=features, framework="", compose_id="", fmt=blueprint.FORMAT)
    ordered, now = blueprint._prepare(core, root, given)
    if cfg.compose_id == now.compose_id:  # cùng đầu vào, cùng mục: khỏi ghép lại
        return None
    sections, _ = blueprint._compose_sections(core, root, ordered, cfg.scale, cfg.include_may, features=features)
    own = main.split(f"\n{blueprint.OWN_HEADING}", 1)[0]  # mục riêng của dự án không phải của khung
    was, unread = blueprint._read_items(core, f"{own}\n{backlog}")
    new = blueprint._read_items(core, "\n".join(sections))[0]

    def level(item: blueprint.Old) -> str:
        found = core.ITEM_RE.match(item.line)
        return found["level"] if found else ""

    both = [i for i in new if i in was]
    changes = (
        [i for i in new if i not in was and i not in dict(unread)],
        [i for i in was if i not in new],
        [i for i in both if blueprint.reworded(core, was[i], new[i].text, new[i].norm)],
        [i for i in both if level(was[i]) != level(new[i])],
    )
    return Drift(*changes, built=cfg.framework, installed=now.framework) if any(changes) else None


def _command(core: Core, base: Path, path: Path, root: Path, script: Path) -> str:
    """Lệnh ghép lại, chạy ở `base`; `--framework` chỉ khi `root` không phải khung mặc định của `script`."""
    argv = ["python3", os.path.relpath(script, base)]
    if root.resolve() != (script.parent.parent / "framework").resolve():
        argv += ["--framework", os.path.relpath(root, base)]
    return shlex.join([*argv, "compose", "--refresh", "--out", os.path.relpath(path, base)])


def warning(core: Core, base: Path, root: Path, name: str = "", script: Optional[Path] = None) -> str:
    """Một dòng cảnh báo cho dự án ở `base`, hoặc "". `name` vắng → blueprint autopilot đã khai, không thì `BLUEPRINT.md`.
    `script`: `xt.py` mà người dùng sẽ gõ (mặc định là `core`)."""
    name = name or str((core.read_state(base) or {}).get("blueprint") or blueprint.DEFAULT_OUT)
    path = base / name
    found = compare(core, path, root)
    if found is None:
        return ""
    shown = os.path.relpath(path, base)
    if found.problem:
        return f"{shown}: không so được với khung đang cài — {found.problem}"
    groups = (
        ("thêm", found.added),
        ("bớt", found.removed),
        ("đổi chữ", found.reworded),
        ("đổi mức", found.releveled),
    )
    listed = "; ".join(f"{label}{blueprint._id_list(ids)}" for label, ids in groups if ids)
    built, installed = found.built or "bản không ghi phiên bản", found.installed or "bản không rõ phiên bản"
    command = _command(core, base, path, root, script or Path(core.__file__))
    return (
        f"{shown} lệch với khung đang cài (ghép bằng {built}, đang cài {installed}): {listed}. "
        f"Sửa (chạy ở gốc dự án): {command}"
    )
