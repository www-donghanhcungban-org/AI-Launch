"""Hai bước quét văn bản thuần của `xt.py`, tách ra để giữ trần dòng (ADR-0090); chỉ stdlib.

- `shown_inline`: xoá trắng dòng bị HTML giữa dòng vắt nhiều dòng chạm tới, để dòng ký ẩn không được đếm (AUD-HAR-324).
- `add_wrapped`: phần thêm của `prompt-assets-scan` — câu injection/bypass bị ngắt dòng cứng (AUD-SEC-269).
"""

from __future__ import annotations

import re
from typing import Callable

Finding = dict[str, object]
Match = Callable[[list[str]], list[tuple[str, str]]]

# Vắt qua nhiều dòng của một đoạn thì trình xem giấu chữ bên trong: `<?…?>`, CDATA, khai báo `<!X…>`, thẻ có khoảng
# xuống dòng (thuộc tính trong nháy chứa cả dòng ký). `\<` là chữ; chuỗi backtick mở code span: chữ, giữ nguyên.
INLINE_OPEN_RE = re.compile(r"(?<!`)`++|(?<!\\)<(?:\?|!\[CDATA\[|!(?=[A-Za-z])|(?=[A-Za-z]))")
INLINE_CLOSE = {"<?": "?>", "<![CDATA[": "]]>", "<!": ">"}
INLINE_TAG_RE = re.compile(
    r"""<[A-Za-z][\w-]*+(?:\s++[\w.:-]++(?:\s*+=\s*+(?:"[^"]*+"|'[^']*+'|[^\s"'=<>`]++))?+)*+\s*+/?+>"""
)
PARAGRAPH_BREAK_RE = re.compile(r"(\n[ \t\r]*\n)")
WRAPPED_RULES = ("injection", "bypass")


def _span_end(part: str, token: str, pos: int, dead: set[str]) -> int:
    """Vị trí sau đuôi đóng của `token` (mở ở ngay trước `pos`); 0 = không đóng. Đã không thấy đuôi một lần thì các lần
    mở sau cùng loại cũng không thấy — nhớ trong `dead` để cả đoạn vẫn tuyến tính."""
    if token == "<":
        tag = INLINE_TAG_RE.match(part, pos - 1)
        return tag.end() if tag else 0
    if token in dead:
        return 0
    if token[0] == "`":
        close = re.compile(f"(?<!`){token}(?!`)").search(part, pos)
        end = close.end() if close else 0
    else:
        at = part.find(INLINE_CLOSE[token], pos)
        end = at + len(INLINE_CLOSE[token]) if at >= 0 else 0
    if not end:
        dead.add(token)
    return end


def _hidden_spans(part: str) -> list[tuple[int, int]]:
    """Khoảng (đầu, cuối) của HTML vắt nhiều dòng trong một đoạn; code span và HTML một dòng không tính."""
    spans: list[tuple[int, int]] = []
    pos = 0
    dead: set[str] = set()
    while opened := INLINE_OPEN_RE.search(part, pos):
        start, pos = opened.span()
        if not (end := _span_end(part, opened[0], pos, dead)):
            continue
        if opened[0][0] == "<" and "\n" in part[start:end]:
            spans.append((start, end))
        pos = end
    return spans


def _shown_paragraph(part: str) -> str:
    spans, out, start, at = _hidden_spans(part), [], 0, 0
    for line in part.split("\n"):
        end = start + len(line)
        while at < len(spans) and spans[at][1] <= start:
            at += 1
        touched = at < len(spans) and spans[at][0] < end
        out.append("" if touched and not line.startswith("#") else line)
        start = end + 1
    return "\n".join(out)


def shown_inline(text: str) -> str:
    """`text` với mọi dòng bị HTML vắt nhiều dòng chạm tới thành dòng trống, xét từng đoạn (dòng trống ngắt). Mỗi dòng ra
    là NGUYÊN dòng vào hoặc rỗng, không bao giờ ghép hai dòng: ghép tạo ra dòng ký mà guard không thấy lúc ghi. Dòng tiêu
    đề giữ nguyên để ranh giới §5 không đổi. Nhờ vậy tập dòng ký chỉ có thể nhỏ đi."""
    return "".join(_shown_paragraph(part) for part in PARAGRAPH_BREAK_RE.split(text))


def add_wrapped(rel: str, out: list[Finding], text: str, match: Match) -> list[Finding]:
    """Thêm vi phạm chỉ lộ khi ghép đuôi dòng trước với đầu dòng này (200 ký tự mỗi bên, bỏ `>` và khoảng trắng đầu),
    báo ở dòng trước; dòng trống ngắt ghép, luật đã trúng ở một trong hai dòng (`out`) thì không báo thêm. Chỉ `\n` tách
    dòng; trả danh sách xếp theo số dòng."""
    hit = {(f["line"], f["rule"]) for f in out}
    heads = [line.lstrip("> \t").rstrip() for line in text.split("\n")]
    for n, (tail, head) in enumerate(zip(heads, heads[1:]), 1):
        for rule, msg in match([f"{tail[-200:]} {head[:200]}"]) if tail and head else []:
            if rule in WRAPPED_RULES and not {(n, rule), (n + 1, rule)} & hit:
                out.append({"path": rel, "line": n, "rule": rule, "msg": msg})
    return sorted(out, key=lambda f: int(str(f["line"])))
