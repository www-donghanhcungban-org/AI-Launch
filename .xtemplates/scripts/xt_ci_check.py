"""Kiểm workflow GitHub Actions theo dòng (`xt.py ci-check`: quyền, ghim SHA, timeout, continue-on-error, secret trên PR).

Dời khỏi `xt.py` theo ADR-0090 (phần ci-check của T-5829). Mô-đun lá: không import `xt`, không cần phần lõi; `xt.py` giữ lại tên cũ
của các hàm. Chỉ stdlib."""

from __future__ import annotations

import itertools
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# Khoá đầu dòng (`- uses:`) hoặc trong flow mapping (`- {uses: ..., continue-on-error: true}`).
KEY_AT = r"(?:^\s*(?:-\s+)?|[{,]\s*)"
USES_RE = re.compile(KEY_AT + r"uses:\s*['\"]?([^'\"\s#,}]+)")
COE_RE = re.compile(KEY_AT + r"continue-on-error:\s*([^#,}]*)")
WRITE_ALL_RE = re.compile(KEY_AT + r"permissions:\s*['\"]?write-all")
PINNED_RE = re.compile(r"@[0-9a-f]{40}$")
DOCKER_PINNED_RE = re.compile(r"@sha256:[0-9a-f]{64}$")
BLOCK_SCALAR_RE = re.compile(r":\s*[|>][-+0-9]*\s*(?:#.*)?$")
CI_ALLOW = "ci-check-allow:"
ON_KEY_RE = re.compile(r"""^['"]?on['"]?\s*:""")
PR_TRIGGER_RE = re.compile(r"(?<![\w-])pull_request(?:_target)?(?![\w-])")
# `secrets.X` (X khác GITHUB_TOKEN), `secrets[...]`, `toJSON(secrets)`, `secrets: inherit`.
SECRET_REF_RE = re.compile(
    r"\bsecrets\.(?!GITHUB_TOKEN\b)[A-Za-z_]|\bsecrets\[|\(\s*secrets\s*\)|^\s*(?:-\s+)?secrets:\s*inherit\b"
)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _allowed(line: str) -> bool:
    """Ngoại lệ có chủ đích: comment `# ci-check-allow: <lý do>` trên cùng dòng (lý do bắt buộc)."""
    _, sep, reason = line.partition(CI_ALLOW)
    return bool(sep) and bool(reason.strip())


def _ci_lines(text: str) -> List[Tuple[int, str]]:
    """(số dòng, dòng) có nghĩa: bỏ dòng trống, comment và nội dung block scalar (`run: |`)."""
    lines: List[Tuple[int, str]] = []
    scalar_indent: Optional[int] = None
    for no, line in enumerate(text.splitlines(), 1):
        if scalar_indent is not None:
            if not line.strip() or _indent(line) > scalar_indent:
                continue
            scalar_indent = None
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        lines.append((no, line))
        if BLOCK_SCALAR_RE.search(line):
            scalar_indent = _indent(line)
    return lines


def _ci_unpinned_error(no: int, code: str) -> Optional[str]:
    """`uses:` ngoài chưa ghim: action ghim SHA 40 ký tự, `docker://` ghim `@sha256:`; `./local` miễn."""
    m = USES_RE.search(code)
    ref = m.group(1) if m else ""
    if ref.startswith("docker://"):
        return None if DOCKER_PINNED_RE.search(ref) else f"dòng {no}: `{ref}` chưa ghim digest `@sha256:`"
    if ref and not ref.startswith("./") and not PINNED_RE.search(ref):
        return f"dòng {no}: `{ref}` chưa ghim SHA 40 ký tự"
    return None


def _ci_line_errors(no: int, line: str) -> List[str]:
    """Luật theo dòng: `write-all`, `continue-on-error`, `uses:` chưa ghim (trừ dòng có `# ci-check-allow: <lý do>`)."""
    if _allowed(line):
        return []
    code = line.split(" #", 1)[0]
    errors: List[str] = []
    if WRITE_ALL_RE.search(code):
        errors.append(f"dòng {no}: `write-all` — khai quyền tối thiểu theo job")
    coe = COE_RE.search(code)
    if coe and coe.group(1).strip().strip("'\"") != "false":
        errors.append(f"dòng {no}: `continue-on-error` trên job/bước — ngoại lệ ghi `# {CI_ALLOW} <lý do + hạn>`")
    unpinned = _ci_unpinned_error(no, code)
    if unpinned:
        errors.append(unpinned)
    return errors


