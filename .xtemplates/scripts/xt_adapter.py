#!/usr/bin/env python3
"""Adapter hook cho công cụ agent khác Claude Code (ADR-0064 lát B): `xt_adapter.py codex|gemini|cursor|copilot|grok|
opencode|opencode2`. Đọc payload của host ở stdin, đổi sang schema trung lập của guard (`{tool, command|path|tool_name,
input, cwd, project_dir}`), chạy bộ luật của guard TRONG tiến trình (nạp `.claude/hooks/guard.py` của dự án từ nguồn,
như `py_run` — AUD-SEC-074), rồi trả quyết định theo giao thức của host. Payload và giao thức từng host: research 2026-11-02 §9.

Lời gọi sửa nhiều file (Codex `apply_patch`) xét từng file — một file bị chặn là chặn cả lời gọi. Không có guard (dự án
chưa cài harness) → cho qua; harness đã cài mà guard vắng → chặn. Guard ném lỗi giữa chừng → chặn, trừ lệnh chỉ đọc và lệnh
khôi phục hàng rào (`BLIND_OK`, ADR-0185). `XT_GUARD_POLICY` có giá trị lạ → như `strict`.
"""

from __future__ import annotations

import functools
import io
import json
import os
import re
import subprocess
import sys
import time
import types
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

Core = Dict[str, Any]
Entry = Tuple[types.ModuleType, Core, Dict[str, Any], str]  # guard, payload, quyết định, phiên

# Tên tool của host → chế độ của guard. Khoá chữ thường; không có ở đây và không phải MCP → không xét (cho qua).
SHELL_TOOLS = {"bash", "shell", "run_shell_command", "run_terminal_command", "exec_command", "powershell"}
EDIT_TOOLS = {
    *("edit", "write", "multiedit", "write_file", "replace", "create", "search_replace", "str_replace_editor"),
    *("delete", "notebookedit"),
}
PATCH_TOOLS = {"apply_patch"}  # Codex, OpenCode: đường file nằm trong thân patch
# Tool patch riêng của host: OpenCode 2.x tên `patch`, khoá `patchText` (mã nguồn tag v2.4.3, research 2026-12-02).
HOST_PATCH_TOOLS = {"opencode2": frozenset({"patch"})}
# Tiêu đề patch: OpenCode 2.x `trim()` của JS (packages/util/src/patch.ts, tag v2.4.3; đo bằng node 2026-12-02, có
# BOM U+FEFF), Codex `trim()` của Rust (White_Space, có NEL U+0085). Adapter đọc theo dòng, cắt bằng HỢP hai tập đó và
# tập `\s` của Python mà bản regex cũ cắt (thêm U+001C–U+001F) — không yếu hơn host nào, không yếu hơn bản cũ (review
# sau merge #1009, #1010); regex lười cũ còn chạy bậc hai với dòng dài.
PATCH_TRIM = "\t\n\v\f\r\x1c\x1d\x1e\x1f \x85\xa0\u1680" + "".join(map(chr, range(0x2000, 0x200B)))
PATCH_TRIM += "\u2028\u2029\u202f\u205f\u3000\ufeff"
PATCH_HEADERS = ("*** Add File:", "*** Update File:", "*** Delete File:", "*** Move to:")
# Khoá đối số: bản đầu theo research §9; khoá thay thế (`cmd`, `file`, `filename`, `paths`, `patch`) là dạng các host
# từng dùng mà khoá thật chưa xác minh — đọc được thì xét, không trích được lệnh/đường nào → deny UNPARSED, không cho
# qua im lặng (AUD-SEC-351).
SHELL_KEYS = ("command", "cmd")
# Thư mục chạy lệnh nêu trong đối số: Codex, OpenCode 2.x `workdir`; Gemini `dir_path` (bản cũ `directory`); Cursor
# `working_directory`; `cwd` có ở payload mẫu của Grok. Không tách theo host: thừa khoá chỉ thêm thư mục phải xét
# (AUD-HAR-1072).
SHELL_DIR_KEYS = ("workdir", "dir_path", "directory", "working_directory", "cwd")
PATH_KEYS = ("file_path", "filePath", "path", "target_file", "file", "filename", "notebook_path")
PATH_LIST_KEYS = ("paths", "files", "file_paths")
PATCH_KEYS = ("command", "patchText", "input", "patch")
UNPARSED = "UNPARSED"
# Mục duy nhất `mcp_local.py` trả về khi phải chặn mà không xét được từng tệp, từng lệnh → lời báo.
LOCAL_STOPS = {
    "many": "lời gọi MCP quá lớn hoặc đụng quá nhiều tệp hay lệnh để xét từng cái — chia nhỏ rồi gọi lại",
    "quote": "bản vá có đường dẫn trong nháy không giải mã được — dùng tool sửa tệp, hoặc viết lại tên tệp",
}
LATE_WHY = "adapter: hết hạn giờ của hook ở host này trước khi guard xét xong — chia lệnh nhỏ hơn rồi chạy lại"
HOME_REF = re.compile(r"\$(?:HOME|\{HOME\})(?=/|$)")  # như `HOME_REF_RE` của guard
# OpenCode 2.x (`environment/path.ts`, tag v2.4.3): `local:` chỉ là tiền tố môi trường khi phần sau có gốc (`/`, `~`).
LOCAL_REF = re.compile(r"local:(?=[/~])")
GIT_FILE = re.compile(r"gitdir: *(.+)")
GIT_HEAD = re.compile(r"ref:\s*refs/|[0-9a-f]{40}")
# Guard ném lỗi lúc xét: chỉ dạng này còn chạy, cùng ý với `FENCE_READ_RE`/`FENCE_REPAIR_RE` của `fence.sh`.
BLIND_OK = re.compile(
    r"(?!.*--out)(?:git (?:status|diff|log|show)|ls)(?: [\w./=,@+^~%-]+)*"
    r"|(?P<repair>git (?:checkout(?: HEAD)? --|restore)(?: (?:\./)?\.claude/hooks/[\w-]+\.(?:py|sh))+"
    r"|python3 (?:[\w./~][\w./=,@+^~%-]*/)?scripts/install\.py(?: [\w./=,@+^~%-]+)*)",
    re.A,
)
# Biến chính sách → giá trị nhận, giá trị cuối là mức chặt nhất (dùng khi gõ sai, như `_lib.sh`).
POLICY_VALUES = {"XT_GUARD_POLICY": ("default", "strict"), "XT_GUARD_PHASE": ("harden",)}
LEADING_UPS = re.compile(r"(?:\.\./)+")
# Hạn hook (giây) khai ở `framework/templates/harness/`; plugin OpenCode không khai hạn nên dùng số chung. Quá hạn thì phần
# lớn host cho lời gọi chạy, nên adapter tự chặn ở `HOOK_SHARE` của hạn, tính từ lúc nhận payload; phần còn lại dành cho
# khởi động Python và bước đang chạy dở khi hết giờ (AUD-SEC-1047).
HOOK_SECONDS = {"codex": 30, "gemini": 30, "cursor": 30, "copilot": 30, "grok": 10, "opencode": 30, "opencode2": 30}
HOOK_SHARE = 0.6
HOSTS = tuple(HOOK_SECONDS)


