"""Đọc CHANGELOG của khung giữa hai bản và viết thân PR nâng khung (T-5838, R-73): hành vi đổi, tệp phải gộp, việc của
chủ dự án, luôn dưới trần `BODY_MAX`. `install.py` dùng chung phần đọc CHANGELOG. Chỉ stdlib."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from itertools import accumulate
from pathlib import Path
from typing import Any

import xt_distribution as dist

BODY_MAX = 30_000  # ký tự; GitHub nhận tối đa 65 536 và người đọc cần lướt được
LIST_MAX = 40  # dòng mỗi danh sách tệp
TITLE_MAX = 90
CLAUSE_MAX = 400
PROPOSAL = ".xtemplates-new"
MERGED = ("PROGRESS.md", "xt.yaml")  # hash ghi là của mẫu, bản ở dự án luôn khác nên không nói lên việc dự án đã sửa
QUIET = (".xtemplates/", ".claude/skills/", ".agents/", ".codex/agents/")  # tệp khung chỉ đọc: đếm, không kể tên
CUT = "…"


VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)")  # nhãn VERSION dạng "3.7.1 (9433792)" → (3, 7, 1)
CHANGELOG_HEAD_RE = re.compile(r"^## \[(Unreleased|v?\d+\.\d+\.\d+)\]")
TARGET_STEP = unicodedata.normalize("NFC", "Dự án đích")  # so trên NFC: CHANGELOG gõ dạng tổ hợp (NFD) vẫn khớp
SHA_NOTE = re.compile(r" \(.*\)$")  # nhãn "3.34.0 (3a1cd54)" → "3.34.0"


def parse_version(label: str | None) -> tuple[int, int, int] | None:
    m = VERSION_RE.match((label or "").strip())
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def changelog_sections(text: str) -> list[tuple[str, list[str]]]:
    """(tên mục — `Unreleased` hoặc `X.Y.Z`, rỗng với tiêu đề `## ` khác — và các dòng của mục) theo thứ tự CHANGELOG."""
    out: list[tuple[str, list[str]]] = []
    for line in text.splitlines():
        if line.startswith("## "):
            m = CHANGELOG_HEAD_RE.match(line)
            out.append((m[1] if m else "", []))
        elif out:
            out[-1][1].append(line)
    return out


def _block_kind(line: str) -> str:
    """Loại dòng Markdown: `bullet` (`- `), `quote` (`>`), `cont` (thụt lề), `para`; rỗng = dòng trống/tiêu đề (hết khối)."""
    if not line.strip() or line.startswith("#"):
        return ""
    if line.startswith("- "):
        return "bullet"
    if line.startswith(">"):
        return "quote"
    return "cont" if line[:1] in (" ", "\t") else "para"


def text_blocks(lines: list[str]) -> list[list[str]]:
    """Khối của một mục: gạch đầu dòng cùng dòng nối tiếp thụt lề của nó, khối trích dẫn `>` liền nhau, đoạn văn."""
    blocks: list[list[str]] = []
    cur = ""  # loại dòng mở khối đang đọc ("" = không có khối mở)
    for line in lines:
        kind = _block_kind(line)
        if not kind:
            cur = ""
        elif cur and (kind == "cont" or (kind == cur and kind != "bullet")):
            blocks[-1].append(line)
        else:
            blocks.append([line])
            cur = kind
    return blocks


LINE_PREFIX_RE = re.compile(r"^\s*(?:>\s*)*")  # thụt lề + dấu trích dẫn `>` đầu dòng — bỏ khi gộp khối thành một dòng
SENTENCE_END_RE = re.compile(r"\.(?=\s|$)")
QUOTES = "\"'“”‘’«»"  # "Dự án đích" đứng sau dấu nháy là nhắc tên (vd mô tả tính năng này), không phải bước làm tay


def _unbold(text: str) -> str:
    """Bỏ `**` (đậm Markdown) ngoài mã `…`: mệnh đề cắt giữa cặp `**` nên dấu còn lại lẻ; trong mã (glob `**/`) giữ."""
    parts = text.split("`")
    return "`".join(p if i % 2 else p.replace("**", "") for i, p in enumerate(parts))


def _sentence_end(text: str, start: int) -> int:
    """Chỉ số ngay sau dấu chấm hết câu đầu tiên từ `start`: dấu chấm rồi khoảng trắng hoặc hết khối; số thứ tự danh sách
    (`1.`) không phải hết câu; không có → hết khối."""
    for m in SENTENCE_END_RE.finditer(text, start):
        before = text[start : m.start()].split()
        if not (before and before[-1].isdigit()):
            return m.end()
    return len(text)


def _joined(block: list[str]) -> str:
    """Khối gộp thành một dòng NFC (bỏ thụt lề và `>`)."""
    return unicodedata.normalize("NFC", " ".join(LINE_PREFIX_RE.sub("", ln).strip() for ln in block))


def step_clauses(block: list[str]) -> list[str]:
    """Mệnh đề bước làm tay của một khối: gộp các dòng thành một (bỏ thụt lề và `>`), rồi lấy từ mỗi "Dự án đích" tới hết
    câu (so trên NFC); lần nhắc tên trong ngoặc (`"Dự án đích"`) bỏ qua."""
    text = _joined(block)
    out: list[str] = []
    i = text.find(TARGET_STEP)
    while i >= 0:
        if i and text[i - 1] in QUOTES:
            i = text.find(TARGET_STEP, i + len(TARGET_STEP))
            continue
        j = _sentence_end(text, i)
        out.append(_unbold(text[i:j]).strip())
        i = text.find(TARGET_STEP, j)
    return out


def upgrade_steps(text: str, since: tuple[int, int, int]) -> list[tuple[str, list[str]]]:
    """(tên mục, mệnh đề "Dự án đích …") của mục `[Unreleased]` và mọi mục `[X.Y.Z]` có bản > `since`, thứ tự CHANGELOG;
    mệnh đề trùng hệt in một lần — giữ lần đầu theo thứ tự CHANGELOG (bản mới nhất), mục hết mệnh đề thì bỏ (D-159)."""
    out: list[tuple[str, list[str]]] = []
    seen: set[str] = set()
    for name, lines in changelog_sections(text):
        version = parse_version(name)
        if name != "Unreleased" and (version is None or version <= since):
            continue
        clauses = [
            c for c in dict.fromkeys(c for block in text_blocks(lines) for c in step_clauses(block)) if c not in seen
        ]
        seen.update(clauses)
        if clauses:
            out.append((name, clauses))
    return out


CHANGELOG_ARCHIVE = "CHANGELOG-ARCHIVE.md"  # T-3651: bản < 3.20.0 dời khỏi CHANGELOG.md, cùng định dạng


def read_changelog(src: Path) -> str:
    """CHANGELOG.md của khung nối tiếp các mục `## ` của CHANGELOG-ARCHIVE.md (bản cũ hơn, nếu có) — thứ tự mới → cũ như
    một file; phần đầu file lưu trữ (trước mục đầu) bỏ, không dính vào mục cuối của CHANGELOG. Ném
    OSError/UnicodeDecodeError khi không đọc được."""
    text = (src / "CHANGELOG.md").read_text(encoding="utf-8")
    archive = src / CHANGELOG_ARCHIVE
    if not archive.is_file():
        return text
    old = archive.read_text(encoding="utf-8")
    first = re.search(r"^## ", old, re.M)
    return text + "\n" + (old[first.start() :] if first else "")


Version = tuple[int, int, int]
LINK_RE = re.compile(r"\[([^]]+)\]\([^)]+\)")
IDS_RE = re.compile(r" ?\((?=[^()]*\b(?:T|D|F|AUD|ADR|SPEC)-)[^()]*\)")  # "(T-5823, ADR-0184)": mã nội bộ của khung
NOTHING_RE = re.compile(  # mệnh đề chỉ nói "không phải làm gì": không đưa vào PR
    re.escape(TARGET_STEP)
    + r":? (?:nhận (?:khi cập nhật (?:khung|lõi)|qua `install\.py`)(?:, )?)?(?:không phải (?:làm|sửa) gì)?\."
)


def _cut(text: str, limit: int) -> str:
    """Cắt ở `limit` ký tự, không bỏ dở một đoạn mã `…`."""
    if len(text) <= limit:
        return text
    short = text[: limit - 2].rstrip(" `(")
    return short + ("`" if short.count("`") % 2 else "") + CUT


def _title(before: str) -> str:
    """Tên mục CHANGELOG đứng trước mệnh đề "Dự án đích": phần in đậm đầu mục, không có thì câu đầu."""
    text = before.strip().removeprefix("- ")
    bold = re.match(r"\*\*(.+?)\*\*", text)
    return _cut(_plain(_unbold(bold[1] if bold else text[: _sentence_end(text, 0)])).strip(" .:"), TITLE_MAX)


def _plain(text: str) -> str:
    """Chữ đặt được vào PR của repo khác: bỏ đích liên kết tương đối, không để `#12` và `@tên` thành liên kết sai."""
    parts = IDS_RE.sub("", LINK_RE.sub(r"\1", text)).split("`")
    for i in range(0, len(parts), 2):
        parts[i] = re.sub(r"#(\d+)", r"PR \1", parts[i])
        parts[i] = re.sub(r"@([\w/-]+)", r"`@\1`", parts[i])
    return "`".join(parts)


def behaviour(text: str, since: Version, until: Version) -> list[str]:
    """Dòng "bản · tên mục: Dự án đích …" của các bản trong (since, until], mới trước; câu trùng hệt chỉ lấy một
    lần, câu nói không phải làm gì thì bỏ."""
    out: list[str] = []
    seen: set[str] = set()
    for name, lines in changelog_sections(text):
        version = parse_version(name)
        if version is None or not since < version <= until:
            continue
        for block in text_blocks(lines):
            title = _title(_joined(block).partition(TARGET_STEP)[0])
            fresh = [c for c in step_clauses(block) if c not in seen and not NOTHING_RE.fullmatch(c)]
            seen.update(fresh)
            out += [f"- {name} · {title + ': ' if title else ''}{_cut(_plain(c), CLAUSE_MAX)}" for c in fresh]
    return out


def listed(rows: list[str]) -> list[str]:
    more = len(rows) - LIST_MAX
    return [f"- {row}" for row in rows[:LIST_MAX]] + ([f"- {CUT} và còn {more} tệp"] if more > 0 else [])


def _installed_hashes(manifest: dict[str, Any]) -> dict[str, str]:
    groups = [manifest.get(key) for key in ("files", "codex_files")]
    return {rel: h for group in groups if isinstance(group, dict) for rel, h in group.items() if isinstance(h, str)}


def kept_files(project: Path, conflicts: set[str]) -> list[str]:
    """Tệp khung mà dự án đã sửa hoặc xoá và lần nâng này không đụng tới."""
    rows = []
    for rel, digest in sorted(_installed_hashes(dist.read_manifest(project)).items()):
        path = project / rel
        if rel in conflicts or rel in MERGED:
            continue
        if not path.is_file():
            rows += [f"`{rel}`: đã xoá, không chép lại"] if rel.startswith(".github/") else []
        elif hashlib.sha256(path.read_bytes()).hexdigest() != digest.removeprefix("sha256:"):
            rows.append(f"`{rel}`: dự án đã sửa, mẫu không đổi")
    return rows


def _changed(project: Path, env: dict[str, str] | None) -> list[tuple[str, str]]:
    """(A|M|D|T, đường dẫn) của phần đã stage; tắt nhận dạng đổi tên để mỗi tệp là một dòng."""
    raw = dist.command(project, "git", "diff", "--cached", "--no-renames", "--name-status", "-z", env=env).stdout
    parts = raw.split("\0")
    return list(zip(parts[0::2], parts[1::2], strict=False))


def _work(project: Path, conflicts: set[str]) -> list[str]:
    steps = []
    if conflicts:
        steps.append(f"Gộp từng bản `*{PROPOSAL}` vào tệp gốc rồi xoá bản đề xuất.")
    steps.append("Chạy `python3 .xtemplates/scripts/xt.py doctor` và xử lý dòng lỗi.")
    if (project / "BLUEPRINT.md").is_file():
        steps.append(
            "Ghép lại blueprint: `python3 .xtemplates/scripts/xt.py compose --refresh`; mục đổi yêu cầu về `[ ]`, kiểm lại."
        )
    steps.append("Đọc mục Hành vi đổi bên dưới và làm bước nào áp dụng cho dự án.")
    steps.append(
        "Muốn lùi: `git revert` commit đã merge. Cài lại bằng bản khung cũ không gỡ tệp và hook mà bản mới đã thêm. "
        "Git hook không nằm trong commit: máy nào mới cài `pre-commit`, `commit-msg`, `pre-push` của khung cùng lần nâng "
        "này thì xoá ba tệp đó trong `.git/hooks/`."
    )
    return [f"{n}. {step}" for n, step in enumerate(steps, 1)]


def _behaviour_section(release: Path, previous: str, tag: str) -> list[str]:
    since, until = parse_version(previous), parse_version(tag)
    if since is None or until is None:
        return ["Không đọc được phiên bản đang cài, xem CHANGELOG của khung."]
    try:
        rows = behaviour(read_changelog(release), since, until)
    except (OSError, UnicodeDecodeError):
        return ["Không đọc được CHANGELOG của bản này."]
    return rows or ["Không có mục nào nhắc dự án đích phải làm gì trong khoảng này."]


def fit(head: str, rows: list[str], where: str, limit: int) -> str:
    """Ghép `head` với nhiều dòng nhất có thể mà không quá `limit`; phần bỏ được đếm và chỉ sang `where`."""
    text = "\n".join([head, *rows])
    if len(text) <= limit:
        return text
    room = limit - len(f"\n- {CUT} và còn {len(rows)} mục, xem {where}")
    sizes = accumulate((len(row) + 1 for row in rows), initial=len(head))
    kept = rows[: sum(size <= room for size in sizes) - 1] if room > len(head) else []
    text = "\n".join([head, *kept, f"- {CUT} và còn {len(rows) - len(kept)} mục, xem {where}"])
    return text if len(text) <= limit else text[: limit - 1] + CUT


def body(
    project: Path,
    release: Path,
    previous: str,
    tag: str,
    intro: str,
    limit: int = BODY_MAX,
    env: dict[str, str] | None = None,
    repo: str = "",
) -> str:
    """Thân PR nâng. `project`: bản chép đã nâng và đã stage; `release`: khung vừa cài; `previous`: nhãn VERSION cũ;
    `repo`: repo của khung, để dẫn tới CHANGELOG đầy đủ."""
    version = tag.removeprefix("v")
    was = SHA_NOTE.sub("", previous.strip())
    changed = _changed(project, env)
    tracked = dist.command(project, "git", "ls-files", "-z", env=env).stdout.split("\0")
    conflicts = {rel.removesuffix(PROPOSAL) for rel in tracked if rel.endswith(PROPOSAL)}
    active = [
        f"`{rel}`: {'thêm' if state == 'A' else 'đổi'}"
        for state, rel in changed
        if not rel.startswith(QUIET) and not rel.endswith(PROPOSAL)
    ]
    framework = sum(rel.startswith(QUIET) for _, rel in changed)
    kept = kept_files(project, conflicts)
    lines = [
        *(intro, ""),
        f"Bản khung {was} → {version}: {len(changed)} tệp đổi, trong đó {framework} tệp khung chỉ đọc không cần xem từng dòng.",
        *("", "## Việc phải làm", "", *_work(project, conflicts)),
        *("", "## Tệp phải gộp tay", ""),
        *(listed([f"`{rel}`" for rel in sorted(conflicts)]) or ["Không có tệp nào phải gộp tay."]),
        *(["", "## Tệp dự án đã sửa hoặc xoá, giữ nguyên", "", *listed(kept)] if kept else []),
        *(["", "## Tệp có hiệu lực ngay khi merge", "", *listed(active)] if active else []),
        *("", "## Hành vi đổi", ""),
    ]
    link = f" https://github.com/{repo}/blob/{tag}/CHANGELOG.md" if repo else ""
    where = f"CHANGELOG của bản {version}{':' if link else ''}{link}"
    return fit("\n".join(lines), _behaviour_section(release, previous, tag), where, limit)
