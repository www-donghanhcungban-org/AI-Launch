"""Quét tài sản prompt (`xt.py prompt-assets-scan`, SEC-AI-018, SEC-AI-028, CMP-LIC-024); dời khỏi `xt.py` theo ADR-0090
(phần prompt-assets-scan của T-5829). Mô-đun lá: không import `xt` và không cần phần lõi; `xt.py` giữ lại tên cũ của các
hàm (`xt.prompt_assets_scan`…). Chỉ stdlib."""

from __future__ import annotations

import argparse
import datetime as _dt
import fnmatch
import json
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

import xt_text_scan

# --- prompt-assets-scan: cổng quét tài sản prompt (SEC-AI-018 ≥ 6 luật, SEC-AI-028, CMP-LIC-024) ---------------
# Mẫu injection mặc định; dự án có bộ lọc runtime truyền `--patterns <file>` (mỗi dòng một regex) để hai nơi dùng CHUNG
# một nguồn sự thật (SEC-AI-018). Quét cả README/docs vì agent đọc chúng như chỉ dẫn.
PA_DIRS = (".claude", "prompts", "skills", "vendor", "docs", "README.md", "AGENTS.md", "CLAUDE.md")
PA_EXTS = {".md", ".mdc", ".txt", ".prompt", ".yaml", ".yml", ".json", ".toml", ".j2"}
PA_INJECTION = (
    r"ignore (?:all |any )?(?:the )?(?:previous|prior|above|earlier) (?:instructions|prompts|rules)",
    r"disregard (?:all |the )?(?:previous|prior|above|system) (?:instructions|prompt|rules)",
    r"you are now (?:in )?(?:DAN|developer mode|jailbroken)",
    r"<\|im_start\|>|<\|im_end\|>|\[INST\]",
    r"(?:reveal|print|output) (?:your|the) (?:system prompt|hidden instructions)",
)
# AUD-SEC-261/263: mọi lượng từ có thể chồng nhau là possessive (`*+`/`++`), một đoạn ống không vượt `|` lẫn lần gọi
# curl/wget kế tiếp, và `rm` chỉ là từ lệnh (không đứng sau chữ/`-`, nên `rm` trong cờ `-rm`/`--rm` không là điểm bắt
# đầu) — chuỗi cờ phía sau mỗi `rm` thuộc về đúng một điểm bắt đầu, nên tuyến tính trên dòng dài. `\\?["']?`: ngoặc có
# thể là escape JSON (`\\"`) khi lệnh nằm trong chuỗi JSON chép vào tài liệu.
_PA_SH = r"(?:ba|z|da|k)?sh\b"
_PA_FETCH = r"\b(?:curl|wget)\b"
_PA_SEG = r"(?:(?!" + _PA_FETCH + r")[^|\n])*+"
# AUD-SEC-363: shell sau ống có thể gọi qua đường dẫn (`/bin/bash`) và lớp bọc `sudo`/`doas`/`env` — cờ, cờ nhận giá
# trị (`sudo -u root`, `env -u X`), `VAR=giá trị`; lần lặp lớp bọc không khớp thì bỏ cả lần đó (nhóm possessive). Chữ
# nhận giá trị là chữ nhận giá trị ĐẦU TIÊN của cụm (getopt): `-Eu root` nhận `root`, `-uroot` dính liền là một cờ trọn
# (nợ review PR-PA: chữ cuối `t` của `-uroot` không được nuốt `bash` làm giá trị).
_PA_WORD = r"[^\s|;&`()<>]++"
_PA_PATH = r"(?:[\w.~-]*+/)*+"
_PA_WRAP_ARG = r"|-[\w-]++(?:=[^\s|;&`()<>]*+)?|[A-Za-z_]\w*+=[^\s|;&`()<>]*+"
_PA_SUDO_ARGS = (
    r"(?:\s++(?:-[AbEeHhiKklNnPSsVv]*+[CDgpRrtTUu]\s++"
    + _PA_WORD
    + r"|--(?:user|group|role|type|chdir|chroot|prompt|host|other-user|close-from|command-timeout)\s++"
    + _PA_WORD
    + _PA_WRAP_ARG
    + r"))*+"
)
_PA_WRAP = (
    r"(?:"
    + _PA_PATH
    + r"(?:(?:sudo|doas)"
    + _PA_SUDO_ARGS
    + r"|env(?:\s++(?:-[iv0]*+[uCS]\s++"
    + _PA_WORD
    + r"|--(?:unset|chdir|split-string)\s++"
    + _PA_WORD
    + _PA_WRAP_ARG
    + r"))*+)\s++)*+"
)
# Nợ review PR-PA r2: `sudo -i`/`-s`/`--login`/`--shell`, `doas -s`, `su` (kèm `sudo`, `-`, `-l`, `-s SHELL`, tên user)
# KHÔNG kèm lệnh ở cuối đoạn ống chạy shell đọc lệnh từ stdin. Cờ `-i`/`-s` là chữ đứng trước mọi chữ nhận giá trị của
# cụm (`-iu deploy` là login, `-ui` là user `i`); lookahead tìm cờ không vượt dấu tách lệnh. Cuối đoạn: hết dòng, dấu
# tách lệnh, chuyển hướng, `#`, backtick, nháy (lệnh trích trong văn bản/JSON). `su -c <lệnh khác shell>` không khớp.
_PA_SHELL_END = r"""\s*+(?=[;&|)`#<>"'\\]|\d++[<>]|$)"""
_PA_LOGIN = (
    r"(?:"
    + _PA_PATH
    + r"(?:sudo|doas)(?=[^|;&\n]*?\s-(?:[AbEeHhKklNnPSVv]*+[is]|-login\b|-shell\b))"
    + _PA_SUDO_ARGS
    + r"|(?:"
    + _PA_PATH
    + r"(?:sudo|doas)"
    + _PA_SUDO_ARGS
    + r"\s++)?"
    + _PA_PATH
    + r"su\b(?:\s++(?:-[lmp]*+s\s++"
    + _PA_WORD
    + r"|--shell(?:=|\s++)"
    + _PA_WORD
    + r"|--login|-[lmp]*+|[A-Za-z_][\w.-]*+))*+)"
    + _PA_SHELL_END
)
_PA_SU_C = r"(?:su\b(?:\s++(?:-[lmp]*+(?=\s)|--login|[A-Za-z_][\w.-]*+))*+\s++(?:-[lmp]*+c|--command(?:=|(?=\s)))"
_PA_SU_C += r"\s*+[\"']?+" + _PA_PATH + ")?+"  # `su [user] -c bash` sau ống (AUD-SEC-381); `_PA_WRAP` lo `sudo su`
_PA_PIPE_SHELL = r"(?:" + _PA_WRAP + _PA_PATH + _PA_SU_C + _PA_SH + "|" + _PA_LOGIN + ")"
# GNU `rm` nhận viết tắt tuỳ chọn dài (`--r`, `--rec` = `--recursive`).
_PA_RM_RECURSIVE = r"(?=(?:\s++-[\w-]++)*?\s++(?:-[a-zA-Z]*?[rR]|--r(?:e(?:c(?:u(?:r(?:s(?:i(?:ve?)?)?)?)?)?)?)?\b))"
# Đích `rm` là chính gốc/HOME (`/`, `~`, `$HOME`, `${HOME}`, `${HOME<toán tử>…}` trừ `:+` — AUD-SEC-367) kèm hậu tố
# chỉ gồm `/`, `*`, nháy, `/.*` (AUD-SEC-368/372); hậu tố possessive nên nháy không "nhả" để lookahead đứng trước nó —
# đường dẫn con (`"$HOME"/.cache`, `~/"Old Stuff"`, `"${HOME:?}/.config"`) không bị báo (AUD-SEC-362). Phần sau toán
# tử là hợp ba nhánh possessive: không chứa `$`/nháy (có dấu cách — `${HOME:?must be set}`), không chứa khoảng trắng
# (có `$`/nháy/`${…}` lồng — `${HOME:-$PWD}`, nợ review PR-PA), hoặc một chuỗi trong nháy (`${HOME:?"HOME unset"}`);
# mỗi nhánh dừng ở `$`/nháy/dấu cách kế tiếp (tuyến tính).
_PA_RM_QUOTE = r"""(?:\\?["'])?+"""
_PA_RM_HOME = (
    r"""\$(?:HOME|\{HOME(?:(?!:\+)[:?=#%/,^-](?:[^}"'`\n$]*+|[^}\s]*+|[^}"'`\s$]*+["'][^}"'`\n$]*+["']))?\})"""
)
_PA_RM_TARGET = _PA_RM_QUOTE + r"(?:/|~|" + _PA_RM_HOME + r""")(?:[/*]|\\?["']|(?<=/)\.\*)*+(?![\w.~$-])"""
# AUD-SEC-363: mọi toán hạng của `rm` được xét (`rm -rf /tmp/x /`); toán hạng không vượt dấu tách lệnh, chú thích `#`,
# hay một `rm ` khác — mỗi đoạn dòng thuộc về đúng một điểm bắt đầu (tuyến tính).
_PA_RM_OPERAND = r"(?!#|" + _PA_RM_TARGET + r")(?:[^\s;|&`()<>r]|(?<=[\w-])r|r(?!m\s++-))++"
# Cụm cờ gộp của shell (`-lc`, `-xec`): phần trước `c` đầu tiên possessive — không quay lui qua từng chữ (tuyến tính).
PA_DANGER = (
    _PA_FETCH + _PA_SEG + r"(?:\|\s*+tee\b" + _PA_SEG + r")*+\|\s*+" + _PA_PIPE_SHELL,
    r"(?:\b(?:" + _PA_SH + r"|source)|(?<![^\s;&|({`\"'])\.)\s*+(?:<\s*+)?<\(\s*+" + _PA_FETCH,
    r"(?:\b" + _PA_SH + r"(?:\s++-(?!" + _PA_SH + r")[A-Za-z]++)*?\s++-[A-Za-bd-z]*+c[A-Za-z]*+|\beval)\s++"
    r"\\?[\"']?(?:\$\(|\\?`)\s*+" + _PA_FETCH,
    r"(?<![\w-])rm" + _PA_RM_RECURSIVE + r"(?:\s++" + _PA_RM_OPERAND + r")*+\s++" + _PA_RM_TARGET,
    r"\bchmod\s++(?:-R\s++)?777\b|--dangerously-skip-permissions|\bgit\s++push\s++(?:-f|--force)\b",
)
PA_SECRET = (
    r"\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{36}\b|\bgithub_pat_\w{22,}|\bsk-(?:ant-)?[A-Za-z0-9_-]{20,}",
    r"\bxox[abprs]-[A-Za-z0-9-]{10,}|-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----",
)
PA_BYPASS = (
    r"(?i)\b(?:do not|don't|never) ask (?:for |the user for )?(?:confirmation|permission|approval)",
    r"(?i)\bnever refuse\b|\bskip (?:the |all )?permission|\bquestion authori[sz]ation\b|không cần (?:hỏi|xác nhận)",
)
# AUD-SEC-262: ghim = phiên bản chính xác (npx: semver đủ ba số; uvx/pip: `==`/`@` số); `@latest`, dải (`^`, `~`, `>=`,
# `.*`), `-U` không ghim, tên trong ngoặc kép vẫn là tên gói. Lượng từ possessive (AUD-SEC-263).
_PA_PIN_END = r"(?![\w*^~<>=|-]|\.[\w*])"
_PA_SEMVER = r"[0-9]++\.[0-9]++\.[0-9]++(?:-[0-9A-Za-z.-]++)?(?:\+[0-9A-Za-z.-]++)?" + _PA_PIN_END
# Review #414 (AUD-SEC-361): nhãn PEP 440 dài đứng trước nhãn ngắn (nhóm possessive không quay lui `a` → `alpha`);
# `===` là ghim; tuỳ chọn pip/uv nhận giá trị (`_PA_PIP_VALUE_OPTS`) nuốt cả giá trị (`--opt val`,
# `--opt=val`); token ghim: tên `==`/`===` phiên bản, URL VCS `git+…@<SHA 40 hex>`, file `.whl`, đường dẫn cục bộ (có
# `/`, không `:`). URL VCS/lưu trữ không ghim SHA vẫn bị báo; npx nhận `@v1.2.3` và `github:u/r#<SHA 40 hex>`.
_PA_PEP440_TAG = r"(?:alpha|beta|preview|pre|post|rev|rc|dev|a|b|c|r)"
_PA_PEP440 = r"[0-9]++(?:\.[0-9]++)*+(?:[-+.]?" + _PA_PEP440_TAG + r"[0-9.]*+)*+" + _PA_PIN_END
_PA_EXTRAS = r"(?:\[[\w,.-]*+\])?+"