class ForeignRoot(Exception):
    """Git không trả lời, và repo chứa `cwd` có guard của người dùng khác: không chạy mã đó, cũng không cho qua."""


def project_roots(cwd: str) -> List[str]:
    """Gốc repo git chứa `cwd` (host chạy hook ở thư mục làm việc của phiên). Git không chạy được, báo lỗi (`dubious
    ownership`) hay quá 3 giây (hạn hook ngắn nhất là 10) thì tự tìm như git, để không mất guard ở thư mục con, và xét
    thêm chính `cwd` (`.git` ở đó hỏng thì gốc tìm được là repo ngoài): một guard chặn là chặn."""
    try:
        r = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=3
        )
    except (OSError, subprocess.SubprocessError):
        return _roots_without_git(cwd, False)
    top = r.stdout.strip() if r.returncode == 0 else ""
    return [top] if top else _roots_without_git(cwd, True)


def _roots_without_git(cwd: str, refused: bool) -> List[str]:
    """Từ `cwd` (đã theo symlink) đi lên: gốc repo gần nhất có guard và tin được (`_is_ours`), rồi `cwd`; không có gốc như
    thế thì chỉ `cwd`. Kho con không có guard bị bỏ qua; thư mục cha không phải gốc repo không bao giờ được chọn. Repo cha
    không tin được: git đã từ chối (`refused`) thì tìm tiếp lên trên, git chưa trả lời thì `ForeignRoot`."""
    here = Path(os.path.realpath(cwd))
    for top in (here, *here.parents):
        if not os.path.isfile(top / ".claude/hooks/guard.py") or not _is_repo(str(top / ".git")):
            continue
        if _is_ours(top):
            return list(dict.fromkeys((str(top), cwd)))
        if top != here and not refused:  # `cwd` thì guard ở đó vẫn được xét
            raise ForeignRoot(str(top))
    return [cwd]


