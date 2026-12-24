"""Ví dụ `--help` của từng lệnh lá `xt.py` (PRF-CLI-004): bảng dữ liệu, khoá là đường lệnh, giá trị là phần đối số.
`attach` gắn `ví dụ:` ngay sau dòng cách dùng; `tests/test_cli_help_tree.py` đòi mọi lệnh lá có hàng và phân tích được hàng đó."""

from __future__ import annotations

import argparse
from collections.abc import Iterator

SHA = "3f2a9c1d5b7e4a0c8d6f1b2e9a4c7d0f5e8b3a61"
EXAMPLES: dict[str, str] = {
    "admin-plan": "--only ruleset --json",
    "rollout-drill": "--env staging --require-ready --json",
    "ops-check": "--env staging --field docs/ops/field.json --max-p95-ms 300 --max-error-pct 1",
    "acceptance check": "--json",
    "acceptance lock": "--spec SPEC-login --author an",
    "acceptance amend": "--lock docs/specs/SPEC-login.lock.json --decision D-042 --why 'đổi mã lỗi' --reviewer binh",
    "release-verify": "--tag v3.49.0 --repo octo/shop",
    "upgrade": "check",
    "derived check": "--pr 12 --json",
    "derived list": "--json",
    "validate": "--stale 180",
    "list": "profiles",
    "find": "quên mật khẩu --level MUST --limit 5",
    "compose": "--profile web-app --industry fintech --scale M --out BLUEPRINT.md",
    "test-select": "scripts/xt.py tests/test_xt.py --unittest",
    "test-shard-plan": "1 8 --weights tests/shard-weights.json",
    "test-weights": "--unit 'python3 -m unittest \"$1\"' --out tests/shard-weights.json",
    "commit-gate": "",
    "guard-check": "git push origin main",
    "merge-check": "--pr 12 --json",
    "pr next": "--pr 12",
    "pr claim-review": f"--pr 12 --head {SHA}",
    "pr release-review": "--pr 12 --claim-id c-7",
    "pr reviewed": f"--pr 12 --head {SHA} --clean --reviewer-model top-1 --author-model top-2",
    "pr rethink": "--pr 12 --decision D-042",
    "pr debt": "--pr 12 --findings AUD-HAR-101,AUD-HAR-102",
    "pr steward": "--pr 12 --repo octo/shop --json",
    "pr title-check": "'fix(cli): sửa mã thoát khi thiếu file'",
    "pr stats": "--days 14 --json",
    "release-check": "--blueprint BLUEPRINT.md --unchecked-must fail --json",
    "release-sign": "--note 'CI xanh, sổ audit không còn đỏ'",
    "deploy status": "--env staging --json",
    "deploy run": "--env staging",
    "deploy rollback": "--env production --json",
    "deploy canary": "--env production",
    "deploy halt": "--env production",
    "registry pull": "--from ../san-pham",
    "autonomy-bench": "--status docs/ops/AUDIT-STATUS.md --json",
    "mutate-guard": "--changed-since origin/main --budget 300 --strict",
    "merge-watch": "--pr 12 --interval 60 --max-minutes 30",
    "grant-check": "payments per_txn=30 mode=live refund=false",
    "blueprint-status": "BLUEPRINT.md --strict --run",
    "context": "--task T-001 --symbols",
    "plan waves": "--plan docs/autopilot/PLAN.md --max 3",
    "loop init": "--plan docs/autopilot/PLAN.md --max-iterations 40 --hours 8",
    "loop wait": "--reason 'chờ CI' --ttl 30",
    "loop status": "--json",
    "loop next": "--json",
    "loop run": "--agent claude --max-turns 20 --dry-run",
    "loop next-step": "--objective build-until-clean --json",
    "loop record": "--task T-001 -- python3 -m unittest",
    "loop block": "--reason 'cần khoá thanh toán thật'",
    "loop defer": "--task T-001 --reason 'chờ chủ dự án cấp tài khoản'",
    "loop ci-triage": "--run 1234567890 --task T-001 --json",
    "loop triage-local": "",
    "loop checkpoint": "",
    "loop denied": "",
    "loop stats": "--all --json",
    "loop verify": "--all",
    "loop decide": "--question 'Chọn kho?' --option sqlite --option postgres --choice 1 --why 'đủ dùng' --revert 'đổi driver'",
    "loop decide-prod": "--ref D-042 --choice 'giữ tự host'",
    "loop resume": "--reason 'đã có khoá'",
    "loop attach": "--reason 'phiên mới nối việc'",
    "loop resolve": "--task T-001 --reason 'tài khoản đã cấp'",
    "loop unblock": "--reason 'CI đã xanh lại'",
    "loop stop": "--reason 'hết việc trong phạm vi'",
    "loop hook-stop": "",
    "stage status": "--json",
    "stage init": "--adopt 2 --evidence v1.0.0",
    "stage submit": "--evidence docs/ops/GO-NO-GO.md --expect-revision 3",
    "stage reopen": "--reason 'thiếu ca kiểm lỗi mạng'",
    "stage approve": "--sha 3f2a9c1 --note 'duyệt phạm vi đăng nhập'",
    "stage new-cycle": "--reason 'mở bản 2' --expect-revision 5",
    "stage design-submit": "--evidence docs/design/mockup.png",
    "stage design-reopen": "--reason 'đổi luồng thanh toán'",
    "stage design-check": "--json",
    "changelog-check": "CHANGELOG.md",
    "changelog compile": "CHANGELOG.md",
    "worker next": "--plan docs/autopilot/PLAN.md --json",
    "worker status": "--json",
    "tmp-clean": "--prefix xt- --min-age-minutes 60 --dry-run",
    "license-check": "--requirements requirements-dev.txt",
    "progress-check": "PROGRESS.md",
    "floor": "--run --strict",
    "prompt-assets-scan": ".claude/skills .claude/agents --json",
    "static-check": "nfc docs README.md --json",
    "ci-check": ".github/workflows",
    "checks": "",
    "contrast": "web/tokens.css --require-on primary,surface",
    "vendor-check": "--dirs vendor,third_party --strict",
    "audit plan": "--blueprint BLUEPRINT.md --json",
    "audit check": "docs/ops/AUDIT-STATUS.md --strict",
    "feedback add": "--kind hook-chan-nham --id guard --symptom 'chặn git log' --fix 'tách hai lệnh'",
    "feedback collect": "--blueprint BLUEPRINT.md",
    "feedback list": "docs/feedback --json",
    "feedback aggregate": "--from shop=../shop --json",
    "feedback routine-check": "--from shop=../shop --days 7",
    "feedback enforce": "check --json",
    "harness-check": "",
    "doctor": "--fix",
    "perm-check": "--level L2 --explain PC-01",
    "session-check": "--strict --explain SC-01",
    "perf field-check": "--file docs/ops/field.json --json",
    "perf field-export": "",
    "perf compare": "truoc.json sau.json --min-effect 0.05",
    "perf sample": "--out sau.json --runs 10 --warmup 2 -- python3 bench.py",
    "perf guard": "--base origin/main --strict",
    "perf trial start": "--hotspot src/hot.py --hypothesis 'bỏ vòng thừa' --falsifier 'primary > -5%'",
    "perf trial prepare": "",
    "perf trial finish": "--json",
    "perf trial status": "--json",
    "perf trial abort": "--reason 'hướng sai'",
    "perf trial log": "--check",
    "incident check": "docs/incidents/INC-007.md --json",
    "stats": "",
    "app": "--port 8765 --no-open",
}

