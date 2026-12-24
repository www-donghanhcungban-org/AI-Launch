"""Loại `adr-headings` (BASE-DOC-003, MADR 4.0.0): ADR phải có đề mục bối cảnh, phương án đã xét, quyết định và hệ quả.
Xét mọi tệp `NNNN-*.md`, trừ tên đặt theo ngày; repo có ADR cũ không được sửa thì khai mốc bằng `--opt from=N` (repo
khung: 183). Báo: `ADR000` không đọc được; `ADR001` thiếu đề mục. Đề mục cấp 2 hay 3, ngoài khối mã; một đề mục được gộp
nhiều phần (`Bối cảnh và lựa chọn`)."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from . import CheckError, Finding, read_text

HELP = "ADR mới thiếu đề mục bối cảnh, phương án đã xét, quyết định hoặc hệ quả"
SUFFIXES = (".md",)
OPTS = ("ignore", "from")
NAME_RE = re.compile(r"(?!(?:19|20)\d\d-\d\d-\d\d[-.])([0-9]{4})-.*\.md", re.ASCII)  # bỏ tên đặt theo ngày
FENCE_RE = re.compile(r"^(```|~~~).*?^\1", re.MULTILINE | re.DOTALL)
HEADING_RE = re.compile(r"^###? +(.+)$", re.MULTILINE)
SECTIONS = (
    ("bối cảnh", re.compile(r"^(bối cảnh|context)")),
    ("phương án đã xét", re.compile(r"phương án|lựa chọn|considered options")),
    ("quyết định", re.compile(r"^(quyết định|decision outcome|decision$)")),
    ("hệ quả", re.compile(r"^(hệ quả|consequences)")),
)


def _missing(text: str) -> list[str]:
    body = FENCE_RE.sub("", unicodedata.normalize("NFC", text))
    headings = [h.strip().lower() for h in HEADING_RE.findall(body)]
    return [label for label, pattern in SECTIONS if not any(pattern.search(h) for h in headings)]


def check(files: list[Path], opts: dict[str, str]) -> list[Finding]:
    ignore = {code for code in opts.get("ignore", "").split(",") if code}
    first = opts.get("from", "1")
    if not first.isdecimal():
        raise CheckError(f"--opt from nhận số ADR, không phải {first!r}")
    found: list[Finding] = []
    for path in files:
        number = NAME_RE.fullmatch(path.name)
        if number is None or int(number[1]) < int(first):
            continue
        text = read_text(path)
        if text is None:
            found.append(Finding(str(path), 0, "ADR000", "không đọc được dưới dạng UTF-8 (hoặc quá lớn)"))
        elif missing := _missing(text):
            found.append(Finding(str(path), 0, "ADR001", f"thiếu đề mục: {', '.join(missing)}"))
    return [f for f in found if f.code not in ignore]
