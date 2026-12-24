#!/usr/bin/env bash
# pre-edit-guard.sh — PreToolUse hook (matcher: Edit|Write|MultiEdit).
# Chống "làm cổng xanh bằng cách nới cấu hình" (stored 12 §3, 23 §4.3):
#  - ASK khi sửa file cấu hình cổng/CI/quyền (workflow, lint/type/coverage config, settings của harness, ruleset) —
#    ở gốc HOẶC thư mục con (monorepo), đường dẫn chuẩn hoá (./, //, .., symlink) — audit AUD-SEC-006.
#  - ASK khi sửa migration ĐÃ TỒN TẠI (migration đã áp thì không được sửa — tạo migration mới).
#  - ASK khi sửa file test ĐÃ CÓ theo hướng làm yếu bài kiểm: thêm skip/only/xfail/@flaky hoặc bớt assertion (LOOP-CI-001).
#  - DENY ghi file bí mật (.env*, *.pem, *.key, secrets/, .npmrc, .pypirc, .netrc, .envrc).
# Danh sách đường dẫn dùng chung với pre-bash-guard ở guard.py. Không xét được → `fence.sh`: chỉ còn sửa
# được tệp hook của khung.
set -uo pipefail
fence() { # hàng rào không xét được: `fence.sh` quyết định rồi thoát (ADR-0185); tệp đó cũng thiếu thì chặn
  . "$(dirname "$0")/fence.sh" && fence_down edit "$1"
  echo "Hàng rào của khung hỏng và thiếu .claude/hooks/fence.sh nên lời gọi bị chặn — chạy lại install.py" >&2
  exit 2
}
payload="$(cat)"
XG_LIB=""
. "$(dirname "$0")/_lib.sh" && [ "$XG_LIB" = 2 ] || fence lib
command -v python3 >/dev/null 2>&1 || fence python
guard_fields edit <<<"$payload" || fence guard
[ "$XG_FAILED" = true ] && fence rules
if [ "$XG_DECISION" = "deny" ] || [ "$XG_DECISION" = "ask" ]; then
  pretool_decision "$XG_DECISION" "$XG_REASON"
fi
pretool_pass
