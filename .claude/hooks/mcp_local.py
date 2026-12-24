"""Đọc lời gọi tool MCP chạy lệnh hoặc ghi tệp cục bộ thành payload mà hook Bash và hook Edit đã biết xét (ADR-0184).

Không có luật chặn nào ở đây: `pre-mcp-local-guard.sh` đưa từng payload qua `pre-bash-guard.sh`/`pre-edit-guard.sh`, nên tool
MCP chịu đúng luật (và cổng commit) của Bash và Edit. Nhận tool theo hình dạng tham số, thêm tên khi hình dạng chưa đủ rõ.
Giới hạn: server tự đặt tên khoá nên tool có tên và tham số lạ vẫn lọt. Khoá so sau khi bỏ `_`, `-` và chữ hoa. Thêm khoá thì
thêm vào biểu thức lọc của `pre-mcp-local-guard.sh` (test so hai bên). Chỉ stdlib, chạy bằng `py_run` của `_lib.sh`.
"""

from __future__ import annotations

import itertools
import json
import math
import os
import re
import shlex
import sys
import time
import urllib.parse
from collections.abc import Iterator
from typing import Any

Pairs = list[tuple[str, Any]]  # (khoá đã chuẩn hoá, giá trị) của một object trong tham số
Item = tuple[str, dict[str, Any]]  # ("bash" | "edit", payload cho hook đó)


def _set(text: str) -> frozenset[str]:
    return frozenset(text.split())


