"""Rút gọn lệnh PowerShell trước khi guard đọc: bỏ biểu thức chỉ đọc và phép gán đơn giản (ADR-0184).

Guard coi câu mở đầu bằng `$` là lệnh chỉ biết lúc chạy nên chặn cả `$env:PATH` hay `Where-Object { $_.Length -gt 100 }`.
`plain` thay các phần đó bằng chữ vô hại và giữ nguyên phần còn lại cho guard xét. Không có luật cho qua nào ở đây:

- Biểu thức chỉ đọc: biến, thuộc tính, hằng nối bằng toán tử; không gọi phương thức, không chỉ mục.
- `$x = <lệnh>` thành `<lệnh>` và `$x = <hằng>` bị bỏ chỉ khi MỌI chỗ dùng `$x` là in ra hoặc so sánh. Dùng `$x` làm lệnh,
  đường dẫn hay đưa qua ống tới lệnh khác thì phép gán ở nguyên và guard chặn như cũ (`$c='rm'; & $c`).
- Câu có biến môi trường ở bất kỳ độ sâu nào thì chỉ hai dạng được viết lại, phải khớp cả câu và tên biến phải
  nằm trong danh sách khai sẵn: `$env:X = <hằng>` thành `export X=<hằng>`, `$env:X` (có thể kèm `-split <hằng>`) thành
  `echo $env:X`. Dạng khác, tên khác để nguyên văn cho guard đọc.

Cú pháp ngoài tập con này (backtick, chú thích, `$(…)`, `@(…)`, here-string…) thì trả nguyên văn. Chỉ stdlib; `guard.py` biên
dịch tệp này từ nguồn mỗi lần dùng, thiếu hoặc lỗi thì đọc nguyên văn (chặt hơn).
"""

from __future__ import annotations

import re
from collections import Counter

