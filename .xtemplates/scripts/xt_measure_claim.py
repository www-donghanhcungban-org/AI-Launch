"""Cách kiểm phải đo đúng điều mục đòi (T-5834, R-63): `xt.py validate` đỏ khi một mục MUST/SHOULD đòi INP mà phần
"Kiểm" chỉ có Lighthouse. Lighthouse tải trang không có người thao tác nên không đo được INP
(nguồn: framework/07-frontend/performance-web-vitals.md): cần số thực địa (CrUX hoặc RUM `web-vitals`), còn ở lab thì
đòi TBT chứ không đòi INP.

Giới hạn: chỉ nhận ra số đo thực địa qua tên CrUX, RUM, `web-vitals`; "proxy cho INP" không tính là đòi INP."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

CHECK_MARK = "→ Kiểm:"
SOURCE_MARK = "· Nguồn:"
INP_RE = re.compile(r"\bINP\b")
PROXY_RE = re.compile(r"\bproxy\b[^;,.()]{0,30}\bINP\b", re.IGNORECASE)
LAB_RE = re.compile(r"\blighthouse|\blhci\b", re.IGNORECASE)
# `(?<![\w/-])`: tên tệp `performance-web-vitals.md` hay URL không phải là phép đo.
FIELD_RE = re.compile(r"\bRUM\b|\bCrUX\b|(?<![\w/-])web-vitals\b", re.IGNORECASE)


def _lab_only(text: str) -> bool:
    demand, _, rest = unicodedata.normalize("NFC", text).partition(CHECK_MARK)
    check = rest.partition(SOURCE_MARK)[0]
    return bool(INP_RE.search(PROXY_RE.sub("", demand)) and LAB_RE.search(check) and not FIELD_RE.search(check))


def claim_errors(items: Iterable[tuple[str, int, str, str]]) -> list[str]:
    """`items`: (tệp không đuôi, dòng, mức, chữ mục). Mục MAY không tính."""
    return [
        f"{rel}.md:{line}: mục {level} đòi INP nhưng Kiểm chỉ có Lighthouse (lab không đo INP) — thêm số thực địa "
        "CrUX/RUM, hoặc đổi mệnh đề lab sang TBT"
        for rel, line, level, text in items
        if level != "MAY" and _lab_only(text)
    ]