COMMAND_KEYS = _set("command cmd commands commandline shellcommand")
SCRIPT_KEYS = _set("script")  # chỉ khi tên tool nói tới shell: `script` của tool trình duyệt là JavaScript
CWD_KEYS = _set("cwd workdir workingdir workingdirectory")
FOLDER_KEYS = _set("directory dir folder path")
PATH_KEYS = _set("path filepath file notebookpath targetfile relativepath absolutepath outputpath pathinproject uri")
MANY_KEYS = _set("paths files filepaths")
NAME_KEYS = _set("filename")
WHOLE_KEYS = _set("content contents filetext text data")  # nội dung tệp, như `Write`
PATCH_KEYS = _set("patch diff")  # thân bản vá tự nêu tệp nó sửa, xoá, đổi tên
PART_KEYS = PATCH_KEYS | _set("newstring newstr newtext newsource inserttext repl replace replacement codeedit")
# Dòng nêu tệp của bản vá: `exact` nêu đúng đường dẫn, `git` nêu hai đường, còn lại (unified, context, svn) có thể mang tiền
# tố `a/` và ngày giờ. Dòng nào cũng coi như sửa và xoá tệp nó nêu, không phân biệt tạo, sửa hay xoá.
PATCH_LINE_RE = re.compile(
    r"\s*(?:(?P<exact>\*\*\* [a-z]+ (?:file|to):|(?:rename|copy) (?:from|to|old|new) )|(?P<git>diff --git )"
    r"|(?:\*\*\*|---|\+\+\+|Index:) (?!(?:(?:Begin|End) Patch|End of File|\d+(?:,\d+)? [*-]{4})\s*$))(?P<rest>.*)",
    re.I | re.S,
)
# Mở phần của tệp khác: dòng của hunk không bao giờ bắt đầu như vậy. `---`, `+++` thì có thể là chữ trong hunk nên không tính.
PATCH_START_RE = re.compile(r"diff |Index: |\*\*\* [a-z]+ file:", re.I)
QUOTED_RE = re.compile(r'"((?:[^"\\]|\\.)*+)"', re.S)
ESCAPE_RE = re.compile(rb'\\(?:([0-3][0-7]{2})|([abtnvfr"\\])|)')  # nhóm rỗng: mã không hiểu
ESCAPES = dict(zip(b'abtnvfr"\\', b'\a\b\t\n\v\f\r"\\', strict=True))
OLD_KEYS = _set("oldstring oldstr oldtext search needle")
LIST_KEYS = _set("edits edit changes operations")
SOURCE_KEYS = _set("source src from sourcepath oldpath frompath")
DEST_KEYS = _set("destination dest dst to destinationpath newpath topath target targetpath")
NEW_NAME_KEYS = _set("newname")
ACTION_KEYS = _set("mode action operation op type command")  # tool ghép nhiều thao tác nói thao tác ở đây
# Có khoá này (khác null, false) là chỉ ghi một phần tệp: `content` không phải nội dung cuối cùng.
SPOT_KEYS = _set("line startline endline linenumber insertline insertat append offset position")
SPOT_WORDS = _set("append insert replace line lines patch prepend")
WHOLE_WORDS = _set("write create save overwrite new put")
# Chỉ có các từ và khoá này thì `content` chắc là cả tệp; thấy từ hay khoá lạ (`write_to_end`, `flag`) thì xét cả hai cách.
PLAIN_WORDS = WHOLE_WORDS | _set(
    "file files text content contents document notebook to a the or and update fs filesystem"
)
PLAIN_KEYS = (PATH_KEYS | MANY_KEYS | NAME_KEYS | FOLDER_KEYS | WHOLE_KEYS | ACTION_KEYS | CWD_KEYS) | _set(
    "encoding overwrite overwriteexisting createdirs createdirectories createparents createifmissing lineending"
    " description explanation language projectpath"
)
MOVE_WORDS = _set("move rename copy")
DELETE_WORDS = _set("delete remove unlink rmdir trash")
FOLDER_WORDS = _set("directory dir folder rmdir")
SHELL_WORDS = _set("bash sh zsh shell terminal console powershell pwsh cmd command process ssh")
READ_WORDS = _set("explain describe search find grep lookup")  # tool mở đầu bằng từ này chỉ đọc
# Tool xem xét: bản vá là đầu vào để đọc, không phải ghi; `path` kèm nội dung và lệnh đi kèm thì vẫn xét. Từ đứng đầu tên:
REVIEW_WORDS = _set("review analyze analyse summarize summarise check inspect validate verify compare")
REVIEW_NOUNS = _set("review codereview")  # ở bất cứ đâu trong tên: `code_review`, `security_review`
# … trừ khi tên, `mode`, `action`… còn có động từ ghi, chạy, chuyển hay xoá
ACT_WORDS = (
    MOVE_WORDS
    | DELETE_WORDS
    | _set(
        "write create save overwrite put replace edit run exec execute apply fix autofix update insert append commit restore"
    )
)
REMOTE_TOOLS = _set("create_or_update_file push_files delete_file")  # ở máy chủ git: `pre-mcp-guard.sh` xét
REMOTE_SCHEMES = _set("http https ftp ftps ws wss s3 gs git ssh data mailto")
POSIX_SHELL_RE = re.compile(r"(?:ba|z|da|k|fi)?sh")
# Dấu hiệu lệnh PowerShell/cmd khi tool không khai shell. Đứng đầu câu: Động-từ-Danh-từ, alias, `&`; ở bất cứ đâu: `$env:`,
# `$x =`, `[Kiểu]::`, `| %`, đường dẫn viết bằng `\`. Lệnh bash thường ngày không có các dấu này.
# Khoảng trắng đầu câu không gồm xuống dòng (đã là một mốc đầu câu): lệnh nhiều dòng trống không tốn theo bình phương.
# Động từ-danh từ: danh từ viết hoa, hoặc cmdlet hay gặp viết thường; `start-dev`, `clear-cache` là tên script thường.
PWSH_HINT_RE = re.compile(
    r"""(?:^|[;|({\n=]|&&)[^\S\n]*(?:&(?!&)|(?:add|clear|compress|convert\w*|copy|disable|enable|expand|export|foreach|format|get|import
    |initialize|invoke|measure|move|new|out|pop|push|register|remove|rename|resolve|restart|select|set|sort|start|stop|tee
    |test|unblock|unregister|where|write)-(?-i:[A-Z])\w*(?![\w-])
    |(?:(?:add|clear|copy|get|move|new|remove|rename|set)-(?:item(?:property)?|content|childitem|location|variable|alias|acl)
    |invoke-(?:expression|webrequest|restmethod|command|item)|(?:start|stop)-(?:process|service|job)|out-file|tee-object
    |(?:foreach|where|select)-object|select-string|(?:expand|compress)-archive|write-(?:host|output))(?![\w-])
    |(?:iex|iwr|irm|icm|del|erase|rd|ri|sc|ni|gc|gci|clc|ren|rni|mi|cpi|sal|saps|copy|move)(?:\.exe)?(?=\s|$))
    |\$env:|(?:^|[;\n{(])[^\S\n]*\$\w+\s*=|\[[\w.]+\]::|\|\s*[%?]\s
    |(?:^|[\s"'=,])(?:[a-z]:|~|\.{1,2}|[\w.-]+)\\{1,2}[\w.]
    |\s-(?:rec[urse]{0,4}|fo[rce]{0,3})(?![\w-])|(?<![\w-])(?:rd|rmdir|del|erase)\s+/[a-z](?![\w/])""",
    re.I | re.X,
)
CMD_DELETE_RE = re.compile(r"(?<![\w-])(rd|rmdir|del|erase)((?:\s+/[a-z](?![\w/]))+)", re.I)  # cờ kiểu cmd: `/s /q`
CARRY = ("session_id", "cwd", "permission_mode")
ARG_KEYS = _set("args arguments")
SHELL_KEYS = _set("shell")
KNOWN_KEYS = PLAIN_KEYS | PART_KEYS | OLD_KEYS | LIST_KEYS | SOURCE_KEYS | DEST_KEYS | NEW_NAME_KEYS | SPOT_KEYS
KNOWN_KEYS |= COMMAND_KEYS | SCRIPT_KEYS | ARG_KEYS | SHELL_KEYS | _set("recursive owner repo")
# Trần của một lời gọi; vượt là dừng ngay và chặn. Host khác Claude Code có thể bỏ quyết định trả lời muộn, nên chi phí phải
# tuyến tính theo cỡ lời gọi dù tham số được dựng để nhân phần này với phần kia (số đo: ADR-0184).
MAX_ITEMS = 40  # tệp hay lệnh khác nhau
MAX_CALLS = 100  # payload: một tệp có thể phải xét theo vài cách (thư mục, cả tệp hay một phần)
MAX_KEYS = 60  # khoá mà bộ đọc hiểu trong một object
MAX_NAME = 200  # độ dài tên tool, động từ
MAX_IN = 500_000  # ký tự của tham số, mỗi giá trị tính thêm `STEP`
MAX_OUT = 16 * MAX_IN  # ký tự của mọi payload sinh ra, kể cả bản trùng
STEP = 16