def _is_ours(top: Path) -> bool:
    """Guard của `top` do mình hay root đặt, hoặc cùng bản cài với adapter đang chạy (container chạy bằng uid khác): người
    dùng khác trên máy có thể đặt sẵn `/tmp/.git` và `/tmp/.claude`, nên adapter phải ở đúng chỗ cài của `top`, không chỉ
    nằm đâu đó bên dưới. Xét chủ của chính symlink, không xét đích. Windows không có uid nên không so."""
    euid = getattr(os, "geteuid", None)
    if euid is None or Path(os.path.realpath(__file__)).parent in (top / ".xtemplates/scripts", top / "scripts"):
        return True
    parts = (".git", ".claude", ".claude/hooks", ".claude/hooks/guard.py")
    try:
        return {os.lstat(top / p).st_uid for p in parts} <= {euid(), 0}
    except OSError:
        return False


def _is_repo(git: str) -> bool:
    """`.git` mà git nhận: có `HEAD` đúng dạng, `objects`, `refs`; tệp `gitdir:` (worktree, submodule) thì xét đích của nó.
    `.git` rỗng hay hỏng bị bỏ qua để tìm tiếp lên trên, không cho nó chọn một guard khác."""
    link = GIT_FILE.fullmatch(_head(git))
    git = os.path.join(os.path.dirname(git), link[1]) if link else git
    common = os.path.join(git, _head(os.path.join(git, "commondir")))
    parts = all(os.path.isdir(os.path.join(common, d)) for d in ("objects", "refs"))
    return parts and bool(GIT_HEAD.match(_head(os.path.join(git, "HEAD"))))


def _head(path: str) -> str:
    """Đầu tệp thường `path` (FIFO thì `open` treo); không đọc được → rỗng."""
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(4096).strip()
    except OSError:
        return ""


def load_guard(root: str) -> Optional[types.ModuleType]:
    """`<root>/.claude/hooks/guard.py` biên dịch từ nguồn mỗi lần (không pyc — AUD-SEC-074); không có → None."""
    p = Path(root) / ".claude" / "hooks" / "guard.py"
    if not p.is_file():
        return None
    m = types.ModuleType("guard")
    m.__file__ = str(p)
    sys.modules["guard"] = m
    exec(compile(p.read_bytes(), str(p), "exec", dont_inherit=True), m.__dict__)
    return m


def local_cores(host: str, cores: List[Core], root: str, visited: List[str], due: float) -> List[Core]:
    """Payload Bash/Edit tương đương của lời gọi MCP trong `cores` (nhiều nhất một) chạy lệnh hay ghi, xoá tệp cục bộ, do `mcp_local.py` của dự án đọc
    như hook của Claude Code (ADR-0184), dừng ở `due`. Không đọc được thì chặn. Hook của bản khung chưa có tệp đó → rỗng."""
    reader = Path(root) / ".claude" / "hooks" / "mcp_local.py"
    if not cores or cores[0]["tool"] != "mcp":
        return []
    core = cores[0]
    if not reader.is_file() and not reader.with_name("pre-mcp-local-guard.sh").is_file():
        return []
    space: Dict[str, Any] = {"__name__": "mcp_local"}
    try:
        exec(compile(reader.read_bytes(), str(reader), "exec", dont_inherit=True), space)
        items = space["translate"](
            {"tool_name": core["tool_name"], "tool_input": core["input"], "cwd": core["cwd"]}, due
        )
    except (Exception, SystemExit) as exc:
        why = f"adapter: không đọc được tham số của tool MCP ({type(exc).__name__}) — .claude/hooks/mcp_local.py vắng hoặc hỏng "
        return [{"tool": UNPARSED, "reason": why + "thì khôi phục bằng git checkout -- .claude/hooks/mcp_local.py"}]
    if items and items[0][0] in LOCAL_STOPS:
        return [{"tool": UNPARSED, "reason": "adapter: " + LOCAL_STOPS[items[0][0]]}]
    return [c for _, x in items for c in to_core(host, x["tool_name"], x["tool_input"], x["cwd"], root, visited)]


def _guard_removed(root: str) -> bool:
    """Settings của dự án gọi hook guard của khung (harness đã cài) mà `guard.py` không có: bị gỡ, không phải chưa cài."""
    home = Path(root) / ".claude"
    try:
        named = "pre-bash-guard.sh" in (home / "settings.json").read_text("utf-8", "replace")
        return named and not (home / "hooks" / "guard.py").is_file()
    except OSError:
        return False