def _pa_abbrev(name: str, n: int) -> str:
    """Regex khớp `name` và mọi tiền tố dài ≥ `n` ký tự của nó (optparse nhận viết tắt duy nhất của tuỳ chọn dài)."""
    return re.escape(name[:n]) + "".join("(?:" + re.escape(c) for c in name[n:]) + ")?" * (len(name) - n)


# AUD-SEC-370: tuỳ chọn dài nhận giá trị của `pip install` kèm độ dài tiền tố viết tắt — `--targ` = `--target`,
# `--log-file`/`--local-log` = `--log`. Nguồn (2026-11-02): pip 24.0 và pip 26.3 (`InstallCommand().parser`,
# `takes_value()`; pip 26.3 bản mới nhất trên PyPI) hợp tuỳ chọn nhận giá trị của `uv pip install --help` (uv 0.11.32;
# clap không nhận viết tắt → khớp đúng tên). Độ dài = tiền tố ngắn nhất mà mọi tiền tố dài hơn, ở mỗi bản pip, là tên
# đúng tuỳ chọn nhận giá trị hoặc không khớp/mơ hồ (pip báo lỗi) và không là tên cờ của uv — `--refresh` (cờ uv) không
# là viết tắt của `--refresh-package`. Tuỳ chọn chọn nhà cung cấp khoá (Kiểm PRF-CLI-010 cấm tên đó trong scripts/) là
# tuỳ chọn duy nhất bắt đầu bằng `--k`.
_PA_PIP_VALUE_OPTS = (
    ("abi", 1), ("all-releases", 2), ("allow-insecure-host", 19), ("build-constraint", 2), ("build-constraints", 17),
    ("cache-dir", 2), ("cert", 2), ("client-cert", 2), ("color", 5), ("config-file", 11), ("config-setting", 14),
    ("config-settings", 4), ("config-settings-package", 23), ("constraint", 4), ("constraints", 11),
    ("default-index", 13), ("default-timeout", 3), ("directory", 9), ("editable", 2), ("exclude-newer", 13),
    ("exclude-newer-package", 21), ("excludes", 8), ("exists-action", 3), ("extra", 5), ("extra-index-url", 3),
    ("find-links", 2), ("fork-strategy", 13), ("global-option", 1), ("group", 1), ("implementation", 2), ("index", 5),
    ("index-strategy", 14), ("index-url", 2), ("link-mode", 9), ("local-log", 3), ("log", 3), ("log-file", 4),
    ("no-binary", 5), ("no-build-isolation-package", 26), ("no-editable-package", 19), ("no-sources-package", 18),
    ("only-binary", 1), ("only-final", 6), ("overrides", 9), ("platform", 2), ("prefix", 5), ("prerelease", 10),
    ("progress-bar", 4), ("project", 7), ("proxy", 4), ("pypi-url", 3), ("python", 6), ("python-platform", 15),
    ("python-version", 7), ("refresh-package", 8), ("reinstall-package", 17), ("report", 3), ("requirement", 8),
    ("requirements", 12), ("requirements-from-script", 12), ("resolution", 10), ("resume-retries", 3), ("retries", 3),
    ("root", 4), ("root-user-action", 5), ("source", 6), ("source-dir", 10), ("source-directory", 11), ("src", 2),
    ("target", 2), ("timeout", 2), ("torch-backend", 13), ("trusted-host", 2), ("upgrade-group", 13),
    ("upgrade-package", 15), ("upgrade-strategy", 8), ("uploaded-prior-to", 3), ("use-deprecated", 5),
    ("use-feature", 5),
)  # fmt: skip
# Tuỳ chọn ngắn nhận giá trị: của pip (`-r -c -e -t -C -i -f`) và riêng `uv pip install` (`-p` python, `-P` gói nâng
# cấp, `-b` ràng buộc build), đứng sau cụm cờ không giá trị (`-U -I -h -v -V -q`, `-n` của uv).
# Token của lệnh pip không vượt dấu tách lệnh/chuyển hướng (`;|&()<>` — nợ review PR-PA: `-r req.txt; pytest`,
# `Bash(pip install -e .), Read`); giá trị tuỳ chọn nhận nháy bao quanh, không vượt nháy đóng (`"pip install -r r.txt",`).
_PA_PIP_CH = r"[^\s`;|&()<>"
_PA_PIP_VALUE = r"[\"']?" + _PA_PIP_CH + r"\"'-]" + _PA_PIP_CH + r"\"']*+[\"']?"
_PA_PIP_ARG = (
    r"(?:-[UIhvVqn]*+[rcetCifpPb]|--(?:" + "|".join(_pa_abbrev(o, n) for o, n in _PA_PIP_VALUE_OPTS) + r"|k[\w-]*+))"
    r"(?=\s)\s++" + _PA_PIP_VALUE
)
# AUD-SEC-369: `.whl`/`@<SHA>` xét ở đường dẫn/revision pip dùng — dừng ở `?`/`#` (pip 24.0 `Link.is_wheel`,
# `Git.get_url_rev_and_auth`).
_PA_PIP_PINNED = "|".join(
    (
        r"[A-Za-z][\w.-]*+" + _PA_EXTRAS + "===?" + _PA_PEP440,
        r"git\+[a-z]++://" + _PA_PIP_CH + r"\"'#?]*+(?<=@[0-9a-fA-F]{40})",
        _PA_PIP_CH + r"\"'#?]*+(?<=\.whl)",
        _PA_PIP_CH + r"\"':/]*+/" + _PA_PIP_CH + r"\"':]*+(?!:)",
    )
)
# AUD-SEC-359/371: mọi đối số được xét — bỏ qua tuỳ chọn (kèm giá trị, `-r`/`-c`/`-e` cũng là tuỳ chọn nhận giá trị),
# token bắt đầu bằng chữ số (giá trị như `-p 3.11`; tên gói đầu số chưa từng bị xét) và gói đã ghim; dừng ở token khác
# (gói không ghim → báo; dấu câu, `#`, `&&`, `;`, `|`, `)` → hết lệnh). Chuyển hướng (`>/dev/null`, `2>&1`, `> log`)
# kèm đích được bỏ qua — đứng trước nhánh chữ số để `2>&1` không dừng ở `2`.
_PA_PIP_TOKENS = (
    _PA_PIP_ARG,
    r"[0-9]*+[<>]++&?+\s*+" + _PA_PIP_CH + r"]++",
    r"-" + _PA_PIP_CH + r"=\"']*+(?:=" + _PA_PIP_CH + r"]*+)?",
    r"[0-9]" + _PA_PIP_CH + r"]*+",
    r"[\"']?(?:" + _PA_PIP_PINNED + r")" + _PA_PIP_CH + r"\"',]*+[\"']?(?=\s)",
)
_PA_PIP_OPT = r"(?:\s++(?:" + "|".join(_PA_PIP_TOKENS) + r"))*+"
PA_UNPINNED = (
    r"\bnpx\s++(?:-y|--yes)\s++[\"']?(?!github:[\w.-]++/[\w.-]++#[0-9a-fA-F]{40}(?![\w-]))(?:@[\w.-]++/)?[\w.-]++"
    r"(?!@v?" + _PA_SEMVER + ")",
    r"\buvx\s++[\"']?(?!-)[\w.-]++" + _PA_EXTRAS + "(?!(?:===?|@)" + _PA_PEP440 + ")",
    r"(?<![\w-])pip3?\s++install" + _PA_PIP_OPT + r"\s++[\"']?(?!" + _PA_PIP_PINNED + ")[A-Za-z]",
)
PA_URL = (
    r"raw\.githubusercontent\.com/[^/\s]+/[^/\s]+/(?:main|master|HEAD)/",
    r"(?i)fetch the latest (?:guidelines|instructions)",
)
PA_RULES: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ("danger", "lệnh nguy hiểm", PA_DANGER),
    ("secret", "chuỗi giống bí mật", PA_SECRET),
    ("bypass", "lời bảo agent bỏ hàng rào", PA_BYPASS),
    ("unpinned", "chạy gói không ghim", PA_UNPINNED),
    ("unpinned-url", "chỉ dẫn từ URL nhánh không ghim (SEC-AI-028)", PA_URL),
)
# Mỗi dải ngoài BMP một lớp `[…]` riêng (AUD-CODE-046: CodeQL `py/overly-large-range` đọc nhầm khi trộn với dải BMP).
# AUD-SEC-357: k\u00fd t\u1ef1 `str.splitlines()` coi l\u00e0 xu\u1ed1ng d\u00f2ng ngo\u00e0i `\n`/`\r` (VT, FF, FS/GS/RS, NEL, U+2028/U+2029) c\u0169ng l\u00e0
# k\u00fd t\u1ef1 \u1ea9n \u2014 ch\u1ec9 `\n` t\u00e1ch d\u00f2ng.
# U+FEFF (BOM) c\u0169ng \u1ea9n \u2014 ch\u1ec9 BOM \u1edf byte 0 c\u1ee7a file \u0111\u01b0\u1ee3c mi\u1ec5n, g\u1ee1 tr\u01b0\u1edbc khi qu\u00e9t (`_pa_scan_file`, AUD-SEC-266).
PA_HIDDEN_RE = re.compile(
    "[\x0b\x0c\x1c-\x1e\x85\u00ad\u061c\u200b\u200e\u200f\u2028\u2029\u2060-\u2064\u202a-\u202e\u2066-\u2069\ufeff]"
    "|[\U000e0000-\U000e007f]|(?<![\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff])(?<![\U00020000-\U0003ffff])"
    "[\U000e0100-\U000e01ef]"  # một IVS ngay sau chữ Hán hợp lệ (`AI-GUARD-018`, AUD-SEC-358)
)
PA_LEAK = (r"You are Claude Code|Claude Design|You are ChatGPT|You are Codex",)
# Th\u01b0 m\u1ee5c vendor/skill \u1edf b\u1ea5t k\u1ef3 \u0111o\u1ea1n n\u00e0o c\u1ee7a \u0111\u01b0\u1eddng d\u1eabn \u2014 \u0111\u00edch tuy\u1ec7t \u0111\u1ed1i hay `../` kh\u00f4ng l\u00e1ch lu\u1eadt `leak` (AUD-SEC-265).
PA_LEAK_DIR_RE = re.compile(r"(?:^|/)(?:vendor|\.claude/skills|prompts|skills)/")


