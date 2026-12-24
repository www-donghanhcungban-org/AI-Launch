"""Loại `subprocess-timeout` (BASE-ERR-004): lời gọi tiến trình con phải có `timeout` hữu hạn. Báo: `TMO000` không đọc hay
không phân tích được tệp Python; `TMO001` `subprocess.run`/`check_output`/`check_call`/`call` (kể cả gọi qua bí danh, `from …
import`, hay tham số mặc định là các hàm đó) không có `timeout=` hoặc đặt `timeout=None`. `**kwargs` được coi là đã truyền.
`Popen` không nhận `timeout` lúc tạo nên nằm ngoài kiểm này."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

from . import Finding, read_text

HELP = "lời gọi subprocess thiếu timeout hữu hạn"
SUFFIXES = (".py",)
OPTS = ("ignore",)
CALLS = frozenset({"run", "check_output", "check_call", "call"})


def _names(tree: ast.Module) -> set[str]:
    """Mọi cách viết trong tệp trỏ tới hàm chạy-rồi-chờ của `subprocess`: `subprocess.run`, `sp.run`, `run`."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {f"{a.asname or a.name}.{c}" for a in node.names if a.name == "subprocess" for c in CALLS}
        elif isinstance(node, ast.ImportFrom) and node.module == "subprocess":
            found |= {a.asname or a.name for a in node.names if a.name in CALLS}
    return found


def _inside(node: ast.FunctionDef | ast.AsyncFunctionDef, names: set[str]) -> set[str]:
    """Tên trỏ tới `subprocess` bên trong hàm: tham số che tên bên ngoài, trừ tham số mặc định là chính các hàm đó
    (`run: Runner = subprocess.run`)."""
    args = node.args
    positional = [*args.posonlyargs, *args.args]
    pairs = list(zip(positional[len(positional) - len(args.defaults) :], args.defaults, strict=True))
    pairs += [(a, d) for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True) if d is not None]
    injected = {a.arg for a, default in pairs if ast.unparse(default) in names}
    return (names - {a.arg for a in [*positional, *args.kwonlyargs]}) | injected


def _unbounded(call: ast.Call) -> bool:
    for keyword in call.keywords:
        if keyword.arg is None:
            return False
        if keyword.arg == "timeout":
            return isinstance(keyword.value, ast.Constant) and keyword.value.value is None
    return True


def _scan(node: ast.AST, names: set[str]) -> Iterator[int]:
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        names = _inside(node, names)
    if isinstance(node, ast.Call) and ast.unparse(node.func) in names and _unbounded(node):
        yield node.lineno
    for child in ast.iter_child_nodes(node):
        yield from _scan(child, names)


def _lines(path: Path) -> list[int] | None:
    text = read_text(path)
    if text is None:
        return None
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    return list(_scan(tree, _names(tree)))


def check(files: list[Path], opts: dict[str, str]) -> list[Finding]:
    ignore = {code for code in opts.get("ignore", "").split(",") if code}
    found: list[Finding] = []
    for path in files:
        lines = _lines(path)
        if lines is None:
            found.append(Finding(str(path), 0, "TMO000", "không đọc hoặc không phân tích được tệp Python"))
            continue
        found.extend(Finding(str(path), n, "TMO001", "lời gọi subprocess không có timeout hữu hạn") for n in lines)
    return [f for f in found if f.code not in ignore]