def mcp_name(host: str, name: str) -> Optional[str]:
    """Tên MCP của host → `mcp__<server>__<tool>` mà luật MCP của guard đọc; không phải MCP → None. Gemini
    `mcp_<server>_<tool>` và OpenCode `<server>_<tool>` (docs OpenCode mcp-servers, đọc 2026-11-02) tách ở `_` đầu
    (server có `_` thì tách sai — giới hạn đã biết; shell/ghi/patch đã xét trước nên tool dựng sẵn không tới đây); Cursor
    `MCP:<tool>` không nêu server; Grok `server__tool` không tiền tố."""
    if name.startswith("mcp__"):
        return name
    if name.startswith("MCP:"):
        return f"mcp__{host}__{name[4:]}"
    if host == "gemini" and name.startswith("mcp_") and "_" in name[4:]:
        server, _, tool = name[4:].partition("_")
        return f"mcp__{server}__{tool}"
    # review #411 🔴: merge qua MCP từng không được xét
    if host in ("opencode", "opencode2") and "_" in name.strip("_"):
        server, _, tool = name.strip("_").partition("_")
        return f"mcp__{server}__{tool}"
    if host in ("grok", "copilot") and "__" in name.strip("_"):
        return f"mcp__{name}"
    return None


def _strings(args: Dict[str, Any], keys: Tuple[str, ...]) -> List[str]:
    return [v for k in keys for v in [args.get(k)] if isinstance(v, str) and v]


def _paths(args: Dict[str, Any]) -> List[str]:
    lists = [args.get(k) for k in PATH_LIST_KEYS]
    return _strings(args, PATH_KEYS) + [p for v in lists if isinstance(v, list) for p in v if isinstance(p, str) and p]


def patch_paths(text: str) -> List[str]:
    """Đường file trong thân patch: mỗi dòng (tách ở `\\n`) cắt `PATCH_TRIM` hai đầu, mang tiền tố của `PATCH_HEADERS` thì
    phần sau cắt `PATCH_TRIM` là đường (khoảng trắng bên trong giữ nguyên; rỗng thì bỏ). Chặt hơn parser OpenCode: dòng
    ngữ cảnh ` *** Update File: x` trong hunk cũng bị coi là tiêu đề — chặn nhầm theo hướng an toàn (nợ đã biết)."""
    found: List[str] = []
    for line in text.split("\n"):
        head = line.strip(PATCH_TRIM)
        for prefix in PATCH_HEADERS:
            path = head[len(prefix) :].strip(PATCH_TRIM) if head.startswith(prefix) else ""
            if path:
                found.append(path)
    return found


def targets(path: str, cwd: str, root: str) -> List[str]:
    """Các đường guard phải xét cho một đường ghi của host (T-5424); guard chặn khi một dạng bị deny (chiều chặt).
    Bỏ tiền tố `local:` rồi xét như dưới, thêm dạng nguyên chữ (AUD-HAR-1028). Tuyệt đối → giữ, thêm dạng gộp `..` theo
    chữ. Tương đối → (1) nguyên văn nếu bắt đầu bằng `~`, `~user`, `$HOME`, `${HOME}` (guard mở như shell; OpenCode 2.x
    mở `~`/`~/`), (2) ghép `cwd` (Codex không mở home: `~`/`$HOME` là thư mục tương đối), (3) ghép `cwd` rồi gộp `..` theo
    chữ như host (guard theo đường vật lý — symlink ở cwd hay giữa đường thì lệch), (4) ghép gốc dự án, cả hai dạng (host
    giải theo gốc workspace mà gửi cwd con). Bỏ dạng trùng chữ."""
    local = LOCAL_REF.match(path)
    if local:
        return [*targets(path[local.end() :], cwd, root), os.path.join(cwd, path)]
    dotted = ".." in path.split("/")
    if os.path.isabs(path):
        return list(dict.fromkeys([path, os.path.normpath(path)])) if dotted else [path]
    raw = [path] if path.startswith("~") or HOME_REF.match(path) else []
    if raw and dotted:
        raw.append(os.path.normpath(os.path.expanduser(HOME_REF.sub("~", path))))
    at_cwd, at_root = os.path.join(cwd, path), os.path.join(root, path)
    lexical, rooted = os.path.normpath(at_cwd), os.path.normpath(at_root)
    return list(dict.fromkeys([*raw, at_cwd, lexical, *([] if lexical == rooted else [at_root, rooted])]))