MAX_CHARS = 8000
MAX_ROUNDS = 8  # số vòng loại biến; chuỗi gán dài hơn thì đọc nguyên văn
# Chữ làm bộ đọc này không chắc: thoát, chú thích, biểu thức con, mảng/bảng băm/here-string, `--%`, nháy cong, ống đầu dòng.
BAIL_RE = re.compile(r"""[`#\x00-\x08‘’‚‛“”„–—―]|\$\(|@[({'"]|--%|\n\s*\|""")
# Truy cập biến theo tên hay chạy chữ: không đếm được mọi chỗ dùng biến.
BY_NAME_RE = re.compile(
    r"(?<![\w-])(?:[gsncr]v|clv|(?:get|set|new|clear|remove)-variable|iex|invoke-expression)(?![\w-])"
    r"|(?<!\S)-(?:[opewi]v|outv\w*|pip\w*|(?:error|warning|information)v\w*)(?!\w)"  # `-OutVariable q`: gán không có `$`
    r"|variable:|(?<!\$)(?<!\$\{)env:|environment|executioncontext|scriptblock|psvariable",
    re.I,
)
ENV_READ_RE = re.compile(r"\$env:(\w+)(?:\s+-split\s+(?:'[^']*'|\"[^\"$]*\"))?", re.I)
TOKEN_RE = re.compile(
    r"(?P<space>[^\S\n]+)|(?P<sep>;|\n|&&|\|\|)|(?P<pipe>\|)|(?P<open>[({])|(?P<close>[)}])|(?P<str>'[^']*')"
    r"|(?P<dstr>\"[^\"]*\")|(?P<var>\$(?:\?|(?:env:)?\w+(?:\.\w+)*))|(?P<set>=(?!=))"
    r"|(?P<word>[^\s;|&(){}'\"=$<>]+)|(?P<odd>.)",
    re.S | re.I,
)
NAME_RE = re.compile(r"[$@]\{?(env:|\w+:)?(\w+)", re.I)
NUMBER_RE = re.compile(r"\d+(?:\.\d+)?(?:[kmgt]b)?", re.I)
COMMAND_RE = re.compile(r"(?:\.{1,2}[\\/])?[a-z][\w.\\/-]*", re.I)
COMPARE = "eq ne gt lt ge le like notlike match notmatch contains notcontains in notin replace split".split()
BINARY = frozenset({f"-{p}{op}" for op in COMPARE for p in ("", "c", "i")} | {"-and", "-or", "-xor", "-join", "-f"})
BINARY |= frozenset("+-*/%,")
UNARY = frozenset({"-not", "!"})
WHERE = frozenset({"where-object", "where", "?"})
EACH = frozenset({"foreach-object", "foreach", "%"})
SAY = frozenset({"write-host", "write-output", "echo"})
SINKS = SAY | frozenset(  # nhận giá trị qua ống mà không coi nó là đường dẫn hay lệnh
    """select-object select sort-object sort measure-object measure group-object format-table ft format-list fl
    format-wide out-string out-null out-host convertto-json convertto-csv get-unique""".split()
)
TESTS = frozenset({"if", "elseif", "while", "until"})
CONTROL = TESTS | frozenset({"foreach", "else", "do", "try", "catch", "finally"})
FREE = frozenset({"null", "true", "false"})  # hằng: gán vào `$null` là bỏ kết quả
KEEP = frozenset(
    {"_", "args", "input", "home", "pwd", "ofs", "profile", "confirmpreference", "whatifpreference"}
)  # biến có nghĩa riêng: không đụng phép gán
# Biến môi trường đặt được: chỉ đổi cách in, ngôn ngữ hay môi trường chạy; không nạp mã, không đổi git, gh, hook hay agent.
SET_ENV_RE = re.compile(
    r"env:(?:(?:node|app|rails|rack|flask|django|go|dotnet|aspnetcore)_env(?:ironment)?|ci|debug|port|host|tz|lang|lc_\w+|term"
    r"|log_level|rust_log|rust_backtrace|python(?:ioencoding|utf8|unbuffered|dontwritebytecode|warnings|hashseed)"
    r"|(?:force|no)_color|goos|goarch|cgo_enabled|dotnet_cli_telemetry_optout|(?:vite|next_public|react_app)_\w+)"
)
# Biến in ra được: không chứa bí mật.
SHOW_ENV_RE = re.compile(
    SET_ENV_RE.pattern
    + r"|env:(?:path|pathext|temp|tmp|home|homepath|homedrive|username|userprofile|computername|os|shell"
    r"|appdata|localappdata|programfiles|programdata|systemroot|windir|comspec|processor_architecture|number_of_processors"
    r"|virtual_env|conda_prefix|java_home|node_path|pythonpath|psmodulepath|goroot|gopath)"
)
# Giá trị gán được: tiến trình con đọc biến theo tên, nên không nhận thứ giống tệp ẩn, đường dẫn tuyệt đối hay cờ lệnh.
SAFE_VALUE_RE = re.compile(r"(?![-/])(?!.*(?<!\w)\.)(?!.*\s-)[\w.:/,=+ -]*")


class Node:
    def __init__(self, kind: str, start: int, end: int, text: str) -> None:
        self.kind, self.start, self.end, self.text = kind, start, end, text
        self.kids: list[Node] = []

    @property
    def low(self) -> str:
        return self.text.lower() if self.kind == "word" else ""


def names(text: str) -> list[str]:
    """Tên biến (chữ thường) trong một đoạn; biến môi trường mang tiền tố `env:`, phạm vi khác (`global:`) bị bỏ."""
    return [("env:" if m[1] and m[1].lower() == "env:" else "") + m[2].lower() for m in NAME_RE.finditer(text)]


def parse(text: str) -> list[Node] | None:
    """Cây token: nhóm `(…)` và `{…}` có con; ngoặc lệch → None."""
    stack = [Node("root", 0, len(text), "")]
    for m in TOKEN_RE.finditer(text):
        kind = str(m.lastgroup)
        node = Node(kind, m.start(), m.end(), m[0])
        if kind == "close":
            top = stack.pop()
            if top.text + m[0] not in ("()", "{}"):
                return None
            top.end = m.end()
        elif kind != "space":
            stack[-1].kids.append(node)
            stack += [node] if kind == "open" else []
    return stack[0].kids if len(stack) == 1 else None


def split(nodes: list[Node], kind: str) -> list[list[Node]]:
    out: list[list[Node]] = [[]]
    for node in nodes:
        if node.kind == kind:
            out.append([])
        else:
            out[-1].append(node)
    return out


