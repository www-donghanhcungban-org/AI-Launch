"""Họ lệnh và băm cho nhật ký quyết định của guard (`.autopilot/guard-log.jsonl`, T-5825).

Họ lệnh luôn ghép từ chữ khai sẵn trong tệp này: chương trình, lệnh con hay động từ ngoài danh sách thành `khác`. Vì vậy
đối số, đường dẫn, giá trị biến và bí mật trần không vào nhật ký được, kể cả khi bộ tách lệnh đọc sai. Băm cùng dạng với
`xt_denials.digest` nên nối được với sổ từ chối của Auto và nhận ra lời gọi thử lại y nguyên.

Lệnh ghép ghi họ của mọi câu, kể cả câu sau `sudo`, `env`, `timeout`, `bash -c`, vì nhật ký không biết câu nào làm cả lệnh bị
chặn. Không đọc: câu nằm trong nháy (`echo "$(…)"`), lệnh chạy ở máy xa, thân heredoc.

`guard.py` biên dịch tệp này từ nguồn mỗi lần dùng và chỉ khi dự án có `.autopilot/`. Thiếu hoặc lỗi thì nhật ký ghi dòng
không có hai trường này; quyết định của guard không đổi. Chỉ stdlib.
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
from collections import deque
from typing import Any

MAX_CHARS = 20_000  # tính sau khi bỏ thân heredoc; bộ tách từ của shlex đọc từng ký tự
MAX_FAMILIES = 12
MAX_DEPTH = 3  # số lớp `bash -c`, `eval` lồng nhau được đọc
OTHER = "khác"
EDIT = "sửa tệp"
SETUP = frozenset({"cd", "export", "set"})  # câu chuẩn bị: chỉ ghi khi lệnh không còn gì khác
PUNCTUATION = ";&|()<>\n"
REDIRECTS = (">", "<", ">&", "<&", ">|")
# Chú thích giữa dòng mà sau `#` còn nháy thì giữ nguyên: có thể là chữ trong nháy.
COMMENT_RE = re.compile(r"^[ \t]*#.*$|(?<=[ \t;])#[^#'\"\n]*$", re.M)
HEREDOC_RE = re.compile(r"(?<!<)<<-?[ \t]*\\?(['\"]?)([\w.-]+)\1")
CONTINUED = {False: re.compile(r"\\\r?\n"), True: re.compile(r"`\r?\n")}  # khoá: có phải PowerShell
ASSIGN_RE = re.compile(r"[A-Za-z_]\w*\+?=", re.ASCII)
KEYWORDS = frozenset("! { } do done elif else esac fi if then until while".split())  # bỏ, đọc tiếp lệnh ngay sau
HEADS = frozenset("case for foreach select".split())  # phần còn lại của câu là biến và danh sách, không phải lệnh
WRAPPERS = frozenset(  # chạy lệnh ghi trong đối số
    "command doas env exec flock ionice nice nohup setsid sshpass stdbuf sudo time timeout watch xargs".split()
)
LEADING = {"flock": 1, "timeout": 1}  # số đối số đứng trước lệnh
SHELLS = frozenset("bash dash ksh sh zsh".split())
PWSH = frozenset({"powershell", "pwsh"})
_SHELL_FLAGS = "-o -O -eo -uo -euo -euxo -exo --rcfile --init-file"
_KUBE = "-n --namespace --kubeconfig --context --kube-context --cluster --user --as -s --server"
_NODE = "--prefix -C --dir --cwd -w --workspace --filter -F --registry --userconfig --reporter --loglevel"
_PYTHON_FLAGS = "-X -W -c"
_VALUE_FLAGS = {  # chương trình → cờ nuốt từ kế, khi cờ đứng trước lệnh con hay trước lệnh được bọc
    "git": "-C -c --git-dir --work-tree --namespace --config-env",
    "gh": "-R --repo --hostname",
    "npm": _NODE,
    "pnpm": _NODE,
    "yarn": _NODE,
    "bun": _NODE,
    "python": _PYTHON_FLAGS,
    "python3": _PYTHON_FLAGS,
    "uv": "--directory --project --config-file --cache-dir --color -p --python",
    "pip": "--proxy --log --python --cache-dir --retries --timeout",
    "cargo": "-C -Z --config --color",
    "go": "-C",
    "docker": "-H --host -c --context --config -l --log-level",
    "podman": "-c --connection --url --log-level --root",
    "kubectl": _KUBE,
    "helm": _KUBE,
    "aws": "--profile --region --output --endpoint-url --query --ca-bundle --color",
    "gcloud": "--project --account --configuration --format --verbosity",
    "az": "--subscription -o --output --query",
    "systemctl": "-H --host -M --machine -t --type -p --property -n --lines -o --output --state",
    "bash": _SHELL_FLAGS,
    "sh": _SHELL_FLAGS,
    "zsh": _SHELL_FLAGS,
    "dash": _SHELL_FLAGS,
    "ksh": _SHELL_FLAGS,
    "sudo": "-u --user -g --group -h --host -p --prompt -C -D --chdir -R --chroot -T -U -r --role -t --type",
    "doas": "-u -C",
    "env": "-u --unset -C --chdir",
    "exec": "-a",
    "flock": "-w --timeout -E",
    "ionice": "-c --class -n --classdata",
    "nice": "-n --adjustment",
    "sshpass": "-p -f -d -P",
    "stdbuf": "-i -o -e",
    "time": "-f --format -o --output",
    "timeout": "-s --signal -k --kill-after",
    "watch": "-n --interval",
    "xargs": "-n -P -I -L -d -a -s -E --max-args --max-procs --delimiter --arg-file --max-lines",
}
VALUE_FLAGS = {name: frozenset(words.split()) for name, words in _VALUE_FLAGS.items()}
_PACKAGE = (
    "add audit build ci create dlx exec init install lint outdated publish remove run start test typecheck update"
)
_PYTHON = """autonomy-bench.py build check-links.py coverage guard.py http.server install.py json.tool mypy pip pytest ruff
    unittest venv xt.py xt_pr_queue.py xt_toil.py"""
_SUBCOMMANDS = {  # chương trình có lệnh con → lệnh con được ghi
    "git": """add am apply archive bisect blame branch checkout cherry-pick clean clone commit config describe diff fetch
        filter-branch format-patch gc grep init log ls-files ls-remote ls-tree merge merge-base mv notes pull push rebase
        reflog remote reset restore rev-list rev-parse revert rm show stash status submodule switch symbolic-ref tag
        update-index update-ref worktree""",
    "gh": "alias api auth cache extension gist issue label pr project release repo ruleset run search secret variable workflow",
    "npm": _PACKAGE,
    "pnpm": _PACKAGE,
    "yarn": _PACKAGE,
    "bun": _PACKAGE,
    "python": _PYTHON,
    "python3": _PYTHON,
    "uv": "add build lock pip publish remove run sync tool venv",
    "pip": "download freeze install list show uninstall",
    "cargo": "add bench build check clippy fmt install publish run test update",
    "go": "build env fmt generate get install list mod run test tool vet",
    "docker": "build buildx compose cp exec image images kill login logs network ps pull push rm rmi run stop system volume",
    "podman": "build compose cp exec images kill login logs ps pull push rm rmi run stop system volume",
    "kubectl": "apply config create delete describe drain exec get logs patch port-forward rollout scale",
    "helm": "install list repo rollback template uninstall upgrade",
    "terraform": "apply destroy fmt import init output plan state validate workspace",
    "aws": "cloudformation ec2 ecs eks iam lambda logs rds s3 s3api sts",
    "gcloud": "app auth builds compute config container projects run sql storage",
    "az": "account acr aks group keyvault login storage vm webapp",
    "systemctl": "daemon-reload disable enable restart start status stop",
}
SUBCOMMANDS = {name: frozenset(words.split()) for name, words in _SUBCOMMANDS.items()}
PROGRAMS = frozenset(  # chương trình (cả cmdlet PowerShell, chữ thường) chỉ ghi tên
    """: . [ [[ apt apt-get awk base64 basename bash brew bunx cat chmod chown cmp command corepack cp curl cut dash date dd deno df
    diff dig dirname dnf doas dropdb du echo env eval exec false fd file find flock gawk gitleaks grep gunzip gzip head hostname id
    ionice ip jq kill killall ksh less ln ls lsof make mkdir mkfs mktemp mongosh mount mv mypy mysql nano nc nice node nohup npx openssl
    perl php pgrep pkill powershell printenv printf ps psql pwd pwsh pytest read readlink realpath redis-cli rg rm rmdir rsync ruby ruff
    scp sed seq setsid sh sha256sum shellcheck shred sleep sort source sqlite3 ssh sshpass stat stdbuf sudo su tail tar tee test time
    timeout top touch tr tree true truncate tsc type ulimit umask uname uniq unlink unzip vim wait watch wc wget which whoami
    xargs yq zip zsh
    clear-content copy-item export-csv foreach-object format-list format-table get-childitem get-command get-content
    get-item get-location get-process get-service invoke-expression invoke-restmethod invoke-webrequest join-path measure-object
    move-item new-item out-file remove-item rename-item resolve-path select-object select-string set-content set-item
    set-location sort-object start-process stop-process test-path where-object write-host write-output""".split()
)
MCP_VERBS = frozenset(
    """add close comment copy create delete disable edit enable execute fetch find fork get insert list merge move patch push
    query read remove rename replace request resolve run search send set submit trash trigger unlink update write""".split()
)


def program(word: str, fold: bool) -> str:
    """Tên chương trình không kèm thư mục và đuôi `.exe`; `fold`: PowerShell không phân biệt hoa thường."""
    return (word.lower() if fold else word).rsplit("/", 1)[-1].removesuffix(".exe")


def operands(name: str, words: list[str]) -> list[str]:
    """Phần đối số từ chỗ hết cờ (`git -C dir push origin` → `push origin`); chỉ có cờ → rỗng."""
    values, skip = VALUE_FLAGS.get(name, frozenset()), False
    for i, word in enumerate(words):
        if not skip and not word.startswith("-"):
            return words[i:]
        skip = not skip and word in values
    return []


def without_heredocs(text: str) -> str:
    """Bỏ thân heredoc cùng dòng mốc; `<<` không có dòng mốc nào phía sau thì không phải heredoc."""
    lines = text.split("\n")
    last = {line.strip(): i for i, line in enumerate(lines)}
    out: list[str] = []
    marks: deque[str] = deque()
    for i, line in enumerate(lines):
        while marks and last[marks[0]] < i:  # chỉ xét mốc đầu: lọc cả hàng ở mỗi dòng thì tốn theo bình phương
            marks.popleft()
        if not marks:
            out.append(line)
            marks.extend(m[2] for m in HEREDOC_RE.finditer(line) if last.get(m[2], -1) > i)
        elif line.strip() == marks[0]:
            marks.popleft()
    return "\n".join(out)


def sentences(text: str) -> list[list[str]]:
    """Các câu lệnh của `text`, mỗi câu là các từ, bỏ phép gán đứng trước, đích và số của chuyển hướng (`2>/dev/null`). Nháy
    không đóng thì dừng ở chỗ đọc được."""
    lexer = shlex.shlex(text, posix=True, punctuation_chars=PUNCTUATION)
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    out: list[list[str]] = [[]]
    target = False
    try:
        for word in lexer:
            if word and set(word) <= set(PUNCTUATION):
                target = word.endswith(REDIRECTS)
                if not target or set(word) & set("();\n"):
                    out.append([])
                elif out[-1] and out[-1][-1].isdigit():
                    out[-1].pop()
            elif target:
                target = False
            elif out[-1] or not ASSIGN_RE.match(word):
                out[-1].append(word)
    except ValueError:
        pass
    return [words for words in out if words]


def label(name: str, args: list[str]) -> str:
    """Chữ được ghi cho một lệnh: chương trình và lệnh con trong danh sách."""
    known = SUBCOMMANDS.get(name)
    if known is None:
        return name if name in PROGRAMS | SETUP else OTHER
    sub = next((word.rsplit("/", 1)[-1] for word in operands(name, args)[:1]), "")
    return f"{name} {sub if sub in known else OTHER}" if sub else name


def script(name: str, args: list[str]) -> str:
    """Lệnh viết trong đối số của `eval`, `bash -c`, `pwsh -Command`; không có → rỗng."""
    if name == "eval":
        return " ".join(args)
    if name in PWSH:
        return " ".join(args[next((i + 1 for i, w in enumerate(args) if w.lower() in ("-c", "-command")), len(args)) :])
    rest = operands(name, args) if name in SHELLS else []
    flags = args[: len(args) - len(rest)]
    return rest[0] if rest and any(re.fullmatch(r"-[a-z]*c", w) for w in flags) else ""


def wrapped(name: str, args: list[str]) -> list[str]:
    """Các từ của lệnh mà `name` chạy hộ; `name` không bọc lệnh, hay chỉ hỏi (`command -v git`) → rỗng."""
    if name not in WRAPPERS or args[:1] in (["-v"], ["-V"]) and name == "command":
        return []
    return operands(name, args)[LEADING.get(name, 0) :]


def sentence_families(words: list[str], powershell: bool, depth: int) -> list[str]:
    """Họ của một câu: chương trình, rồi lệnh mà nó bọc hay chạy từ chuỗi."""
    found: list[str] = []
    while words:
        if words[0] in KEYWORDS or ASSIGN_RE.match(words[0]):
            words = words[1:]
            continue
        name, args = program(words[0], powershell), words[1:]
        if name in HEADS:
            break
        found.append(label(name, args))
        text = script(name, args)
        if text and depth:
            found += shell_families(text, powershell or name in PWSH, depth - 1)
        words = wrapped(name, args)
    return found


def shell_families(text: str, powershell: bool = False, depth: int = MAX_DEPTH) -> list[str]:
    """Họ của mọi câu trong lệnh theo thứ tự xuất hiện, không trùng. Câu chuẩn bị (`cd …`) bị bỏ khi còn câu khác."""
    text = COMMENT_RE.sub("", (text if powershell else without_heredocs(text))[:MAX_CHARS])
    text = CONTINUED[powershell].sub(" ", text)
    if powershell:
        text = text.replace("\\", "/")
    found = dict.fromkeys(f for words in sentences(text) for f in sentence_families(words, powershell, depth))
    return ([f for f in found if f not in SETUP] or list(found) or [OTHER])[:MAX_FAMILIES]


def mcp_family(tool: str) -> str:
    """`mcp <động từ>`: động từ trong danh sách đứng đầu tiên ở tên tool, bỏ tên máy chủ."""
    words = re.split(r"[^a-z]+", re.sub(r"(?<=[a-z])(?=[A-Z])", "_", tool.rsplit("__", 1)[-1]).lower())
    return f"mcp {next((w for w in words if w in MCP_VERBS), OTHER)}"


def families(mode: str, tool: str, tool_input: object) -> list[str]:
    """Các họ của một lời gọi theo chế độ guard (`bash`, `edit`, `mcp`)."""
    if mode == "edit":
        return [EDIT]
    if mode == "mcp":
        return [mcp_family(tool)]
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    return shell_families(command, tool.lower() == "powershell") if isinstance(command, str) else [OTHER]


def digest(tool: str, tool_input: object) -> str:
    """Như `xt_denials.digest` (test so hai bên): 16 ký tự hex của SHA-256 trên tên tool và đầu vào."""
    try:
        raw = json.dumps([tool, tool_input], sort_keys=True, ensure_ascii=False, default=str)
    except (ValueError, RecursionError):
        raw = repr(tool)
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:16]


def line(row: dict[str, Any], payload: object) -> str:
    """Dòng JSON của nhật ký: `row` mà guard dựng, thêm `families` và `digest` của lời gọi trong `payload`. Không có
    `tool_input` (`xt_adapter.py` bản cũ chỉ truyền phiên) thì băm rỗng, kẻo mọi lời gọi như nhau."""
    call = payload if isinstance(payload, dict) else {}
    name, given = call.get("tool_name"), call.get("tool_input")
    tool = name[:120] if isinstance(name, str) and name else "?"
    mark = "" if given is None else digest(tool, given)
    return json.dumps({**row, "families": families(str(row["mode"]), tool, given), "digest": mark})
