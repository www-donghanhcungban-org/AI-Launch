"""`doctor`: gói mẫu đã cài sắp hết hoặc đã hết `support_until` (T-5800).

Trước đây ngày này chỉ có test của khung đọc nên dự án đích không biết gói mình dùng đã hết hỗ trợ. Dự án đích: xét các gói
ghi ở `packs` của `.xtemplates/manifest.json`; repo khung: xét mọi gói trong `framework/templates/packs/`. Chỉ cảnh báo:
hết hỗ trợ là việc phải quyết, không phải lỗi cài. Chỉ stdlib.
"""

from __future__ import annotations

import datetime
import json
from pathlib import Path
from types import ModuleType
from typing import Any

WARN_DAYS = 45
PACKS = Path("framework") / "templates" / "packs"


def _json(path: Path) -> dict[str, Any]:
    """Object JSON; tệp thiếu, hỏng hoặc không phải object → {}."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def installed(base: Path) -> list[Path]:
    """Tệp `pack.json` cần xét, theo thứ tự id."""
    home = base / ".xtemplates"
    if (home / "manifest.json").is_file():
        packs = _json(home / "manifest.json").get("packs")
        names = sorted(packs) if isinstance(packs, dict) else []
        return [home / PACKS / name / "pack.json" for name in names]
    return sorted((base / PACKS).glob("*/pack.json"))


def problem(path: Path, today: datetime.date) -> str | None:
    """Một dòng cảnh báo cho gói sắp hết, đã hết hoặc không đọc được hạn; còn xa hạn → None."""
    name = path.parent.name
    raw = _json(path).get("support_until")
    try:
        until = datetime.date.fromisoformat(str(raw))
    except ValueError:
        return f"gói `{name}`: không đọc được `support_until` — nâng khung hoặc cài lại gói"
    left = (until - today).days
    if left > WARN_DAYS:
        return None
    state = f"đã hết hỗ trợ từ {until}" if left < 0 else f"hết hỗ trợ ngày {until} (còn {left} ngày)"
    return f"gói `{name}` {state} — nâng khung lên bản đã gia hạn gói, hoặc tự nhận phần bảo trì starter"


def doctor(runtime: ModuleType, base: Path, today: datetime.date | None = None) -> list[Any]:
    day = today or datetime.date.today()
    found = [problem(path, day) for path in installed(base)]
    return [runtime.Finding("pack", "warn", msg) for msg in found if msg]