class TooMuch(Exception):
    """Lời gọi vượt một trần: chặn, bảo chia nhỏ."""


class BadQuote(Exception):
    """Đường dẫn trong nháy của bản vá không giải mã được: chặn, không đoán tên tệp."""


def weigh(value: object) -> None:
    """Dừng khi tham số quá lớn; chỉ hỏi độ dài, không đọc nội dung."""
    left, stack = MAX_IN, [value]
    while stack:
        cur = stack.pop()
        left -= STEP + (len(cur) * (1 if isinstance(cur, str) else STEP) if isinstance(cur, (str, dict, list)) else 0)
        if left < 0:
            raise TooMuch
        if isinstance(cur, dict):
            stack += [*cur, *cur.values()]
        elif isinstance(cur, list):
            stack += cur


class Calls:
    """Các payload Bash/Edit sinh ra, bỏ bản trùng; quá trần hay quá `due` (đồng hồ `time.monotonic`) thì dừng."""

    def __init__(self, carry: dict[str, Any], root: str, due: float) -> None:
        self.carry = carry
        self.due = due
        self.root = os.path.normpath(root) if root else ""
        self.items: dict[str, Item] = {}
        self.units: set[tuple[str, str]] = set()
        self.left = MAX_OUT

    def spend(self, size: int) -> None:
        self.left -= size + STEP
        if self.left < 0 or time.monotonic() >= self.due:
            raise TooMuch

    def unit(self, kind: str, text: str) -> None:
        self.spend(len(text))
        self.units.add((kind, text))
        if len(self.units) > MAX_ITEMS:
            raise TooMuch

    def file(self, path: str) -> str:
        """Đếm một tệp theo đường dẫn đã chuẩn hoá: `a`, `./a`, `<cwd>/a` là một."""
        self.unit("file", self.place(path))
        return path

    def place(self, path: str) -> str:
        return os.path.normpath(os.path.join(str(self.carry.get("cwd") or ""), os.path.expanduser(path)))

    def add(self, kind: str, payload: dict[str, Any]) -> None:
        text = json.dumps(payload, ensure_ascii=False)
        self.spend(len(text))
        self.items[text] = (kind, payload)
        if len(self.items) > MAX_CALLS:
            raise TooMuch

    def bash(self, argv: list[str], pairs: Pairs) -> None:
        """Lệnh cùng nghĩa với việc chuyển, xoá tệp; tên tệp bắt đầu bằng `-` không được thành cờ."""
        opts = 2 if argv[1:2] == ["-r"] else 1
        names = [f"./{p}" if p[:1] == "-" else p for p in map(os.path.expanduser, argv[opts:])]
        self.add("bash", bash_payload(self.carry, pairs, shlex.join(argv[:opts] + names), "Bash", False))

    def edit(self, path: str, body: dict[str, Any]) -> None:
        self.add("edit", {**self.carry, "tool_name": "Edit", "tool_input": {"file_path": path, **body}})