def host_targets(host: str, path: str, cwds: List[str], root: str) -> List[str]:
    """`targets` ở từng thư mục phiên có thể đang đứng. OpenCode 2.x lưu cwd của `cd` theo phiên mà không cho plugin đọc,
    nên phiên khôi phục có cwd không ai biết: thêm dạng bỏ các `..` đầu rồi ghép gốc dự án (AUD-HAR-1028)."""
    found = [t for cwd in cwds for t in targets(path, cwd, root)]
    if host == "opencode2" and not os.path.isabs(path):
        found.append(os.path.join(root, LEADING_UPS.sub("", os.path.normpath(path), count=1)))
    return list(dict.fromkeys(found))


def visited_dirs(raw: Any) -> List[str]:
    """Thư mục mà tool `cd` từng đổi tới (khoá `cwds` do plugin OpenCode 2.x gửi); bỏ thứ không phải đường tuyệt đối trên
    máy này (`gpu:/work` là máy khác)."""
    seen = raw.get("cwds") if isinstance(raw, dict) else None
    dirs = [d for d in seen if isinstance(d, str) and os.path.isabs(d)] if isinstance(seen, list) else []
    return list(dict.fromkeys(dirs))


def shell_dirs(host: str, args: Dict[str, Any], cwds: List[str], root: str) -> List[str]:
    """Thư mục lệnh shell có thể chạy: `cwds`, thêm thư mục mà lời gọi nêu ở `SHELL_DIR_KEYS` (OpenCode 2.x giải nó như
    đường của tool ghi; AUD-HAR-1028, 1072) với `~` đã mở vì guard chỉ nhận cwd tuyệt đối."""
    named = [t for w in _strings(args, SHELL_DIR_KEYS) for t in host_targets(host, w, cwds, root)]
    opened = [os.path.expanduser(HOME_REF.sub("~", t)) for t in named]
    return list(dict.fromkeys([*cwds, *(d for d in opened if os.path.isabs(d))]))


def _unparsed(tool: str, what: str) -> Core:
    why = f"adapter: tool {tool!r} không có {what} đọc được (khoá đối số lạ) — guard không xét được nên chặn (AUD-SEC-351)"
    return {"tool": UNPARSED, "reason": why}


def to_core(host: str, tool: str, args: Any, cwd: str, root: str, visited: Optional[List[str]] = None) -> List[Core]:
    """Một lời gọi tool của host → các payload trung lập cần xét (rỗng = không có gì để chặn). Tool shell/ghi/patch mà
    không trích được lệnh/đường → một payload `UNPARSED` (`decide` chặn). `visited`: thư mục khác phiên có thể đang đứng
    (sau tool `cd`) — lệnh và đường tương đối được xét ở từng thư mục."""
    cwds = list(dict.fromkeys([cwd, *(visited or [])]))
    args = args if isinstance(args, dict) else {}
    base: Core = {"cwd": cwd, "project_dir": root}
    low = tool.lower()
    if low in SHELL_TOOLS:
        cmds = _strings(args, SHELL_KEYS)
        dirs = shell_dirs(host, args, cwds, root)
        # Guard đọc lệnh PowerShell bằng luật riêng, nhận ra theo `tool_name` (AUD-HAR-596)
        named = {"tool_name": "PowerShell"} if low == "powershell" else {}
        shells = [{**base, **named, "cwd": d, "tool": "bash", "command": cmd} for cmd in cmds[:1] for d in dirs]
        return shells or [_unparsed(tool, "lệnh (`command`)")]
    if low in PATCH_TOOLS | HOST_PATCH_TOOLS.get(host, frozenset()):
        paths = [p for text in _strings(args, PATCH_KEYS) for p in patch_paths(text)]
        found = [t for p in paths for t in host_targets(host, p, cwds, root)]
        return [{**base, "tool": "edit", "path": p} for p in found] or [_unparsed(tool, "đường file")]
    if low in EDIT_TOOLS:
        # `input.file_path` ghi đè theo từng đường vì guard `setdefault` — khoá của host từng che đường của core (T-5424).
        found = [t for p in _paths(args) for t in host_targets(host, p, cwds, root)]
        cores = [{**base, "tool": "edit", "path": p, "input": {**args, "file_path": p}} for p in found]
        return cores or [_unparsed(tool, "đường file")]
    name = mcp_name(host, tool)
    return [{**base, "tool": "mcp", "tool_name": name, "input": args}] if name else []