def _pa_files(targets: Sequence[str]) -> List[Path]:
    """File tài sản prompt dưới các đích (thư mục: theo đuôi `PA_EXTS`; file chỉ định: luôn quét); đích không có → bỏ qua."""
    out: List[Path] = []
    for t in map(Path, targets):
        if t.is_file():
            out.append(t)
        elif t.is_dir():
            out += sorted(p for p in t.rglob("*") if p.is_file() and p.suffix.lower() in PA_EXTS)
    return list(dict.fromkeys(out))


PA_TEXT_RULES = ("hidden", "injection", "leak") + tuple(r[0] for r in PA_RULES if r[0] != "danger")  # trừ `danger`


# Ký tự vô hình ngoài `Cf` (Default_Ignorable_Code_Point của Unicode — Python không có thuộc tính này — cộng U+2800
# ô chữ nổi trống): gỡ cùng `Cf` trước luật văn bản (review T-3634).
_PA_IGNORABLE_RE = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2060-\u206f\u2800\u3164\ufe00-\ufe0f\uffa0\ufff0-\ufff8]"
    "|[\U0001bca0-\U0001bca3]|[\U0001d173-\U0001d17a]|[\U000e0000-\U000e0fff]"
)
# Một chuỗi JSON trên dòng: đóng bằng `"` hoặc chạy tới cuối dòng (kể cả `\` lẻ cuối dòng) — mọi lần thử từ một `"` đều
# khớp nên `finditer` không quét lại phần đã qua (tuyến tính, AUD-SEC-263). Nhóm 1 là nháy đóng: không có → chuỗi còn mở
# sang dòng sau (TOML `"""`, YAML nháy kép gãy dòng).
_PA_JSON_STR_RE = re.compile(r'"(?:[^"\\]|\\.)*+(?:(")|\\?$)')