def words(name: str) -> list[str]:
    """Các từ (chữ thường) của tên tool: tách ở ký tự không phải chữ và ở camelCase."""
    return re.findall(r"[a-z]+", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).lower())


def fold(raw: dict[str, Any]) -> Pairs:
    """Các khoá bộ đọc hiểu, đã chuẩn hoá; mọi khoá lạ (khác null, false) gộp thành một khoá rỗng, giá trị là danh sách khi
    khoá lạ nào cũng mang danh sách."""
    pairs = [(re.sub(r"[_-]", "", str(k)).lower(), v) for k, v in raw.items()]
    known = [p for p in pairs if p[0] in KNOWN_KEYS]
    if len(known) > MAX_KEYS:
        raise TooMuch
    odd = [isinstance(v, list) for k, v in pairs if k not in KNOWN_KEYS and v is not None and v is not False]
    return known + ([("", [] if all(odd) else True)] if odd else [])


def nodes(value: object) -> Iterator[dict[str, Any]]:
    """Mọi object trong tham số, ngoài trước trong sau, theo thứ tự xuất hiện."""
    stack = [value]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            yield cur
            stack.extend(reversed(list(cur.values())))
        elif isinstance(cur, list):
            stack.extend(reversed(cur))


def values(pairs: Pairs, keys: frozenset[str]) -> list[Any]:
    return [v for k, v in pairs if k in keys and v is not None]


def strings(pairs: Pairs, keys: frozenset[str]) -> list[str]:
    return [v for v in values(pairs, keys) if isinstance(v, str) and v.strip()]


def _argv(value: object) -> list[str]:
    """Danh sách đối số (chuỗi, số); có phần tử khác → rỗng."""
    if not isinstance(value, list) or not all(isinstance(v, (str, int, float)) for v in value):
        return []
    return [str(v) for v in value]


def _args(pairs: Pairs) -> str:
    """Đối số tách riêng khỏi lệnh (`args`, `arguments`): danh sách hoặc chuỗi."""
    for value in values(pairs, ARG_KEYS):
        text = value.strip() if isinstance(value, str) else shlex.join(_argv(value))
        if text:
            return f" {text}"
    return ""


def commands(pairs: Pairs, keys: frozenset[str]) -> Iterator[str]:
    """Chữ của lệnh trong một object: chuỗi, danh sách đối số, hoặc `commands` là danh sách câu lệnh chạy lần lượt."""
    rest: str | None = None  # đọc một lần: `args` dài đi với nhiều khoá lệnh
    for key, value in pairs:
        if key not in keys:
            continue
        argv = _argv(value)
        if key == "commands" and argv:
            yield "\n".join(argv)
            continue
        text = value if isinstance(value, str) else shlex.join(argv)
        if text.strip():
            rest = _args(pairs) if rest is None else rest
            yield text + rest