def parse(host: str, raw: Any) -> Tuple[str, Any, str, str]:
    """(tool, args, cwd, phiên) từ payload của host. Copilot camelCase (`toolName`/`toolArgs`), Grok (`toolName`/
    `toolInput`), OpenCode 1.x/2.x (`tool`/`args` do plugin dựng, cùng dạng); còn lại kiểu Claude (`tool_name`/
    `tool_input`)."""
    raw = raw if isinstance(raw, dict) else {}
    tool = raw.get("tool_name") or raw.get("toolName") or raw.get("tool") or ""
    args = raw.get("tool_input", raw.get("toolInput", raw.get("toolArgs", raw.get("args"))))
    if isinstance(args, str):  # Copilot/Cursor có lúc gửi chuỗi JSON
        try:
            args = json.loads(args)
        except ValueError:
            args = {"command": args}
    cwd = raw.get("cwd") or raw.get("workspaceRoot") or (raw.get("workspace_roots") or [""])[0] or os.getcwd()
    session = raw.get("session_id") or raw.get("sessionId") or raw.get("conversation_id") or raw.get("sessionID") or ""
    return str(tool), args, str(cwd), str(session)


def settle_policy() -> str:
    """Biến chính sách có giá trị lạ → mức chặt nhất của nó, đặt lại vào môi trường vì guard tự đọc; trả lời báo (R-44)."""
    notes = ""
    for name, values in POLICY_VALUES.items():
        if os.environ.get(name, "") not in ("", *values):
            os.environ[name] = values[-1]
            notes += (
                f" ({name} có giá trị lạ nên dùng mức {values[-1]}; giá trị nhận: {', '.join(values)}, hoặc bỏ trống)"
            )
    return notes


def _policy(guard: types.ModuleType, raw: Dict[str, Any]) -> Dict[str, Any]:
    """Chính sách mặc định của guard; khi `XT_GUARD_POLICY=strict` thì `ask` còn lại thành deny: hook Claude hỏi người, còn
    các host này không cưỡng chế được câu hỏi nên chặn (AUD-HAR-1027, D-840)."""
    out: Dict[str, Any] = guard.apply_policy(raw)
    strict = os.environ.get("XT_GUARD_POLICY") == "strict"
    if not strict or raw.get("decision") != "ask" or out.get("decision") == "deny":
        return out
    why = f"{raw.get('reason') or ''} — XT_GUARD_POLICY=strict: host này không hỏi người được nên chặn"
    return {**out, "decision": "deny", "reason": why}


def _log(guard: types.ModuleType, core: Core, out: Dict[str, Any], session: str) -> None:
    """Ghi quyết định vào `.autopilot/guard-log.jsonl` như `guard.main` (AUD-HAR-208: `loop stats` đếm được ở host khác);
    guard chỉ giữ họ lệnh và băm của lời gọi.
    Chỉ quan sát: guard bản cũ không có `_log_decision` hay lỗi ghi đều không đổi quyết định."""
    try:
        mode = guard.CORE_MODES.get(core["tool"], "")
        given = core.get("input") or {k: core[k] for k in ("command", "path") if k in core}
        call = {"session_id": session, "tool_name": core.get("tool_name") or core["tool"], "tool_input": given}
        guard._log_decision(mode, call, out, core["project_dir"])
    except Exception:
        return


def write_journal(journal: List[Entry], due: float) -> None:
    """Ghi các quyết định vào nhật ký. Gọi sau khi đã trả lời host, và dừng ở `due`: hạn hook của host tính tới lúc tiến trình
    này thoát, quá hạn thì host có thể bỏ quyết định đã nhận."""
    for entry in journal:
        if time.monotonic() >= due:
            return
        _log(*entry)


def decide(
    guard: types.ModuleType,
    cores: List[Core],
    due: float = float("inf"),
    session: str = "",
    journal: Optional[List[Entry]] = None,
) -> Tuple[bool, str, str]:
    """`_decide` với một hạn giờ `due` chung cho mọi payload: hết giờ là chặn (AUD-SEC-1047). Guard bản cũ không có
    `DEADLINE` thì chỉ xét hạn giữa các payload. `journal`: nhận các quyết định để `write_journal` ghi sau."""
    if hasattr(guard, "DEADLINE"):
        guard.DEADLINE.set(due)
    try:
        return _decide(guard, cores, due, session, [] if journal is None else journal)
    except BaseException as exc:
        if type(exc).__name__ != "ScanTimeout":  # guard ném khi quá `DEADLINE`, cố ý không là `Exception`
            raise
        return True, "BUDGET", LATE_WHY