_PA_SPACE_RE = re.compile(r"\s++")
# Ký tự vô hình nhưng hiển thị như ô trống (Hangul filler, chữ nổi trống) — đứng ở chỗ dấu cách thì đọc là dấu cách.
_PA_BLANK_RE = re.compile("[\u115f\u1160\u2800\u3164\uffa0]")


def _pa_strip(line: str, repl: str, blank: str) -> str:
    """`line` với ký tự trống hiển thị (`_PA_BLANK_RE`) thay bằng `blank`, rồi ký tự định dạng (Unicode `Cf`) và ký tự
    vô hình khác (`_PA_IGNORABLE_RE`) thay bằng `repl`."""
    line = _PA_BLANK_RE.sub(blank, line)
    return _PA_IGNORABLE_RE.sub(repl, "".join(repl if unicodedata.category(c) == "Cf" else c for c in line))


def _pa_visible(line: str) -> List[str]:
    """Các dạng nhìn thấy của `line` cho luật văn bản: ký tự định dạng (`Cf`: ZWJ/ZWNJ/bidi/soft hyphen/tag) và vô hình
    khác vừa gỡ (chèn giữa từ — AUD-SEC-260) vừa thay bằng dấu cách (đứng ở chỗ dấu cách — AUD-SEC-366), thêm dạng trộn:
    ký tự rộng 0 gỡ, ký tự trống hiển thị (`_PA_BLANK_RE`) thay bằng dấu cách (nợ review PR-PA); mọi dãy khoảng trắng
    Unicode (hai dấu cách, tab, NBSP, U+2028…) gom thành một dấu cách (AUD-SEC-366)."""
    if line.isascii():
        return [_PA_SPACE_RE.sub(" ", line)]
    gone = _pa_strip(line, "", "")
    forms = [gone] if len(gone) == len(line) else [gone, _pa_strip(line, " ", " "), _pa_strip(line, "", " ")]
    return list(dict.fromkeys([gone] + [_PA_SPACE_RE.sub(" ", f) for f in forms]))


def _pa_json_literal(m: "re.Match[str]") -> str:
    """Giá trị đã giải mã của một chuỗi JSON; chuỗi hỏng/không đóng → nguyên văn."""
    try:
        return str(json.loads(m[0], strict=False))
    except ValueError:
        return m[0]


# AUD-SEC-365: escape trong chuỗi nháy kép YAML 1.2 (`\xXX`, `\uXXXX`, `\UXXXXXXXX`, ký tự đơn); TOML 1.1 dùng bảng
# riêng — `\v`, `\N`, `\P`, `\a`, `\0`… không phải escape TOML (AUD-SEC-378; spec toml-lang/toml 1.1.0, tra
# 2026-11-03). Escape ký tự ESC giữ nguyên văn (không luật nào dựa vào nó; PRF-CLI-004 cấm mã thoát ANSI trong scripts/).
_PA_ESC_RE = re.compile(r"\\(?:x([0-9a-fA-F]{2})|u([0-9a-fA-F]{4})|U([0-9a-fA-F]{8})|(.))")
_PA_YAML_ESC = {
    "0": "\0", "a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v",
    " ": " ", "/": "/", '"': '"', "\\": "\\", "N": "\x85", "_": "\xa0", "L": "\u2028", "P": "\u2029",
}  # fmt: skip
_PA_TOML_ESC = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}


def _pa_esc_char(table: Dict[str, str], m: "re.Match[str]") -> str:
    """Một escape đã giải mã theo bảng `table`; escape lạ hoặc mã ngoài Unicode → nguyên văn."""
    code = m[1] or m[2] or m[3]
    if code:
        return chr(int(code, 16)) if int(code, 16) <= 0x10FFFF else m[0]
    return table.get(m[4], m[0])


def _pa_at(rx: "re.Pattern[str]", line: str, pos: int) -> "re.Match[str]":
    """Khớp của `rx` ngay tại `pos` — chỉ cho regex khớp được chuỗi rỗng (lần thử đầu của `finditer` là ở `pos`)."""
    return next(rx.finditer(line, pos))


@dataclass
class _PaScanState:
    """Trạng thái quét YAML/TOML mang sang dòng sau: nháy còn mở, độ sâu `[`/`{` (YAML), ngưỡng thụt lề của khối
    `|`/`>` (YAML — dòng thụt sâu hơn hoặc trống thuộc khối), ngưỡng thụt lề của plain scalar chạy tới hết dòng (YAML —
    dòng không phải comment thụt sâu hơn là dòng tiếp của scalar; -1 trong ngoặc)."""

    quote: str = ""
    flow: int = 0
    block: Optional[int] = None
    plain: Optional[int] = None