INSTALL_EXAMPLES = (  # `install.py --help`
    "../so-ghi-chu --new --pack web-api-ts --idea 'Sổ ghi chú cho nhóm'",
    "../shop --with-github --plan",
    "../shop --with-github --no-git-hooks --write-plan ke-hoach.json",
    "../shop --apply-plan ke-hoach.json",
    "../shop --recover",
)


def leaves(parser: argparse.ArgumentParser, path: str = "") -> Iterator[tuple[str, argparse.ArgumentParser]]:
    """(đường lệnh, parser) của mọi lệnh lá; lệnh có lệnh con thì chỉ duyệt con."""
    groups = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    if not groups:
        yield path, parser
    for group in groups:
        for name, child in group.choices.items():
            yield from leaves(child, f"{path} {name}".lstrip())


def attach(parser: argparse.ArgumentParser) -> None:
    """Đặt `ví dụ:` lên đầu phần mô tả của mỗi lệnh lá có hàng trong bảng (PRF-CLI-002: ví dụ đứng trước cờ). Nhóm lệnh mượn
    ví dụ đầu tiên của lệnh con."""
    _attach(parser, "")


def _attach(leaf: argparse.ArgumentParser, path: str) -> str:
    """Gắn cho `leaf` và mọi lệnh con; trả dòng ví dụ của nó, rỗng khi không có."""
    groups = [a for a in leaf._actions if isinstance(a, argparse._SubParsersAction)]
    inner = [_attach(child, f"{path} {name}".lstrip()) for g in groups for name, child in g.choices.items()]
    tail = EXAMPLES.get(path)
    line = next(filter(None, inner), "") if tail is None else f"xt.py {path} {tail}".rstrip()
    if path and line:
        leaf.description = "\n\n".join(filter(None, (f"ví dụ:\n  {line}", leaf.description)))
        leaf.formatter_class = argparse.RawDescriptionHelpFormatter
    return line