def decide_all(
    guard: types.ModuleType,
    cores: List[Core],
    local: Callable[[], List[Core]],
    due: float,
    session: str,
    journal: List[Entry],
) -> Tuple[bool, str, str]:
    """Luật cho chính lời gọi trả lời trước, rồi mới đọc phần tệp và lệnh cục bộ của tool MCP (`local`): lời gọi dựng cho
    nặng không làm trễ lời chặn vốn có. Cả hai dùng chung `due`."""
    first = decide(guard, cores, due, session, journal)
    return first if first[0] else decide(guard, local(), due, session, journal)


def _no_verify_why(out: Dict[str, Any]) -> str:
    """Lý do chặn khi lệnh bỏ qua git hook — sàn của khung ở host không có hook Claude; không bỏ qua → rỗng."""
    if out.get("commit") and out.get("no_verify"):  # Claude Code: hook Bash tự chạy cổng; host khác chỉ có git hook
        return "`git commit --no-verify` bỏ qua sàn git hook — host này không có cổng commit của hook Claude (ADR-0064 lát C)"
    if out.get("push_no_verify"):  # AUD-SEC-352: sàn `pre-push` (nhánh chính, force, xoá nhánh từ xa) là git hook
        return "`git push --no-verify`/`core.hooksPath` bỏ qua git hook `pre-push` — sàn của khung ở host này (ADR-0064 lát C)"
    return ""


def _lost_why(guard: types.ModuleType) -> str:
    """Lời báo khi guard không dùng được `pwsh_plain.py` (`LOST`, ADR-0185); lành hay guard bản cũ → rỗng."""
    if not getattr(guard, "LOST", None):
        return ""
    return (
        " — hàng rào của khung thiếu .claude/hooks/pwsh_plain.py hoặc tệp đó hỏng nên lệnh PowerShell bị chặn nhiều hơn; "
        "khôi phục bằng git checkout -- .claude/hooks/pwsh_plain.py"
    )


def _blind_ok(core: Core, repair: bool = False) -> bool:
    """Lời gọi vẫn chạy khi hàng rào hỏng: lệnh chỉ đọc hoặc lệnh khôi phục, khớp trọn `BLIND_OK` (ADR-0185); `repair`:
    chỉ lệnh khôi phục."""
    hit = BLIND_OK.fullmatch(str(core.get("command") or "")) if core["tool"] == "bash" else None
    return hit is not None and (not repair or hit["repair"] is not None)


def _decide(
    guard: types.ModuleType, cores: List[Core], due: float, session: str, journal: List[Entry]
) -> Tuple[bool, str, str]:
    """(chặn?, mã, lý do) — chặn ngay ở payload đầu tiên bị deny."""
    for core in cores:
        if core["tool"] == UNPARSED:
            return True, UNPARSED, str(core["reason"])
        left = due - time.monotonic()
        if left <= 0:
            return True, "BUDGET", LATE_WHY
        # Tiến trình `merge-check` gọi mạng tới 90 s: quá hạn thì guard coi là lỗi và chặn
        vars(guard)["MERGE_CHECK_TIMEOUT"] = min(getattr(guard, "MERGE_CHECK_TIMEOUT", left), left)
        try:
            out = _policy(guard, guard._core_decision(core))
        except Exception:  # bộ luật lỗi giữa chừng: như guard.main — fail-open trừ merge
            mode = "bash" if core["tool"] == "bash" else core["tool"]
            payload = {"tool_name": core.get("tool_name"), "tool_input": {"command": core.get("command")}}
            out = _policy(guard, guard._failure_decision(mode, payload, str(core.get("command") or "")))
        if out.get("failed"):
            out = {**out, "decision": "" if _blind_ok(core) else "deny"}
        why = "" if out.get("decision") == "deny" else _no_verify_why(out)
        if why:
            out = {**out, "decision": "deny", "code": "NO_VERIFY", "reason": why}
        journal.append((guard, core, out, session))
        if out.get("decision") == "deny":
            return True, str(out.get("code") or ""), str(out.get("reason") or "")
    return False, "", ""


def render(host: str, deny: bool, reason: str) -> Tuple[str, int]:
    """(stdout, exit) theo giao thức chặn của host (research §9): JSON deny là chính; Cursor đòi JSON hợp lệ cả khi
    cho qua (JSON hỏng = chặn), Gemini cho qua nói rõ."""
    if host == "codex":
        body = {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}
        return (json.dumps({"hookSpecificOutput": body}, ensure_ascii=False) if deny else ""), 0
    if host == "cursor":
        out = (
            {"permission": "deny", "user_message": reason, "agent_message": reason} if deny else {"permission": "allow"}
        )
        return json.dumps(out, ensure_ascii=False), 0
    if host == "copilot":
        doc = {"permissionDecision": "deny", "permissionDecisionReason": reason}
        return (json.dumps(doc, ensure_ascii=False) if deny else ""), 0
    if host == "gemini":
        return json.dumps(
            {"decision": "deny", "reason": reason} if deny else {"decision": "allow"}, ensure_ascii=False
        ), 0
    # grok, opencode, opencode2
    return (json.dumps({"decision": "deny", "reason": reason}, ensure_ascii=False) if deny else ""), 0