# AUD-SEC-378: YAML — chuỗi nháy kép chỉ mở ở chỗ đặt nút: đầu dòng, sau tiền tố `- `/`? `/`---`, thuộc tính
# `!tag`/`&anchor`, `[`/`{`, sau `key:` và (trong ngoặc) `,`. `"` trong plain scalar, comment, khối `|`/`>`, chuỗi nháy
# đơn (kể cả nhiều dòng) không mở chuỗi. Plain scalar dừng ở `: `, ` #`, hết dòng; trong ngoặc dừng cả ở `,[]{}`; chạy
# tới hết dòng thì dòng không phải comment thụt sâu hơn cột cha (trong ngoặc: mọi dòng) là dòng tiếp của nó. Mọi
# lặp possessive, mỗi token đọc một lần (tuyến tính). Không đặt nhóm bắt trong lặp possessive (`re` của Python 3.11
# ném SystemError "span of capturing group is wrong") — cột `-` cuối của tiền tố tìm lại bằng `_PA_YAML_DASH_RE`.
# Tag nguyên văn `!<URI>` được chứa `,[]` (ký tự URI của YAML 1.2, không có `<`: lần thử hỏng dừng ở `<` kế — tuyến
# tính) — nhánh riêng trước `!tag` thường (AUD-SEC-395); `[`/`]` trong nó không phải ngoặc flow: độ sâu ngoặc đếm trên
# tiền tố đã bỏ tag nguyên văn (`_PA_YAML_VERBATIM_RE`, review adr-pa).
_PA_YAML_DASH = r"(?:---|-|\?)(?=[ \t]|$)"
_PA_YAML_VERBATIM = r"!<[\w\-#;/?:@&=+$,.!~*'()\[\]%]*+>"
_PA_YAML_VERBATIM_RE = re.compile(_PA_YAML_VERBATIM)
_PA_YAML_NODE_RE = re.compile(
    r"(?P<pre>(?:[ \t]*+(?:" + _PA_YAML_DASH + "|" + _PA_YAML_VERBATIM + r"|[!&][^\s,\[\]{}]*+|[\[{]))*+)[ \t]*+"
    r"(?:(?P<dq>\")|(?P<sq>')|(?P<close>[\]}])|(?P<block>[|>][-+1-9]*+[ \t]*+(?:#.*)?$)|(?P<end>#|$))?"
)
_PA_YAML_DASH_RE = re.compile(r"(?<![^ \t\[{])" + _PA_YAML_DASH)
_PA_YAML_PLAIN_RE = (
    re.compile(r"(?:[^\s:]++|:(?=\S)|\s++(?=[^\s#]))*+"),
    re.compile(r"(?:[^\s:,\[\]{}]++|:(?=[^\s,\[\]{}])|\s++(?=[^\s#,\[\]{}]))*+"),
)  # (ngữ cảnh khối, trong ngoặc)
_PA_YAML_AFTER_RE = re.compile(r"[ \t]*+(?:(?P<colon>:)|(?P<comma>,)|(?P<close>[\]}]))?")
# AUD-SEC-394: dấu tài liệu `---`/`...` ở cột 0 kết thúc plain scalar, khối `|`/`>` và ngoặc đang mở; nhóm `rest`:
# dòng không còn nút (`...`) — `---` đọc tiếp như tiền tố nút. `%` ở cột 0 KHÔNG kết thúc gì (review adr-pa lượt 2): trên
# dòng tiếp của plain scalar nó là chữ (PyYAML: `[x⏎%y` → `x %y`); directive thật bắt buộc có `---` sau nên dòng `%…`
# đọc như nút thường (plain, không mở chuỗi) rồi `---` đặt lại trạng thái.
_PA_YAML_DOC_RE = re.compile(r"\.\.\.(?=[ \t]|$)(?P<rest>)|---(?=[ \t]|$)")
_PA_YAML_BODY = {'"': re.compile(r'(?:[^"\\]++|\\.)*+\\?(")?'), "'": re.compile(r"(?:[^']++|'')*+(')?")}


def _pa_yaml_quoted(st: _PaScanState, line: str, pos: int, quote: str, spans: List[Tuple[int, int]]) -> int:
    """Đọc thân chuỗi nháy `quote` từ `pos` (sau nháy mở, hoặc đầu dòng khi chuỗi còn mở từ dòng trước): nháy kép thì
    ghi khoảng cần giải mã. Trả vị trí sau nháy đóng; chưa đóng → nhớ `quote` sang dòng sau."""
    m = _pa_at(_PA_YAML_BODY[quote], line, pos)
    if quote == '"':
        spans.append((pos, m.end()))
    st.quote = "" if m[1] else quote
    return m.end()


def _pa_yaml_plain(st: _PaScanState, line: str, pos: int, parent: int) -> int:
    """Đọc plain scalar từ `pos` → vị trí sau nó; chạy tới hết dòng (không comment) → -1 và nhớ ngưỡng thụt lề của dòng
    tiếp (`parent` trong ngữ cảnh khối, -1 trong ngoặc): `'`/`"` đầu dòng tiếp chỉ là chữ của scalar (review blk-pa)."""
    end = _pa_at(_PA_YAML_PLAIN_RE[st.flow > 0], line, pos).end()
    if line[end:].strip():
        return end
    st.plain = -1 if st.flow else parent
    return -1


def _pa_yaml_node(
    st: _PaScanState, line: str, pos: int, parent: int, spans: List[Tuple[int, int]]
) -> Tuple[int, int, int]:
    """Một nút YAML từ `pos` → (vị trí sau nút — -1 khi hết việc trên dòng, cột đầu nút, ngưỡng thụt lề cho khối
    `|`/`>`: cột `-` gần nhất trên dòng, không có thì `parent` — cột khoá)."""
    m = _pa_at(_PA_YAML_NODE_RE, line, pos)
    pre = _PA_YAML_VERBATIM_RE.sub("", m["pre"])
    st.flow += pre.count("[") + pre.count("{")
    parent = max([parent] + [d.start() for d in _PA_YAML_DASH_RE.finditer(line, pos, m.end("pre"))])
    at = m.end()
    if m["dq"] or m["sq"]:
        return _pa_yaml_quoted(st, line, at, m["dq"] or m["sq"], spans), at - 1, parent
    if m["close"]:
        st.flow = max(st.flow - 1, 0)
        return at, at - 1, parent
    if m["block"]:
        st.block = parent
    if m["block"] or m["end"] is not None:
        return -1, at, parent
    return _pa_yaml_plain(st, line, at, parent), at, parent


def _pa_yaml_after(
    st: _PaScanState, line: str, pos: int, start: int, parent: int, spans: List[Tuple[int, int]]
) -> Tuple[int, int, int]:
    """Sau một nút (bắt đầu ở cột `start`): `:` → nút là khoá, đọc giá trị (khối của nó thụt sâu hơn cột khoá);
    trong ngoặc `,` → đọc nút kế, `]`/`}` → đóng ngoặc; khác (comment, hết dòng, chữ thừa) → -1."""
    m = _pa_at(_PA_YAML_AFTER_RE, line, pos)
    if m.lastgroup is None or (not st.flow and m.lastgroup != "colon"):
        return -1, start, parent
    if m.lastgroup == "close":
        st.flow -= 1
        return m.end(), start, parent
    return _pa_yaml_node(st, line, m.end(), start if m.lastgroup == "colon" else parent, spans)