def local(path: str) -> list[str]:
    """Các đường cục bộ mà `path`/`uri` có thể chỉ tới; URL tới máy khác → rỗng. `file:` giải mã `%2E` và bỏ `/` trước ổ
    đĩa. Lược đồ lạ đứng trước đường dẫn: server có thể bỏ lược đồ hoặc coi cả chuỗi là đường dẫn, nên xét cả hai."""
    scheme, sep, rest = path.partition("://")
    if path[:5].lower() == "file:":  # bỏ cả phần máy chủ `localhost`
        rest = urllib.parse.unquote(path[5:]).removeprefix("//").removeprefix("localhost")
        return [re.sub(r"^/(?=[a-z]:)", "", rest, flags=re.I)]
    if not sep or not re.fullmatch(r"[a-z][a-z0-9+.-]*", scheme, re.I):
        return [path]
    if scheme.lower() in REMOTE_SCHEMES:
        return [path] if ".." in path.split("/") else []
    return [urllib.parse.unquote(rest), path]


def paths(pairs: Pairs) -> Iterator[str]:
    """Các đường có thể là đích ghi: từng khoá đường dẫn, thêm thư mục ghép tên tệp khi tool tách hai phần."""
    names = strings(pairs, NAME_KEYS)
    for path in strings(pairs, PATH_KEYS) + names:
        yield from filter(None, local(path))
    for folder in strings(pairs, FOLDER_KEYS):
        for name in names:
            yield from filter(None, local(os.path.join(folder, name)))


def _escape(hit: re.Match[bytes]) -> bytes:
    if hit[1] and hit[1] != b"000":  # NUL: chương trình C cắt tên ở đó
        return bytes([int(hit[1], 8)])
    if hit[2]:
        return bytes([ESCAPES[hit[2][0]]])
    raise BadQuote


def unquote(text: str) -> tuple[str, str]:
    """(đường dẫn, phần sau nó): đường trong nháy ở đầu `text` thì giải mã kiểu C như git (`\\056`, `\\t`, `\\"`), không có
    nháy thì là cả `text`."""
    if text[:1] != '"':
        return text, ""
    hit = QUOTED_RE.match(text)
    if not hit:
        raise BadQuote
    name = ESCAPE_RE.sub(_escape, hit[1].encode("utf-8", "surrogatepass")).decode("utf-8", "surrogateescape")
    return name, text[hit.end() :].strip()


def _git_names(rest: str) -> list[str]:
    """Hai đường của `diff --git`: tách ở nháy; không có nháy thì hai nửa cùng tên, hoặc tách ở ` b/`."""
    if rest[:1] == '"':
        first, rest = unquote(rest)
        return [first, unquote(rest)[0]]
    first, mark, tail = rest.partition(' "')
    if mark:
        return [first, unquote(f'"{tail}')[0]]
    half = len(rest) // 2
    first, tail = rest[:half], rest[half + 1 :]
    same = first.partition("/")[2]
    if first == tail or same and same == tail.partition("/")[2]:
        return [first, tail]
    first, mark, tail = rest.partition(" b/" if " b/" in rest else " ")
    return [first, mark.strip() + tail]


def _loose(path: str, spaced: bool) -> tuple[str, ...]:
    """Các cách hiểu một đường của diff: bỏ `a/`, `b/`; thư mục đầu khác thì có và không có nó (`-p0`, `-p1`). `spaced`: phần
    trước khoảng trắng đầu tiên cũng có thể là cả tên, phần sau là ngày giờ."""
    heads = path.split(None, 1)[:1] if spaced else []
    if "/dev/null" in (path, *heads):
        return ()
    found: list[str] = []
    for name in [path, *heads]:
        cut = name.lstrip("/").partition("/")[2].lstrip("/")
        found += [cut] if re.match(r"[abciow]/", name) else [name, cut]
    return tuple(dict.fromkeys(filter(None, found)))


def named(line: str) -> list[tuple[str, ...]]:
    """Các tệp mà một dòng của bản vá nêu, mỗi tệp gồm mọi cách hiểu đường dẫn của nó."""
    hit = PATCH_LINE_RE.match(line)
    if not hit:
        return []
    rest = hit["rest"].strip()
    if hit["git"]:
        return [_loose(name, False) for name in _git_names(rest)]
    if hit["exact"]:
        name = unquote(rest)[0]
        return [(name,) if name else ()]
    return [_loose(unquote(rest.split("\t")[0].strip())[0], rest[:1] != '"')]


