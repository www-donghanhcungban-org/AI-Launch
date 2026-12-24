"""Hạn của sổ audit cho `xt.py audit check` (T-5798, R-01): `--today` và cảnh báo trước khi cổng đỏ. Chỉ stdlib.

Cảnh báo không đổi mã thoát — hàng `chấp nhận` quá hạn vẫn do `audit_check` làm đỏ. Không có gì để cảnh báo thì không
thêm dòng nào."""

from __future__ import annotations

import datetime as _dt
import re
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Final

SOON_DAYS: Final = 21
CROWD_MAX: Final = 15
LIST_MAX: Final = 10
ISO_DAY_RE: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
ACCEPTED_DUE_RE: Final = re.compile(r"hạn:\s*(\d{4}-\d{2}-\d{2})")  # cùng mẫu với `audit_check`
OPEN_DUE_RE: Final = re.compile(r"hạn:?\s*(\d{4}-\d{2}-\d{2})")  # hàng `mở` ghi tự do, hay thiếu `:`

Due = tuple[_dt.date, str]


def _day(text: str) -> _dt.date | None:
    try:
        return _dt.date.fromisoformat(text)
    except ValueError:
        return None


def parse_today(text: str | None) -> _dt.date | None:
    """Vắng → hôm nay; `YYYY-MM-DD` có thật → ngày đó; còn lại → in lỗi, None (`fromisoformat` còn nhận dạng khác)."""
    if text is None:
        return _dt.date.today()
    day = _day(text) if ISO_DAY_RE.fullmatch(text) else None
    if day is None:
        print(f"✗ --today phải là YYYY-MM-DD: {text}", file=sys.stderr)
    return day


def _dues(rows: Iterable[Mapping[str, str]], state: str, pattern: re.Pattern[str]) -> list[Due]:
    out = []
    for row in rows:
        found = pattern.search(row.get("Ghi chú", "")) if row.get("Trạng thái") == state else None
        day = _day(found.group(1)) if found else None
        if day is not None:
            out.append((day, row.get("ID") or "(dòng thiếu ID)"))
    return sorted(out)


def _named(dues: Sequence[Due]) -> str:
    text = ", ".join(f"{fid} ({day})" for day, fid in dues[:LIST_MAX])
    more = len(dues) - LIST_MAX
    return f"{text}, … và {more} hàng nữa" if more > 0 else text


def _weekly(dues: Sequence[Due]) -> str:
    weeks = Counter(day - _dt.timedelta(days=day.weekday()) for day, _ in dues)
    return " · ".join(f"{monday}: {count}" for monday, count in sorted(weeks.items()))


def warnings(rows: Sequence[Mapping[str, str]], today: _dt.date) -> list[str]:
    """Dòng cảnh báo cho các hàng `## Phát hiện`: sắp hết hạn · dồn một ngày · `mở` quá hạn · bảng theo tuần."""
    ahead = [d for d in _dues(rows, "chấp nhận", ACCEPTED_DUE_RE) if d[0] >= today]
    out: list[str] = []
    soon = [d for d in ahead if (d[0] - today).days <= SOON_DAYS]
    if soon:
        out.append(f"{len(soon)} hàng `chấp nhận` hết hạn trong {SOON_DAYS} ngày: {_named(soon)}")
    out += [
        f"{day} có {count} hàng `chấp nhận` cùng hạn (quá {CROWD_MAX}) — giãn hạn hoặc xử lý trước"
        for day, count in sorted(Counter(day for day, _ in ahead).items())
        if count > CROWD_MAX
    ]
    late = [d for d in _dues(rows, "mở", OPEN_DUE_RE) if d[0] < today]
    if late:
        out.append(f"{len(late)} hàng `mở` đã quá hạn (không làm đỏ): {_named(late)}")
    if out and ahead:
        out.append(f"hàng `chấp nhận` hết hạn theo tuần (thứ Hai): {_weekly(ahead)}")
    return out