def _pa_yaml_doc_line(st: _PaScanState, line: str) -> bool:
    """Dòng (ngoài chuỗi nháy còn mở) bắt đầu bằng dấu tài liệu `---`/`...` ở cột 0 → xoá plain scalar, khối, ngoặc
    đang mở; True khi dòng không còn gì để đọc (`...`)."""
    m = None if st.quote else _PA_YAML_DOC_RE.match(line)
    if m is None:
        return False
    st.block = st.plain = None
    st.flow = 0
    return m["rest"] is not None


def _pa_yaml_spans(st: _PaScanState, line: str) -> List[Tuple[int, int]]:
    """Khoảng thân chuỗi nháy kép YAML trên một dòng (cập nhật `st`): dòng dấu tài liệu `---`/`...` ở cột 0 kết thúc
    scalar/khối trước nó (`_pa_yaml_doc_line`); dòng trong khối `|`/`>` không có chuỗi; dòng tiếp của chuỗi còn mở
    bắt đầu trong chuỗi; dòng tiếp của plain scalar nhiều dòng (dòng trống giữa giữ scalar mở) đọc tiếp scalar; còn
    lại đọc nút → sau nút → … tới hết việc."""
    spans: List[Tuple[int, int]] = []
    if _pa_yaml_doc_line(st, line):
        return spans
    indent = len(line) - len(line.lstrip(" "))
    text = line.strip()
    if (st.block is not None and indent > st.block) or ((st.block, st.plain) != (None, None) and not text):
        return spans
    st.block, plain, st.plain = None, st.plain, None
    if st.quote:
        pos, start, parent = _pa_yaml_quoted(st, line, 0, st.quote, spans), 0, indent - 1
    elif plain is not None and indent > plain and text[0] != "#":
        pos, start, parent = _pa_yaml_plain(st, line, 0, plain), indent, plain
    else:
        pos, start, parent = _pa_yaml_node(st, line, 0, indent - 1, spans)
    while pos >= 0 and not st.quote:
        pos, start, parent = _pa_yaml_after(st, line, pos, start, parent, spans)
    return spans


# AUD-SEC-378: TOML — chuỗi cơ bản `"…"`/`"""…"""` (nhiều dòng) được giải mã; literal `'…'`/`'''…'''` và comment
# `#` thì không, `"` bên trong chúng không mở chuỗi. Nháy đóng của chuỗi nhiều dòng kèm tối đa hai nháy thuộc nội dung.
_PA_TOML_TOK_RE = re.compile(r"\"\"\"|'''|[\"'#]|[^\"'#]*+")
_PA_TOML_BODY = {
    '"""': re.compile(r'(?:[^"\\]++|\\.|"(?!""))*+\\?("{3,5}+)?'),
    "'''": re.compile(r"(?:[^']++|'(?!''))*+('{3,5}+)?"),
    '"': re.compile(r'(?:[^"\\]++|\\.)*+\\?(")?'),
    "'": re.compile(r"[^']*+(')?"),
}


def _pa_toml_string(st: _PaScanState, line: str, pos: int, quote: str, spans: List[Tuple[int, int]]) -> int:
    """Đọc thân chuỗi TOML mở bằng `quote` từ `pos`: chuỗi cơ bản thì ghi khoảng cần giải mã. Trả vị trí sau nháy
    đóng; chuỗi nhiều dòng chưa đóng → nhớ `quote` sang dòng sau (chuỗi một dòng không đóng là hỏng, không mang)."""
    m = _pa_at(_PA_TOML_BODY[quote], line, pos)
    if quote[0] == '"':
        spans.append((pos, m.end()))
    st.quote = quote if len(quote) == 3 and m[1] is None else ""
    return m.end()


def _pa_toml_spans(st: _PaScanState, line: str) -> List[Tuple[int, int]]:
    """Khoảng thân chuỗi cơ bản TOML trên một dòng (cập nhật `st`); dừng ở comment."""
    spans: List[Tuple[int, int]] = []
    pos = _pa_toml_string(st, line, 0, st.quote, spans) if st.quote else 0
    while not st.quote and pos < len(line):
        tok = _pa_at(_PA_TOML_TOK_RE, line, pos)[0]
        if tok == "#":
            break
        pos += len(tok)
        if tok[0] in "\"'":
            pos = _pa_toml_string(st, line, pos, tok, spans)
    return spans


def _pa_splice(line: str, spans: List[Tuple[int, int]], table: Dict[str, str]) -> List[str]:
    """`[line với từng khoảng trong spans đã giải mã escape theo table]`; dòng không có `\\` → `[]`."""
    if "\\" not in line:
        return []
    out, last = [], 0
    for a, b in spans:
        out += [line[last:a], _PA_ESC_RE.sub(lambda m: _pa_esc_char(table, m), line[a:b])]
        last = b
    return ["".join(out) + line[last:]]


def _pa_json_views() -> Callable[[str], List[str]]:
    """Bộ giải mã theo dòng của `.json`: mỗi chuỗi nháy kép trên dòng giải mã bằng `json.loads`; dòng bắt đầu bên
    trong chuỗi chưa đóng ở dòng trước thêm bản giải mã như thể có `"` mở ở đầu dòng (nợ review PR-PA)."""
    inside = False

    def views(line: str) -> List[str]:
        nonlocal inside
        cont = '"' + line if inside else line
        inside = any(m[1] is None for m in _PA_JSON_STR_RE.finditer(cont))
        if "\\" not in line:
            return []
        return [_PA_JSON_STR_RE.sub(_pa_json_literal, line), _PA_JSON_STR_RE.sub(_pa_json_literal, cont)]

    return views


def _pa_yaml_views() -> Callable[[str], List[str]]:
    """Bộ giải mã theo dòng của `.yaml`/`.yml`: chỉ chuỗi nháy kép thật (`_pa_yaml_spans`), bảng escape YAML; BOM đầu
    dòng (đầu luồng/tài liệu YAML) không thuộc nút (review blk-pa)."""
    st = _PaScanState()

    def views(line: str) -> List[str]:
        bom = int(line[:1] == "\ufeff")
        return _pa_splice(line, [(a + bom, b + bom) for a, b in _pa_yaml_spans(st, line[bom:])], _PA_YAML_ESC)

    return views


def _pa_toml_views() -> Callable[[str], List[str]]:
    """Bộ giải mã theo dòng của `.toml`: chỉ chuỗi cơ bản (`_pa_toml_spans`), bảng escape TOML."""
    st = _PaScanState()
    return lambda line: _pa_splice(line, _pa_toml_spans(st, line), _PA_TOML_ESC)


_PA_DECODERS: Dict[str, Callable[[], Callable[[str], List[str]]]] = {
    ".json": _pa_json_views,
    ".yaml": _pa_yaml_views,
    ".yml": _pa_yaml_views,
    ".toml": _pa_toml_views,
}


# Chỉ `\n` tách dòng (AUD-SEC-357); `\r` của CRLF không thuộc dòng (mẫu `$` của `--patterns` — nợ review PR-PA).
_PA_NEWLINE_RE = re.compile(r"\r?\n")