def run(
    host: str,
    raw: Any,
    loader: Callable[[str], Optional[types.ModuleType]] = load_guard,
    send: Callable[[str], object] = str,
) -> Tuple[str, int]:
    """(stdout, exit) cho một lời gọi của host. `send` đưa stdout cho host trước khi ghi nhật ký."""
    due = time.monotonic() + HOOK_SECONDS[host] * HOOK_SHARE  # gồm cả tìm gốc repo và nạp guard
    journal: List[Entry] = []
    answer = _answer(host, raw, loader, due, journal)
    send(answer[0])
    write_journal(journal, due)
    return answer


def _answer(
    host: str, raw: Any, loader: Callable[[str], Optional[types.ModuleType]], due: float, journal: List[Entry]
) -> Tuple[str, int]:
    note = settle_policy()
    if note:  # lời gọi được cho qua thì host không có chỗ nhận chữ; ít nhất nhật ký hook của nó có
        sys.stderr.write(f"xt_adapter:{note}\n")
    cores: List[Core] = []
    try:
        tool, args, cwd, session = parse(host, raw)
        for root in project_roots(cwd):  # gốc repo trước: nó đã chặn thì không chạy guard ở `cwd`
            cores = to_core(host, tool, args, cwd, root, visited_dirs(raw))
            guard = loader(root)
            if guard is None and not _guard_removed(root):  # dự án chưa cài harness của khung: không có luật để áp
                continue
            if guard is None:
                if all(map(_blind_ok, cores)):
                    continue
                why = "hàng rào bị gỡ: settings gọi hook guard mà thiếu .claude/hooks/guard.py — khôi phục bằng git checkout"
                why += " -- .claude/hooks/guard.py hoặc python3 .xtemplates/scripts/install.py . [BROKEN_GUARD]"
                return render(host, True, why + note)
            local = functools.partial(local_cores, host, cores, root, visited_dirs(raw), due)
            deny, code, reason = decide_all(guard, cores, local, due, session, journal)
            if deny:
                return render(host, True, (f"{reason} [{code}]" if code else reason) + _lost_why(guard) + note)
    except ForeignRoot as exc:
        why = f"adapter: git không trả lời và guard ở {exc} thuộc người dùng khác nên không được chạy — chạy lại khi "
        why += "`git rev-parse --show-toplevel` phản hồi, hay sửa chủ của `.git` và `.claude` ở đó [FOREIGN_ROOT]"
        return render(host, True, why)
    # Guard hỏng hay không nạp được, kể cả tự thoát (`SystemExit`): 4/6 host coi lỗi hook là cho qua (review #411 🔴, research §9)
    except (Exception, SystemExit) as exc:
        if cores and all(_blind_ok(core, repair=True) for core in cores):
            return render(host, False, "")
        why = f"guard của khung không nạp/chạy được ({type(exc).__name__}) — khôi phục bằng git checkout -- "
        why += (
            ".claude/hooks/guard.py, không được thì python3 <khung>/scripts/install.py . --force-harness [BROKEN_GUARD]"
        )
        return render(host, True, why)
    return render(host, False, "")


def main(argv: Optional[List[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    host = argv[0] if argv else ""
    if host not in HOSTS:
        sys.stderr.write(f"xt_adapter: host phải là một trong {', '.join(HOSTS)}\n")
        return 2
    for stream in (sys.stdin, sys.stdout, sys.stderr):  # bảng mã của máy có thể không đọc, không in được chữ Việt
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(
                encoding="utf-8", errors="surrogateescape" if stream is sys.stdin else "backslashreplace"
            )
    text = sys.stdin.read()
    try:
        raw = json.loads(text or "{}")
    except (ValueError, RecursionError):
        if '"tool' in text:  # lời gọi tool mà đọc không được thì không phải stdin rác (ADR-0185)
            sys.stdout.write(render(host, True, "adapter không đọc được payload của lời gọi này [UNPARSED]")[0])
            return 0
        raw = {}
    return run(host, raw, send=lambda out: print(out, end="", flush=True))[1]


if __name__ == "__main__":
    sys.exit(main())