def _operand(node: Node) -> bool:
    if node.kind == "open":
        return node.text == "(" and pure(node.kids)
    return node.kind in ("var", "dstr", "str") or node.kind == "word" and NUMBER_RE.fullmatch(node.text) is not None


def pure(nodes: list[Node]) -> bool:
    """Biểu thức chỉ đọc: toán hạng xen kẽ toán tử. Câu có biến môi trường không tới đây (`Reader.top`)."""
    want = True
    for node in nodes:
        if want and node.low in UNARY:
            continue
        if not (_operand(node) if want else node.low in BINARY):
            return False
        want = not want
    return bool(nodes) and not want


def literal(nodes: list[Node]) -> str | None:
    """Giá trị của một hằng đứng một mình; không phải hằng → None."""
    if len(nodes) != 1 or nodes[0].kind == "dstr" and "$" in nodes[0].text:
        return None
    text = nodes[0].text
    if nodes[0].kind in ("str", "dstr"):
        return text[1:-1]
    return text if NUMBER_RE.fullmatch(text) else None


def _pure_block(node: Node) -> bool:
    return all(not s or pure(s) for s in split(node.kids, "sep"))


def sink(stage: list[Node]) -> bool:
    """Khâu ống nhận giá trị mà không dùng nó làm đường dẫn hay lệnh; khối của nó chỉ được là biểu thức chỉ đọc."""
    if not stage or stage[0].low not in SINKS | WHERE | EACH:
        return False
    blocks = [n for n in stage[1:] if n.kind == "open"]
    plain_args = all(n.kind in ("word", "str", "var") for n in stage[1:] if n.kind != "open")
    allowed = stage[0].low in WHERE | EACH
    return plain_args and all(allowed and n.text == "{" and _pure_block(n) for n in blocks)