def _ci_jobs(lines: List[Tuple[int, str]]) -> List[Tuple[int, str, List[str]]]:
    """Job = khoá con trực tiếp của `jobs:`; thân job = các dòng thụt sâu hơn tới khoá job kế tiếp."""
    jobs_at = next((i for i, (_, ln) in enumerate(lines) if ln.startswith("jobs:")), None)
    if jobs_at is None:
        return []
    body = list(itertools.takewhile(lambda x: _indent(x[1]) > 0, lines[jobs_at + 1 :]))
    job_indent = _indent(body[0][1]) if body else 0
    jobs: List[Tuple[int, str, List[str]]] = []
    for no, ln in body:
        if _indent(ln) == job_indent:
            jobs.append((no, ln.strip().rstrip(":"), []))
        else:  # dòng đầu của body luôn ở job_indent nên jobs đã có phần tử
            jobs[-1][2].append(ln)
    return jobs


def _ci_timeout_errors(lines: List[Tuple[int, str]]) -> List[str]:
    """Mọi job phải có `timeout-minutes` (trừ job gọi reusable workflow bằng `uses:`)."""
    errors: List[str] = []
    for no, name, job_lines in _ci_jobs(lines):
        child = min((_indent(x) for x in job_lines), default=0)
        keys = {x.strip().split(":", 1)[0] for x in job_lines if _indent(x) == child}
        if not keys & {"uses", "timeout-minutes", "<<"}:  # `<<: *anchor` không giải được theo dòng → bỏ qua
            errors.append(f"dòng {no}: job `{name}` thiếu `timeout-minutes`")
    return errors


def _ci_on_pull_request(lines: List[Tuple[int, str]]) -> bool:
    """Khối `on:` cấp workflow có trigger `pull_request` (hoặc `pull_request_target`), mọi dạng khai (chuỗi/mảng/map)."""
    in_on = False
    for _, ln in lines:
        if _indent(ln) == 0:
            in_on = bool(ON_KEY_RE.match(ln))
        if in_on and PR_TRIGGER_RE.search(ln.split(" #", 1)[0]):
            return True
    return False


def _ci_pr_secret_errors(lines: List[Tuple[int, str]]) -> List[str]:
    """WF-CI-023: workflow chạy trên PR thì job không có `environment:` không được chạm secret ngoài `GITHUB_TOKEN`.

    Ngoại lệ có chủ đích: `# ci-check-allow: <lý do>` trên dòng đó. Chỉ thấy dòng ngoài block scalar (`run: |`).
    """
    if not _ci_on_pull_request(lines):
        return []
    errors: List[str] = []
    for jno, name, job_lines in _ci_jobs(lines):
        child = min((_indent(x) for x in job_lines), default=0)
        if any(_indent(x) == child and x.strip().startswith("environment:") for x in job_lines):
            continue
        for ln in job_lines:
            if SECRET_REF_RE.search(ln.split(" #", 1)[0]) and not _allowed(ln):
                errors.append(
                    f"job `{name}` (dòng {jno}) chạm secret ngoài `GITHUB_TOKEN` trong workflow có `pull_request` — "
                    f"chuyển sang push nhánh chính/`workflow_dispatch` hoặc job có `environment:` kèm reviewer"
                )
                break  # một lỗi mỗi job
    return errors


def ci_check_text(text: str) -> List[str]:
    """Fitness function cho một workflow GitHub Actions (đọc theo dòng, chỉ thư viện chuẩn).

    Luật: `permissions:` cấp workflow · không `write-all` · `uses:` ngoài ghim SHA 40 ký tự (`docker://` ghim `@sha256:`) ·
    mọi job có `timeout-minutes` (trừ job gọi reusable workflow) · không `continue-on-error` · workflow có `pull_request`
    thì job không `environment:` không chạm secret ngoài `GITHUB_TOKEN` (WF-CI-023).
    Bỏ qua nội dung block scalar (`run: |`) để script shell không gây báo nhầm.
    """
    lines = _ci_lines(text)
    errors: List[str] = []
    if not any(ln.startswith("permissions:") for _, ln in lines):
        errors.append("thiếu `permissions:` cấp workflow (mặc định `contents: read`)")
    for no, line in lines:
        errors += _ci_line_errors(no, line)
    return errors + _ci_timeout_errors(lines) + _ci_pr_secret_errors(lines)


def ci_check(workflows: Path) -> Dict[str, List[str]]:
    files = sorted(p for p in workflows.iterdir() if p.suffix in (".yml", ".yaml") and p.is_file())
    return {p.name: ci_check_text(p.read_bytes().decode("utf-8", errors="replace")) for p in files}
