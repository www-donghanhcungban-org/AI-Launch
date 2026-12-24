"""Văn bản pháp luật hết hiệu lực (T-5803, R-05): bảng `framework/superseded-laws.json`, `xt.py validate` đỏ khi một
mục MUST/SHOULD còn dẫn văn bản trong bảng mà không nói văn bản thay thế.

Giới hạn: chỉ nhận dẫn chiếu có số và năm (`123/2020/NĐ-CP`, `NĐ 123/2020`, `Luật … 24/2018`); dẫn bằng tên trần
("Luật ANM 2018") không nhận ra — đó là việc của lượt rà nguồn."""

from __future__ import annotations

import datetime as dt
import json
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

FILE_NAME = "superseded-laws.json"
NUMBER_RE = re.compile(r"(\d+/\d{4})/(NĐ|TT|QH|QĐ)[\w-]*")
# Chữ đứng trước số khi dẫn tắt. Có chữ loại mới tính: `07/2025` trần là tháng/năm, không phải số văn bản.
_CHAIN = r"(?:\s*số)?\s*:?\s*(?:\d+/\d{4}(?:/[\w-]+)?\s*(?:\+|,|&|và)\s*)*"
_OTHER = r"\b(?:N[ĐD]|TT|Q[ĐD]|Nghị định|Thông tư|Quyết định|ngày|tháng)\b"
_LEADS = {
    "NĐ": r"(?:N[ĐD]|Nghị định)" + _CHAIN,
    "TT": r"(?:TT|Thông tư)" + _CHAIN,
    "QĐ": r"(?:Q[ĐD]|Quyết định)" + _CHAIN,
    "QH": rf"Luật(?:(?!{_OTHER})[^;.()|·+]){{0,60}}?",  # tên luật đứng giữa "Luật" và số
}


@dataclass(frozen=True)
class Law:
    number: str
    replaced_by: tuple[str, ...]
    since: dt.date


def _cites(text: str, number: str) -> bool:
    match = NUMBER_RE.fullmatch(number)
    assert match is not None  # số đã qua `_row`
    short, kind = match.groups()
    if short not in text:
        return False
    full = rf"(?<![\w/]){re.escape(number).replace('Đ', '[ĐD]')}(?![\w-])"
    brief = rf"(?<!\w){_LEADS[kind]}(?<![\d/]){short}(?![\d/])"
    return re.search(f"{full}|{brief}", text, re.IGNORECASE) is not None


def _row(raw: object) -> Law | None:
    """Một dòng bảng; thiếu hoặc sai trường → None."""
    if not isinstance(raw, dict):
        return None
    number, replaced = raw.get("law"), raw.get("replaced_by")
    if not isinstance(replaced, list) or not replaced:
        return None
    if not all(isinstance(n, str) and NUMBER_RE.fullmatch(n) for n in [number, *replaced]):
        return None
    source = raw.get("source")
    if not isinstance(source, str) or not source:
        return None
    try:
        since = dt.date.fromisoformat(str(raw.get("from")))
        dt.date.fromisoformat(str(raw.get("checked")))
    except ValueError:
        return None
    return Law(str(number), tuple(replaced), since)


def load_laws(root: Path) -> tuple[list[Law], list[str]]:
    """(các dòng dùng được, lỗi). Không có tệp → không kiểm (khung tối giản)."""
    path = root / FILE_NAME
    if not path.exists():
        return [], []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [], [f"{FILE_NAME}: không đọc được ({type(exc).__name__})"]
    rows = data.get("laws") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return [], [f'{FILE_NAME}: cần object có danh sách "laws"']
    laws: dict[str, Law] = {}
    errors: list[str] = []
    for index, raw in enumerate(rows, start=1):
        law = _row(raw)
        if law is None:
            errors.append(f"{FILE_NAME}: dòng {index} thiếu hoặc sai law/replaced_by/from/source/checked")
        elif law.number in laws:
            errors.append(f"{FILE_NAME}: dòng {index} khai trùng {law.number}")
        else:
            laws[law.number] = law
    return list(laws.values()), errors


def law_errors(root: Path, items: Iterable[tuple[str, int, str, str]], today: dt.date | None = None) -> list[str]:
    """`items`: (tệp không đuôi, dòng, mức, chữ mục). Mục MAY và văn bản chưa tới ngày hết hiệu lực không tính."""
    laws, errors = load_laws(root)
    day = today or dt.date.today()
    due = [law for law in laws if law.since <= day]
    for rel, line, level, raw in items:
        if level == "MAY":
            continue
        text = unicodedata.normalize("NFC", raw)
        errors += [
            f"{rel}.md:{line}: mục {level} dẫn {law.number} hết hiệu lực từ {law.since.isoformat()} — nêu văn bản "
            f"thay thế ({', '.join(law.replaced_by)}) hoặc sửa dẫn chiếu"
            for law in due
            if _cites(text, law.number) and not any(_cites(text, new) for new in law.replaced_by)
        ]
    return errors
