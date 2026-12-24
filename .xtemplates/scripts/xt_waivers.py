"""Hạn của miễn trừ MUST và lệnh kiểm rỗng của blueprint (T-5820). Chỉ stdlib, không đọc tệp, không tự lấy giờ: nơi gọi
truyền `today`.

Định dạng hạn: `Hạn: YYYY-MM-DD` trong ghi chú của mục `[~] … — Miễn:`; miễn trừ còn hiệu lực hết ngày đó. Bản cũ không
ghi hạn vẫn hợp lệ, chỉ bị cảnh báo. Ngày viết dạng số mà không có thật, hay đã qua, là miễn trừ không hợp lệ."""

from __future__ import annotations

import datetime as dt
import re
import shlex

DUE_RE = re.compile(r"(?<!\w)Hạn\s*:\s*([0-9]{4}-[0-9]{1,2}-[0-9]{1,2})(?![0-9])")
ISO_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
APPROVED_ON_RE = re.compile(r"Duyệt\s*:\s*[\"“][^\"”]{3,}[\"”]\s*\(?([0-9]{4}-[0-9]{2}-[0-9]{2})")
NOOP_RE = re.compile(
    r"(?:true|:|(?:/usr)?/bin/true|exit\s+0|echo(?:\s[^|&<>$`()]*)?|printf\s+[^-\s%|&<>$`()][^%|&<>$`()]*)"
)
# Phần lệnh có thể kết thúc shell hay đổi cách nó chạy (`set -e`, `exit 1`, `trap`, `. tệp`, `$LENH`, `${X:?}`, chú thích…):
# phần sau chưa chắc chạy, nên không kết luận. Chỉ xét ở vị trí tên lệnh: `pnpm exec … || true` vẫn là lệnh rỗng.
SHELL_RE = re.compile(
    r"(?:^|[({&|!]\s*|\b(?:if|elif|then|else|do|while|until|time|command|builtin)\s+)"
    r"(?:\\?(?:set|trap|exit|exec|eval|source|return|kill|shopt|readonly)(?![\w./-])|\.\s|\"?\$)"
    r"|\$\{[^}]*\?|\$\(\(|\(\)|(?:^|\s)#"
)
SPLIT_RE = re.compile(r"(&&|\|\||;)")


def real_date(text: str) -> dt.date | None:
    """`YYYY-MM-DD` có thật; dạng khác hoặc ngày không tồn tại (`2026-13-40`) → None."""
    if not ISO_RE.fullmatch(text):
        return None
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def due_problem(seg: str, today: dt.date) -> str | None:
    """Lý do hạn làm miễn trừ mất hiệu lực (hậu tố thông báo), None khi còn hạn hay không ghi hạn."""
    for text in DUE_RE.findall(seg):
        due = real_date(text)
        if due is None:
            return f": `Hạn: {text}` không phải ngày có thật (YYYY-MM-DD)"
        if due < today:
            return f": miễn trừ quá hạn từ {text} — làm mục này, hoặc xin chủ dự án duyệt hạn mới"
    return None


def warnings(level: str, seg: str) -> list[str]:
    """Điều bản này chỉ cảnh báo ở miễn trừ `Miễn` của mục MUST."""
    if level != "MUST":
        return []
    found = [] if DUE_RE.search(seg) else ["thiếu `Hạn: YYYY-MM-DD`"]
    approved = APPROVED_ON_RE.search(seg)
    if approved and real_date(approved[1]) is None:
        found.append(f"ngày `Duyệt:` {approved[1]} không có thật")
    return found


def _whole(part: str) -> bool:
    """Phần cắt ra là lệnh trọn vẹn: dấu nháy đủ cặp, nên chỗ cắt không nằm trong chuỗi."""
    try:
        return bool(shlex.split(part))
    except ValueError:
        return False


def is_empty_check(cmd: str) -> bool:
    """Lệnh chắc chắn exit 0 dù mã đúng hay sai: chỉ gồm `true`/`:`/`echo`…, hoặc kết thúc bằng `|| true`, `; echo …` mà không
    phần nào trước đó dừng được shell. Không chắc → False. Lệnh rỗng hẳn không thuộc đây (`--run` đã đỏ exit 2)."""
    pieces = [p.strip() for p in SPLIT_RE.split(cmd.strip().rstrip(";").strip())]
    parts, separators = pieces[::2], pieces[1::2]
    if not all(map(_whole, parts)):
        return False
    noop = [bool(NOOP_RE.fullmatch(p)) for p in parts]
    if all(noop):
        return True
    return separators[-1:] not in ([], ["&&"]) and noop[-1] and not any(map(SHELL_RE.search, parts[:-1]))
