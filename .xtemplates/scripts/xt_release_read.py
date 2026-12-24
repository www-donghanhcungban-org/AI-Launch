"""Phần đọc tệp của cổng phát hành/ký (`release-check`, `release-sign`, `next-step`) tách khỏi `xt.py`; `xt.py` truyền
chính nó (`core`). Mọi chỗ không đọc chắc được lệch về phía chặt: không duyệt, không bỏ lời từ chối."""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any, Optional

Reading = Callable[[Iterable[object]], bool]  # `all`: hai cách đọc tiêu đề đều khớp (duyệt); `any`: một (từ chối)


def names_version(core: ModuleType, name: str, text: str, version: str, reading: Reading = all) -> bool:
    """GO-NO-GO này của `version` (AUD-HAR-200): đuôi tên file `-v<VERSION>.md` hay dòng tiêu đề `# ` đầu tiên ngoài
    frontmatter chứa `v?<VERSION>` nguyên token (`-rc1`, `.1`, `11.2.0` không khớp) — không quét toàn văn. Tiêu đề đọc
    hai cách (AUD-HAR-216): văn bản thô (guard khoá dòng này) và phần người ký thấy (`_markdown_shown`)."""
    ver = re.escape(version)
    if re.search(rf"(?<![\w.])v?{ver}\.md$", name):
        return True
    body = core.GO_FRONT_RE.sub("", text.lstrip("\ufeff"), count=1)
    titles = (re.search(r"^# .*$", t, re.M) for t in (body, core._markdown_shown(body)))
    return reading([bool(t and re.search(rf"(?<![\w.])v?{ver}(?![\w-]|\.\w)", t[0])) for t in titles])


def seen(core: ModuleType, text: str) -> str:
    """Phần của GO-NO-GO được tính là DUYỆT: `_markdown_shown` (đúng bản guard đọc lúc ghi) trừ dòng nằm trong HTML vắt
    nhiều dòng mà trình xem ẩn (AUD-HAR-324). Không dùng thay bản đủ ở chỗ tìm lý do CHẶN (dòng chưa phải GO, dòng ký
    `agent`, lời từ chối): ẩn một dòng chặn là nới; `hidden_row` lo phần đó."""
    shown = str(core._markdown_shown(text))
    ts = core.addon("text_scan")
    return str(ts.shown_inline(shown)) if ts else shown


def _seen_cells(core: ModuleType, text: str) -> list[list[str]]:
    return list(core._go_sign_cells(text, lambda raw: seen(core, raw)))


def signed(core: ModuleType, text: str) -> bool:
    """§5 có dòng ký mà người mở tệp thấy, tên không vô hình."""
    return any(core._go_visible_name(cells[1]) for cells in _seen_cells(core, text))


def hidden_row(core: ModuleType, rel: str, text: str) -> str:
    """Lý do chờ người khi một dòng ký §5 nằm trong HTML vắt nhiều dòng; rỗng = mọi dòng ký đều hiện."""
    if list(core._go_sign_cells(text)) == _seen_cells(core, text):
        return ""
    return f"{rel}: có dòng ký §5 nằm trong thẻ HTML vắt nhiều dòng, người mở tệp không thấy — bỏ thẻ rồi ký lại"


def go_docs(core: ModuleType, base: Path, version: str, reading: Reading = all) -> Iterator[tuple[str, str]]:
    """(đường tương đối, nội dung) của mọi `GO-NO-GO*.md` của `v<version>` ở `GO_NO_GO_DIRS`; lỗi đọc hay tệp thật nằm
    ngoài dự án qua symlink (không được chụp/khôi phục — AUD-HAR-428) → OSError có tên file (bên gọi coi là FAIL)."""
    for d in core.GO_NO_GO_DIRS:
        for p in sorted((base / d).glob("GO-NO-GO*.md")):
            rel = p.relative_to(base).as_posix()
            if not p.resolve().is_relative_to(base.resolve()):
                raise OSError(f"{rel}: GO-NO-GO nằm ngoài dự án qua symlink — không đọc")
            try:
                text = p.read_text(encoding="utf-8")
            except (OSError, ValueError) as exc:
                raise OSError(f"không đọc được {rel}: {exc}") from exc
            if names_version(core, p.name, text, version, reading):
                yield rel, text


def present(files: Iterable[Path]) -> Optional[list[Path]]:
    """Các sổ máy có mặt (kể cả symlink gãy); chỉ "không tồn tại" mới là vắng — không `lstat` được vì lý do khác (quyền,
    I/O) → None, bên gọi từ chối (AUD-HAR-375: `os.path.lexists` trả False khi thiếu quyền)."""
    found: list[Path] = []
    for f in files:
        try:
            os.lstat(f)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            return None
        found.append(f)
    return found


def dirty_tree_step(facts: dict[str, Any]) -> Optional[dict[str, Any]]:
    """`release-check` trên chính HEAD đã FAIL `tree` mà file vẫn đổi: chạy lại không ra khác — phải commit hoặc bỏ thay
    đổi trước (AUD-HAR-168). Không phải ca đó → None."""
    s = facts["signoff"]
    rel, changed = s["release"], s["release_changed"]
    if not (rel and changed and rel["head"] == facts["head"] and "tree" in rel["fails"]):
        return None
    return {
        "action": "replan",
        "reason": f"cây bẩn ({', '.join(changed[:3])}) — commit hoặc bỏ thay đổi rồi chạy lại release-check",
        "missing": ["`tree` PASS"],
    }