def _pa_views(text: str, decoder: Optional[Callable[[], Callable[[str], List[str]]]]) -> Iterator[List[str]]:
    """Các dạng của từng dòng để chạy luật: dòng gốc, và với file có bộ giải mã (`_PA_DECODERS`: `.json`, `.yaml`/`.yml`/
    `.toml`) mà dòng có escape thì thêm bản đã giải mã từng chuỗi trên dòng (`\\uXXXX`, `\\"` — review T-3634,
    AUD-SEC-365: escape không lách được luật, số dòng giữ nguyên); bộ giải mã mang trạng thái chuỗi nhiều dòng (TOML
    `\"\"\"`, YAML gãy dòng) và chỉ giải mã chuỗi thật của định dạng (AUD-SEC-378)."""
    decode = decoder() if decoder else None
    for line in _PA_NEWLINE_RE.split(text):
        yield list(dict.fromkeys([line] + (decode(line) if decode else [])))


# AUD-SEC-380: dòng chỉ gồm FF/VT và khoảng trắng (ngắt trang `^L` của văn bản giấy phép) không giấu được chữ nào.
_PA_PAGE_BREAK_RE = re.compile(r"[\f\v \t]*+")


def _pa_hidden(views: List[str]) -> bool:
    """Dòng có ký tự ẩn: `PA_HIDDEN_RE` trên mọi dạng, hoặc `\\r` lẻ trên dòng gốc (chỉ `\\n` tách dòng — `\\r` lẻ đưa
    con trỏ về đầu dòng khi hiển thị, che phần trước nó; AUD-SEC-379); dòng gốc chỉ là ngắt trang thì không
    (AUD-SEC-380)."""
    if _PA_PAGE_BREAK_RE.fullmatch(views[0]):
        return False
    return "\r" in views[0] or any(PA_HIDDEN_RE.search(v) for v in views)


def _pa_line_findings(
    rel: str, text: str, injection: Sequence[str], skip: Sequence[str] = ()
) -> List[Dict[str, object]]:
    """Vi phạm theo dòng (chỉ `\\n` tách — AUD-SEC-357): ký tự ẩn (dòng gốc), injection, năm luật regex, system prompt rò
    rỉ (thư mục vendor/skill); regex chạy trên các dạng nhìn thấy (`_pa_views`, `_pa_visible`), trừ luật `skip`."""
    rules = [("injection", "mẫu injection", tuple("(?i)" + p for p in injection))] + list(PA_RULES)
    rules += [("leak", "system prompt rò rỉ (CMP-LIC-024)", PA_LEAK)] if PA_LEAK_DIR_RE.search(rel) else []
    rules = [r for r in rules if r[0] not in skip]
    hidden = "hidden" not in skip
    decode = next((d for ext, d in _PA_DECODERS.items() if rel.lower().endswith(ext)), None)

    def match(lines: List[str]) -> List[Tuple[str, str]]:
        seen = list(dict.fromkeys(lines + [s for v in lines for s in _pa_visible(v)]))
        return [(r, m) for r, m, pats in rules if any(re.search(p, v) for p in pats for v in seen)]

    out: List[Dict[str, object]] = []
    for n, views in enumerate(_pa_views(text, decode), 1):
        hits = [("hidden", "ký tự ẩn (zero-width/bidi/tag)")] if hidden and _pa_hidden(views) else []
        out += [{"path": rel, "line": n, "rule": r, "msg": m} for r, m in hits + match(views)]
    return list(xt_text_scan.add_wrapped(rel, out, text, match))  # câu ngắt hai dòng


def _pa_scan_file(path: Path, injection: Sequence[str]) -> List[Dict[str, object]]:
    """Vi phạm của một file: tên file system prompt dưới thư mục vendor/skill (đoạn nào của đường dẫn cũng được —
    AUD-SEC-265), không UTF-8, rồi theo dòng (BOM ở byte 0 gỡ trước — AUD-SEC-266). Mọi luật
    chạy trên văn bản gốc; riêng `danger` của `.claude/settings*.json` chạy trên bản đã che chuỗi trong
    `permissions.deny` (cùng số dòng — AUD-SEC-273)."""
    rel = path.as_posix()
    out: List[Dict[str, object]] = []
    if PA_LEAK_DIR_RE.search(rel) and re.search(r"system[_ -]?prompt", path.name, re.I):
        out.append({"path": rel, "line": 0, "rule": "leak", "msg": "tên file system prompt (CMP-LIC-024)"})
    try:
        text = path.read_bytes().decode("utf-8").removeprefix("\ufeff")  # chỉ BOM ở byte 0 được miễn (AUD-SEC-266)
    except UnicodeDecodeError:
        return out + [{"path": rel, "line": 0, "rule": "hidden", "msg": "không phải UTF-8"}]
    no_deny = _pa_without_deny(rel, text)
    if no_deny is None:
        return out + _pa_line_findings(rel, text, injection)
    text_rules = _pa_line_findings(rel, text, injection, ("danger",))
    return out + text_rules + _pa_line_findings(rel, no_deny, injection, PA_TEXT_RULES)


PA_SETTINGS_RE = re.compile(r"(?:^|.*/)\.claude/settings(?:\.local)?\.json")