class Reader:
    """Một lượt đọc với tập biến `banned` không được rút gọn; ghi các chỗ thay và số lần dùng vô hại của từng biến."""

    def __init__(self, banned: frozenset[str]) -> None:
        self.banned = banned
        self.edits: list[tuple[int, int, str]] = []
        self.used: Counter[str] = Counter()
        self.assigned: set[str] = set()

    def _use(self, nodes: list[Node]) -> None:
        for node in nodes:
            self.used.update(names(node.text) if node.kind in ("var", "dstr") else [])
            self._use(node.kids)

    def _swap(self, nodes: list[Node], text: str) -> None:
        self.edits.append((nodes[0].start, nodes[-1].end, text))

    def top(self, cmd: str, nodes: list[Node]) -> None:
        """Câu ngoài cùng. Có `env:` ở bất kỳ độ sâu nào: phải khớp nguyên vẹn một dạng đã khai, không thì giữ nguyên."""
        for statement in filter(None, split(nodes, "sep")):
            text = cmd[statement[0].start : statement[-1].end]
            read = ENV_READ_RE.fullmatch(text)
            if read and SHOW_ENV_RE.fullmatch(f"env:{read[1].lower()}"):
                self._use(statement)
                self._swap(statement, f"echo $env:{read[1].upper()}")
            elif "env:" not in text.lower():
                self.statement(statement, True)
            elif len(statement) == 3 and statement[1].kind == "set" and literal(statement[2:]) is not None:
                self.assign(statement)

    def block(self, nodes: list[Node], safe: bool) -> None:
        for statement in split(nodes, "sep"):
            if statement:
                self.statement(statement, safe)

    def statement(self, nodes: list[Node], safe: bool) -> None:
        """`safe`: giá trị câu in ra không đi tới lệnh nào dùng nó làm đường dẫn hay lệnh."""
        if nodes[0].kind == "var" and len(nodes) > 1 and nodes[1].kind == "set":
            self.assign(nodes)
            return
        stages = split(nodes, "pipe")
        if nodes[0].low in CONTROL:
            if len(stages) == 1:
                self.control(nodes, safe)
            return
        flows = safe
        for stage in reversed(stages[1:]):
            head = stage[0].low if stage else ""
            bodies = [n for n in stage if n.text == "{"] if head in WHERE | EACH else []
            for body in bodies if flows else []:  # `? {…} | gc`: khâu sau dùng giá trị nên để nguyên khối
                self.block(body.kids, True)
            flows = flows and sink(stage)
        if flows:
            self.value(stages[0])

    def value(self, stage: list[Node]) -> None:
        """Khâu đầu là biểu thức chỉ đọc → `echo`; là lệnh in → các biến trong nó chỉ được in ra."""
        if not stage:
            return
        if pure(stage) and any(n.kind != "str" for n in stage):
            self._use(stage)
            self._swap(stage, "echo 1")
        elif stage[0].low in SAY and all(n.kind in ("word", "str", "dstr", "var") for n in stage):
            self._use(stage)

    def _claim(self, name: str) -> bool:
        """Ghi nhận phép gán vào `name`; biến có nghĩa riêng hay đã biết là dùng chỗ khác → False."""
        if name in KEEP | self.banned or name.startswith("ps"):
            return False
        self.used[name] += 1
        self.assigned |= {name} - FREE
        return True

    def assign(self, nodes: list[Node]) -> None:
        name, rhs = nodes[0].text[1:].lower(), nodes[2:]
        value = literal(rhs)
        if "." in name or not rhs or not self._claim(name):
            return
        if name.startswith("env:"):
            if value is None or not (SET_ENV_RE.fullmatch(name) and SAFE_VALUE_RE.fullmatch(value)):
                self.assigned.add(name)
                self.used[name] -= 1  # không dịch được: giữ phép gán
            else:
                self._swap(nodes, f"export {name[4:].upper()}='{value}'")
        elif pure(rhs):
            self._use(rhs)
            self._swap(nodes, "echo 1")
        elif COMMAND_RE.fullmatch(rhs[0].low):
            self.edits.append((nodes[0].start, rhs[0].start, ""))
            self.statement(rhs, True)
        else:
            self.used[name] -= 1

    def control(self, nodes: list[Node], safe: bool) -> None:
        if any(n.kind != "open" and n.low not in CONTROL for n in nodes):  # câu khác đi liền sau `}` hay `)`
            return
        for prev, node in zip(nodes, nodes[1:]):
            if node.text == "{":
                self.block(node.kids, safe)
            elif node.text == "(" and prev.low in TESTS and pure(node.kids):
                self._use(node.kids)
                self._swap(node.kids, "1")
            elif node.text == "(" and prev.low == "foreach":
                self.each(prev, node.kids)

    def each(self, word: Node, kids: list[Node]) -> None:
        """`foreach ($f in <nguồn>)` → `if (<nguồn>)`: nguồn và thân đều vẫn được guard đọc."""
        if len(kids) < 3 or kids[0].kind != "var" or kids[1].low != "in":
            return
        if not self._claim(kids[0].text[1:].lower()):
            return
        self._swap([word], "if")
        if pure(kids[2:]):
            self._use(kids[2:])
            self._swap(kids, "1")
        else:
            self.edits.append((kids[0].start, kids[2].start, ""))


def plain(cmd: str) -> str:
    """Lệnh đã rút gọn, hoặc nguyên văn khi có chỗ đọc không chắc."""
    if "$" not in cmd or len(cmd) > MAX_CHARS or BAIL_RE.search(cmd) or BY_NAME_RE.search(cmd):
        return cmd
    if not all(map(str.isascii, names(cmd))):  # PowerShell có thể coi hai chữ khác nhau là một tên (`σ`, `ς`)
        return cmd
    tree = parse(cmd)
    if tree is None:
        return cmd
    total = Counter(names(cmd))
    banned: frozenset[str] = frozenset()
    for _ in range(MAX_ROUNDS):
        reader = Reader(banned)
        try:
            reader.top(cmd, tree)
        except RecursionError:  # ngoặc lồng quá sâu; ném ra ngoài thì guard báo nhầm là tệp này hỏng
            return cmd
        leaked = {n for n in reader.assigned if reader.used[n] < total[n]}
        if not leaked:
            for start, end, text in sorted(reader.edits, reverse=True):
                cmd = cmd[:start] + text + cmd[end:]
            break
        banned |= leaked
    return cmd