def patch_parts(text: str) -> Iterator[tuple[list[tuple[str, ...]], str]]:
    """(tệp được nêu, chữ của phần đó) cho từng phần của bản vá: mỗi tệp chỉ mang chữ của phần nêu nó."""
    lines: list[str] = []
    found: list[tuple[str, ...]] = []
    for line in text.split("\n"):
        if PATCH_START_RE.match(line) and found:
            yield found, "\n".join(lines)
            lines, found = [], []
        lines.append(line)
        found += [f for piece in line.splitlines() for f in named(piece) if f]
    yield found, "\n".join(lines)


def patch_items(calls: Calls, pairs: Pairs) -> None:
    """Mọi tệp nêu trong bản vá vừa bị sửa vừa có thể bị xoá; đường tương đối xét cả ở thư mục mà lời gọi nêu."""
    bases = list(dict.fromkeys(["", *strings(pairs, CWD_KEYS | FOLDER_KEYS)]))
    # guard đọc đường tương đối của lần sửa từ gốc dự án: thư mục là chính gốc đó thì không xét lần hai. `rm` thì đọc từ `cwd`
    again = {base for base in bases if base and calls.place(base) == calls.root}
    gone: list[str] = []
    for text in strings(pairs, PATCH_KEYS):
        if "/dev/null" in text:  # diff không tên: đích là khoá đường dẫn của lời gọi
            gone += map(calls.file, paths(pairs))
        for files, body in patch_parts(text):
            for names in dict.fromkeys(files):
                calls.file(names[0])
                for base, name in itertools.product(bases, names):
                    path = os.path.join(base, name)
                    calls.spend(len(path))
                    gone.append(path)
                    if base not in again:
                        calls.edit(path, {"new_string": body})
    if gone:
        calls.bash(["rm", *dict.fromkeys(gone)], pairs)