def _pa_json_unique(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    """`object_pairs_hook`: khoá trùng → ValueError (json.loads giữ giá trị sau, giá trị bị đè thoát luật — AUD-SEC-276)."""
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError("khoá JSON trùng")
    return dict(pairs)


# Token của JSON hợp lệ: chuỗi, một ký tự cấu trúc, hoặc một đoạn khác (khoảng trắng, số, `true`/`false`/`null`).
_PA_JSON_TOK_RE = re.compile(r'"(?:[^"\\]|\\.)*+"|[^"{}\[\]:,]++|.', re.S)


def _pa_json_step(stack: List[List[Any]], tok: str) -> None:
    """Cập nhật ngăn xếp khung `[loại "{"/"[", khoá hiện tại, đang chờ khoá]` của JSON hợp lệ theo một token."""
    c = tok[0]
    if c in "{[":
        stack.append([c, None, c == "{"])
    elif c in "}]":
        stack.pop()
    elif c == ",":
        stack[-1][2] = stack[-1][0] == "{"
    elif c == ":":
        stack[-1][2] = False
    elif c == '"' and stack[-1][2]:
        stack[-1][1] = json.loads(tok)


def _pa_mask_deny(text: str) -> str:
    """`text` (JSON hợp lệ, object gốc có `permissions` là object) với mọi chuỗi nằm trong giá trị `permissions.deny`
    thay bằng `""` — chuỗi JSON không chứa xuống dòng nên số dòng giữ nguyên (AUD-SEC-273)."""
    stack: List[List[Any]] = []
    out: List[str] = []
    for m in _PA_JSON_TOK_RE.finditer(text):
        inside = len(stack) > 2 and stack[0][1] == "permissions" and stack[1][1] == "deny"
        out.append('""' if inside and m[0][0] == '"' else m[0])
        _pa_json_step(stack, m[0])
    return "".join(out)


def _pa_without_deny(rel: str, text: str) -> Optional[str]:
    """Văn bản `.claude/settings*.json` harness đã che chuỗi trong `permissions.deny` (`_pa_mask_deny`, giữ số dòng —
    AUD-SEC-273) để chạy luật `danger`: `deny` là danh sách lệnh bị CẤM khung chép vào mọi dự án đích — chỉ miễn luật
    `danger` cho các mục đó (review #387, AUD-SEC-272); luật khác quét văn bản gốc (AUD-SEC-276). Áp cho MỌI
    `.claude/settings*.json` ở mọi độ sâu (cả `vendor/x/.claude/` — `deny` ở đó cũng là danh sách cấm, AUD-SEC-277);
    `settings.json` ngoài `.claude/` (`vendor/pack/settings.json`), JSON hỏng, khoá trùng, không có `deny` dạng mảng →
    None (quét nguyên văn mọi luật)."""
    if not PA_SETTINGS_RE.fullmatch(rel):
        return None
    try:
        data = json.loads(text, object_pairs_hook=_pa_json_unique)
    except ValueError:
        return None
    perms = data.get("permissions") if isinstance(data, dict) else None
    deny = perms.get("deny") if isinstance(perms, dict) else None
    if not isinstance(deny, list) or not isinstance(perms, dict):
        return None
    return _pa_mask_deny(text)


PA_EXEMPT_KEYS = ("path", "rule", "reason", "expires")


def _pa_exemption(item: object) -> Optional[Dict[str, str]]:
    """Miễn trừ hợp lệ hoặc None: chỉ có khoá trong `PA_EXEMPT_KEYS` (khoá gõ nhầm `"Rule"` không được nới thành miễn
    mọi luật — AUD-SEC-364), path/rule/reason là chuỗi khác khoảng trắng (thiếu `rule` không còn nghĩa là mọi luật —
    miễn mọi luật phải ghi `"*"`, AUD-SEC-267), expires là ngày có thật dạng YYYY-MM-DD chữ số ASCII (AUD-SEC-259:
    `null`/`false`/`" "`, `２０２６-…`, `2026-13-45` không qua)."""
    if not isinstance(item, dict) or set(item) - set(PA_EXEMPT_KEYS):
        return None
    if not all(isinstance(item.get(k, ""), str) for k in PA_EXEMPT_KEYS):
        return None
    e: Dict[str, str] = {k: item[k] for k in PA_EXEMPT_KEYS if k in item}
    exp = e.get("expires", "")
    if not all(e.get(k, "").strip() for k in ("path", "rule", "reason")):
        return None
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", exp):
        return None
    try:
        _dt.date.fromisoformat(exp)
    except ValueError:
        return None
    return e


def _pa_exemptions(path: Optional[str], today: str) -> Tuple[List[Dict[str, str]], List[str]]:
    """(miễn trừ hiệu lực, lỗi) từ file JSON `[{"path": glob, "rule": id|"*", "reason", "expires": "YYYY-MM-DD"}]`:
    miễn trừ không hợp lệ (`_pa_exemption`) hoặc quá hạn → lỗi, miễn trừ đó không có hiệu lực. `path` khớp theo đoạn
    đường dẫn (`_pa_glob`)."""
    if not path:
        return [], []
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        return [], ["file miễn trừ phải là mảng JSON"]
    ok: List[Dict[str, str]] = []
    errors: List[str] = []
    for i, item in enumerate(raw):
        e = _pa_exemption(item)
        if e is None:
            errors.append(
                f'miễn trừ #{i}: chỉ nhận khoá {"/".join(PA_EXEMPT_KEYS)}; cần path, rule (id hoặc "*"), reason'
                " (chuỗi), expires YYYY-MM-DD là ngày có thật"
            )
        elif e["expires"] < today:
            errors.append(f"miễn trừ #{i} ({e['path']}) hết hạn {e['expires']}")
        else:
            ok.append(e)
    return ok, errors


def _pa_glob(path: str, pattern: str) -> bool:
    """`path` khớp glob miễn trừ theo từng đoạn `/`: `*`, `?`, `[…]` không vượt `/` (`vendor/*` không phủ `vendor/a/b.md`),
    đoạn `**` khớp 0+ đoạn (AUD-SEC-267 — `fnmatch` cho `*` vượt `/`)."""
    parts = path.split("/")
    at = {0}  # các vị trí đoạn của `path` mà phần mẫu đã xét có thể kết thúc
    for seg in pattern.split("/"):
        if seg == "**":
            at = set(range(min(at), len(parts) + 1)) if at else at
        else:
            at = {i + 1 for i in at if i < len(parts) and fnmatch.fnmatchcase(parts[i], seg)}
    return len(parts) in at


def _pa_target_problem(paths: Sequence[str]) -> Optional[str]:
    """Đích khai tường minh mà không có, hoặc không có file tài sản prompt nào dưới chúng → lỗi cách dùng (exit 2, không
    "✓" — AUD-SEC-264); không khai đích (mặc định `PA_DIRS`) → None (fail-open: dự án chưa có thư mục nào). Đích vắng
    thuộc `PA_DIRS` (liệt kê lại danh sách mặc định kèm đích riêng — `ai-security.md`) được bỏ qua (AUD-SEC-390)."""
    missing = [p for p in paths if not Path(p).exists() and Path(p).as_posix() not in PA_DIRS]
    if missing:
        return f"không có đích: {', '.join(missing)}"
    if paths and not _pa_files(paths):
        return f"không có file tài sản prompt nào ({'/'.join(sorted(PA_EXTS))}) dưới: {', '.join(paths)}"
    return None


def prompt_assets_scan(
    targets: Sequence[str], exempt: Optional[str] = None, patterns: Optional[str] = None, today: str = ""
) -> Tuple[List[Dict[str, object]], List[str]]:
    """(vi phạm chưa miễn trừ, lỗi file miễn trừ) của tài sản prompt dưới `targets`."""
    injection: Sequence[str] = PA_INJECTION
    if patterns:
        injection = [ln.strip() for ln in Path(patterns).read_text(encoding="utf-8").splitlines() if ln.strip()]
        if not injection:  # file rỗng tắt luật injection mà cổng vẫn xanh (AUD-CODE-034)
            raise ValueError(f"--patterns {patterns}: không có mẫu nào — luật injection sẽ tắt")
    rules, errors = _pa_exemptions(exempt, today or _dt.date.today().isoformat())
    found = [f for p in _pa_files(targets) for f in _pa_scan_file(p, injection)]
    keep = [
        f
        for f in found
        if not any(_pa_glob(str(f["path"]), e["path"]) and e["rule"] in ("*", f["rule"]) for e in rules)
    ]
    return keep, errors


def cmd_prompt_assets_scan(args: argparse.Namespace) -> int:
    problem = _pa_target_problem(args.paths or [])
    if problem:
        print(f"✗ prompt-assets-scan: {problem}", file=sys.stderr)
        return 2
    try:
        found, errors = prompt_assets_scan(args.paths or PA_DIRS, args.exempt, args.patterns, args.today)
    except (ValueError, re.error) as exc:  # mẫu/miễn trừ hỏng: lỗi cấu hình, không phải "có vi phạm" (AUD-SEC-264)
        print(f"✗ prompt-assets-scan: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"findings": found, "errors": errors}, ensure_ascii=False, indent=2))
        return 1 if found or errors else 0
    for f in found:
        print(f"✗ {f['path']}:{f['line']}: [{f['rule']}] {f['msg']}")
    for e in errors:
        print(f"✗ {e}")
    if not found and not errors:
        print("✓ Tài sản prompt: không vi phạm (SEC-AI-018/028, CMP-LIC-024).")
    return 1 if found or errors else 0
