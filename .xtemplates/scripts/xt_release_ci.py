"""Chờ check `quality` của đúng commit sắp gắn thẻ (ADR-0180). `release-tag.yml` gọi ở job chỉ đọc, sau khi chữ ký GO đã đạt.

Chỉ nhận check do GitHub Actions tạo, thuộc lượt mới nhất của workflow CI chạy trên chính commit đó. Đỏ, huỷ, vắng, quá
giờ hay API lỗi đều thoát 1 nên job gắn thẻ không chạy.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from typing import Any, Callable

Doc = dict[str, Any]
Fetch = Callable[[str], Any]

CHECK = "quality"
APP = "github-actions"
EVENTS = ("push", "workflow_dispatch")  # lượt `pull_request` chạy trên commit merge tạm, không phải commit này
WAIT_SECONDS = 40 * 60  # CI main của khung: P95 khoảng 17 phút; 500 lượt từ 2026-11-28 có một lượt 57 phút
POLL_SECONDS = 30
API_TRIES = 3  # số lần lỗi liền nhau trước khi dừng
INPUTS = {
    "GITHUB_REPOSITORY": re.compile(r"[\w.-]+/[\w.-]+", re.ASCII),
    "CI_WORKFLOW": re.compile(r"[\w-][\w.-]*\.ya?ml", re.ASCII),
    "TARGET": re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}"),
}


class ApiError(Exception):
    """Không đọc được câu trả lời của GitHub; có thể thử lại."""


class CiNotGreen(Exception):
    """Kết luận: không được gắn thẻ."""


def gh_api(path: str) -> Any:
    try:
        result = subprocess.run(
            ["gh", "api", path], capture_output=True, text=True, encoding="utf-8", timeout=30, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ApiError(f"không chạy được gh ({type(exc).__name__})") from exc
    if result.returncode:
        raise ApiError(" ".join(result.stderr.split()) or f"gh api thoát {result.returncode}")
    try:
        return json.loads(result.stdout)
    except ValueError as exc:
        raise ApiError("gh api không trả JSON") from exc


def _rows(doc: Any, key: str) -> list[Doc]:
    rows = doc.get(key) if isinstance(doc, dict) else None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ApiError(f"câu trả lời thiếu danh sách {key}")
    return rows


def _number(row: Doc, key: str) -> int:
    value = row.get(key)
    if type(value) is not int:
        raise ApiError(f"trường {key} không phải số nguyên")
    return value


def _newest(rows: list[Doc]) -> Doc | None:
    return max(rows, key=lambda row: _number(row, "id"), default=None)


def _is_quality(row: Doc, sha: str) -> bool:
    app = row.get("app")
    return row.get("name") == CHECK and row.get("head_sha") == sha and isinstance(app, dict) and app.get("slug") == APP


def probe(fetch: Fetch, repo: str, workflow: str, sha: str) -> tuple[Doc | None, str]:
    """Hỏi một lượt: (bằng chứng, "") khi xanh, (None, trạng thái) khi còn phải chờ, CiNotGreen khi CI đã xong mà không xanh."""
    runs = _rows(fetch(f"repos/{repo}/actions/workflows/{workflow}/runs?head_sha={sha}&per_page=100"), "workflow_runs")
    run = _newest([row for row in runs if row.get("head_sha") == sha and row.get("event") in EVENTS])
    if run is None:
        return None, f"chưa có lượt {workflow} nào (push hoặc workflow_dispatch) trên commit"
    run_id, suite = _number(run, "id"), _number(run, "check_suite_id")
    # Khi chạy lại, check cũ còn đó tới khi job mới bắt đầu: chỉ đọc check sau khi cả lượt đã xong.
    if run.get("status") != "completed":
        return None, f"lượt {run_id} đang ở trạng thái {run.get('status')}"
    path = f"repos/{repo}/check-suites/{suite}/check-runs?check_name={CHECK}&filter=latest&per_page=100"
    check = _newest([row for row in _rows(fetch(path), "check_runs") if _is_quality(row, sha)])
    if check is None:
        raise CiNotGreen(
            f"{workflow} (lượt {run_id}) không có check {CHECK}: thêm job tổng hợp tên {CHECK} (WF-CI-001) hoặc đặt "
            "biến XT_CI_WORKFLOW sang workflow có job đó"
        )
    problem = str(check.get("conclusion"))
    if problem != "success":
        raise CiNotGreen(
            f"lượt CI {run_id} đã xong nhưng {CHECK}: {problem}. Chạy `gh run rerun {run_id} --failed` tới khi xanh"
        )
    evidence = {
        "workflow": workflow,
        "run_id": run_id,
        "run_attempt": _number(run, "run_attempt"),
        "event": run["event"],
        "commit": sha,
        "check": CHECK,
        "check_run_id": _number(check, "id"),
        "conclusion": problem,
    }
    return evidence, ""


def wait(
    fetch: Fetch,
    repo: str,
    workflow: str,
    sha: str,
    *,
    limit: float = WAIT_SECONDS,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> Doc:
    deadline = clock() + limit
    errors, shown = 0, ""
    while True:
        try:
            evidence, state = probe(fetch, repo, workflow, sha)
            errors = 0
        except ApiError as exc:
            evidence, state = None, f"API GitHub lỗi: {exc}"
            errors += 1
            if errors >= API_TRIES:
                raise CiNotGreen(f"{state} ({errors} lần liền)") from exc
        if evidence:
            return evidence
        if state != shown:
            print(f"Chờ CI của {sha}: {state}", flush=True)
            shown = state
        left = deadline - clock()
        if left <= 0:
            raise CiNotGreen(f"quá {int(limit // 60)} phút mà {state}")
        sleep(min(POLL_SECONDS, left))


def main() -> int:
    env = {key: os.environ.get(key, "").strip() for key in INPUTS}  # steward cũng bỏ khoảng trắng của biến này
    try:
        for key, shape in INPUTS.items():
            if not shape.fullmatch(env[key]):
                raise CiNotGreen(f"{key} không hợp lệ")
        evidence = wait(gh_api, env["GITHUB_REPOSITORY"], env["CI_WORKFLOW"], env["TARGET"])
    except CiNotGreen as exc:
        print(f"::error::Không gắn thẻ {env['TARGET']}: {exc}. Khi CI của commit này xanh, chạy lại job hoặc workflow.")
        return 1
    line = json.dumps(evidence, separators=(",", ":"))
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"ci={line}", file=output)
    print(f"CI xanh: {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