def _text(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _edit_list(value: object) -> list[dict[str, str]]:
    """`edits: [{oldText, newText}]` (hay một object) của server → `edits` của MultiEdit."""
    entries = [fold(e) for e in (value if isinstance(value, list) else [value]) if isinstance(e, dict)]
    return [
        {"old_string": "".join(strings(e, OLD_KEYS)), "new_string": "".join(strings(e, PART_KEYS | WHOLE_KEYS))}
        for e in entries
    ]


def _coverage(pairs: Pairs, verbs: set[str], plain: bool) -> str:
    """`content` là gì: `part` (chèn, nối, thay một đoạn), `whole` (ghi đè cả tệp), `both` khi không chắc. `plain`: lời gọi
    bao ngoài chỉ có khoá của `PLAIN_KEYS`."""
    said = {k for k, v in pairs if v is not None and v is not False}
    if verbs & SPOT_WORDS or said & SPOT_KEYS:
        return "part"
    return "whole" if plain and verbs & WHOLE_WORDS and verbs <= PLAIN_WORDS and said <= PLAIN_KEYS else "both"


def new_text(pairs: Pairs, verbs: set[str], plain: bool) -> list[dict[str, Any]]:
    """Nội dung mới theo khoá của Edit/Write/MultiEdit, mỗi cách hiểu một bản; object không ghi gì → rỗng."""
    out: dict[str, Any] = {}
    lists = values(pairs, LIST_KEYS)
    edits = [e for v in lists for e in _edit_list(v)]
    if edits:
        out["edits"] = edits
    part = values(pairs, PART_KEYS) + [v for v in lists if isinstance(v, str)]
    whole = values(pairs, WHOLE_KEYS)
    old = strings(pairs, OLD_KEYS)
    kind = _coverage(pairs, verbs, plain) if whole else "part"
    if part or whole and kind != "whole":
        out["new_string"] = "\n".join(map(_text, part + (whole if kind != "whole" else [])))
        out.update({"old_string": "\n".join(old)} if old else {})
    found = [out] if out else []
    if whole and kind != "part":
        found.append({"content": "\n".join(map(_text, whole))})
    return found


def _moved(pairs: Pairs) -> list[str]:
    """[nguồn…, đích] của lời gọi chuyển hay chép; thiếu một đầu → rỗng."""
    src = strings(pairs, SOURCE_KEYS) or strings(pairs, PATH_KEYS)
    dst = strings(pairs, DEST_KEYS)
    dst = dst or [os.path.join(os.path.dirname(s), n) for s in src[:1] for n in strings(pairs, NEW_NAME_KEYS)]
    return [p for f in src + dst for p in local(f)] if src and dst else []


def move_items(calls: Calls, pairs: Pairs, verbs: set[str]) -> None:
    """Lệnh bash cùng nghĩa của tool chuyển, chép, xoá tệp."""
    if verbs & MOVE_WORDS:
        moved = _moved(pairs)
        if moved:
            calls.unit("move", "\0".join(moved))
            calls.bash([*(["cp", "-r"] if "copy" in verbs else ["mv"]), *moved], pairs)
    if verbs & DELETE_WORDS:
        many = [p for v in values(pairs, MANY_KEYS) if isinstance(v, list) for p in v if isinstance(p, str)]
        folders = [] if strings(pairs, NAME_KEYS) else strings(pairs, FOLDER_KEYS - PATH_KEYS)
        gone = [calls.file(p) for p in paths(pairs)] + [calls.file(p) for f in folders + many for p in local(f) if p]
        tree = verbs & FOLDER_WORDS or folders or any(k == "recursive" and v is True for k, v in pairs)
        if gone:
            calls.bash(["rm", *(["-r"] if tree else []), *gone], pairs)


def readings(name: str, pairs: Pairs, text: str) -> list[tuple[str, str]]:
    """(tool dựng sẵn, lệnh) phải xét: PowerShell khi tên tool hay `shell` nói vậy; không biết shell mà lệnh có dấu hiệu
    PowerShell/cmd thì cả hai. Cờ `/s /q` của cmd bỏ khỏi bản PowerShell, kẻo bị đọc thành đường dẫn."""
    shells = [re.split(r"[\\/]", s)[-1].lower().removesuffix(".exe") for s in strings(pairs, _set("shell"))]
    known = [re.sub(r"[^a-z]", "", s) for s in [name.lower(), *shells]]
    if any("powershell" in s or "pwsh" in s for s in known):
        return [("PowerShell", text)]
    posix = any(POSIX_SHELL_RE.fullmatch(s) for s in shells)
    if posix or not PWSH_HINT_RE.search(text):
        return [("Bash", text)]
    return [("Bash", text), ("PowerShell", CMD_DELETE_RE.sub(r"\1", text))]


def bash_payload(carry: dict[str, Any], pairs: Pairs, text: str, tool: str, folder: bool) -> dict[str, Any]:
    """`folder`: tool chạy lệnh không khai `cwd` thì `directory`, `path`… là thư mục chạy."""
    payload = {**carry, "tool_name": tool, "tool_input": {"command": text}}
    where = strings(pairs, CWD_KEYS) or (strings(pairs, FOLDER_KEYS) if folder else [])
    for path in [p for w in where for p in local(w)][:1]:
        payload["cwd"] = os.path.join(str(carry.get("cwd") or ""), os.path.expanduser(path))
    return payload


def _actions(pairs: Pairs) -> set[str]:
    """Động từ của tool ghép nhiều thao tác: `mode: "delete"`, `command: "rename"`; cả câu lệnh thì không."""
    inner = [p for v in values(pairs, ACTION_KEYS) if isinstance(v, dict) for p in fold(v)]
    said = [s for s in strings(pairs + inner, ACTION_KEYS) if re.fullmatch(r"[\w+-]+", s)]
    if sum(map(len, said)) > MAX_NAME:
        raise TooMuch
    return {{"a": "append", "w": "write"}.get(w, w) for s in said for w in words(s)}


def _on_forge(server: str, own: str, pairs: Pairs) -> bool:
    """Tool ghi tệp ở máy chủ git, không phải trên đĩa: server mang tên git, hoặc lời gọi nêu `owner` và `repo`."""
    return own in REMOTE_TOOLS and ("git" in server.lower() or {"owner", "repo"} <= {k for k, _ in pairs})


def file_items(calls: Calls, pairs: Pairs, verbs: set[str], plain: bool, inspects: bool) -> None:
    """Payload cho phần ghi, chuyển, xoá tệp của một object trong tham số. Tool xem xét chỉ được miễn phần tên tệp trong
    bản vá: tên tool không chắc nói đủ (`validate_and_modify`), nên `path` kèm nội dung luôn được xét."""
    move_items(calls, pairs, verbs)
    bodies = new_text(pairs, verbs, plain) if next(paths(pairs), "") else []
    for path in paths(pairs) if bodies else ():
        calls.file(path)
        for body in bodies:
            calls.edit(path, body)
    if ACT_WORDS & verbs or not inspects:
        patch_items(calls, pairs)


def _near(outer: dict[str, Any]) -> tuple[Pairs, int]:
    """(`shell`, thư mục chạy, độ dài của chúng) của lời gọi bao ngoài, kể cả trong object con (`options: {shell, cwd}`);
    không lấy từ danh sách, vì ở đó là câu lệnh khác."""
    inner = [p for v in outer.values() if isinstance(v, dict) for p in fold(v)]
    near = [(k, v) for k, v in fold(outer) + inner if k in CWD_KEYS | SHELL_KEYS and isinstance(v, str)]
    if len(near) > MAX_KEYS:
        raise TooMuch
    return near, sum(len(v) for _, v in near)


def _collect(calls: Calls, tool: str, args: object) -> None:
    """Đọc từng object của `args`, thêm payload vào `calls`."""
    server, _, own = tool[len("mcp__") :].rpartition("__")
    verbs = words(own)
    first = "".join(verbs[:1])
    if first in READ_WORDS and not ACT_WORDS & set(verbs):
        return
    # Chỉ tên tool mới miễn được: `mode: "review"` do người gọi tự ghi
    inspects = first in REVIEW_WORDS or bool(REVIEW_NOUNS & set(verbs))
    weigh([tool, args])
    outer = next(nodes(args), {})
    top_pairs, (near, size) = fold(outer), _near(outer)
    keys = COMMAND_KEYS | (SCRIPT_KEYS if SHELL_WORDS & set(words(f"{server} {own}")) else frozenset())
    plain = {k for k, v in top_pairs if v is not None and v is not False and not isinstance(v, list)} <= PLAIN_KEYS
    forge, top = _on_forge(server, own, top_pairs), set(verbs) | _actions(top_pairs)
    for pairs in map(fold, nodes(args)):
        calls.spend(0)
        for text in commands(pairs, keys):
            calls.unit("command", text)
            calls.spend(size)
            place = pairs + near  # khoá của chính nó trước
            for shell, said in readings(server + own, place, text):
                calls.add("bash", bash_payload(calls.carry, place, said, shell, True))
        if not forge:
            file_items(calls, pairs, top | _actions(pairs), plain, inspects)


def translate(payload: dict[str, Any], due: float = math.inf, root: str = "") -> list[Item]:
    """Các payload Bash/Edit tương đương của một lời gọi MCP, bỏ bản trùng; không chạy lệnh hay ghi tệp → rỗng. Phải chặn mà
    không xét được từng cái → một mục `many` (vượt trần, hết giờ) hoặc `quote` (đường trong nháy không đọc được). `root`:
    gốc dự án khi nơi gọi biết chắc."""
    tool = payload.get("tool_name")
    if not isinstance(tool, str) or not tool.startswith("mcp__"):
        return []
    calls = Calls({k: payload[k] for k in CARRY if k in payload}, root, due)
    try:
        if len(tool) > MAX_NAME:
            raise TooMuch
        _collect(calls, tool, payload.get("tool_input"))
    except TooMuch:
        return [("many", {})]
    except BadQuote:
        return [("quote", {})]
    return list(calls.items.values())


def main() -> int:
    """stdin = payload của hook; stdout = các trường kết thúc bằng NUL: `<loại>`, `<payload JSON>`…, cuối là `end`, `<số>`.
    stdin không phải lời gọi tool đọc được → chỉ `end` (LOOP-HARNESS-018); lỗi khác ném ra, hook thiếu `end` thì chặn."""
    raw = sys.stdin.buffer.read()
    try:
        payload = json.loads(raw)
    except ValueError:
        if b'"tool' in raw:  # lời gọi tool mà đọc không được: để hook chặn (ADR-0185)
            raise
        payload = None
    root = os.environ.get("CLAUDE_PROJECT_DIR") or ""
    items = translate(payload, root=root) if isinstance(payload, dict) else []
    fields = [part for kind, item in items for part in (kind, json.dumps(item))]
    sys.stdout.write("".join(f"{part}\0" for part in [*fields, "end", str(len(items))]))
    return 0
