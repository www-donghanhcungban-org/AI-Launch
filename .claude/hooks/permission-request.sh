#!/usr/bin/env bash
# permission-request.sh — hook PermissionRequest (command). Chạy khi Claude Code sắp hỏi quyền, cả phiên headless
# (`claude -p`): trả `hookSpecificOutput.decision` từ CÙNG quyết định có kiểu của guard.py (REC-04) — deny/allow; ask
# hoặc không phản đối → không in gì (phiên tương tác hiện hộp thoại, headless thì Claude Code deny — chiều chặt).
# Guard không xét được (mã thoát khác 0) → `fence.sh` chặn, trừ lệnh chỉ đọc và khôi phục hàng rào (ADR-0185).
set -uo pipefail
fence() { # hàng rào không xét được: `fence.sh` quyết định rồi thoát (ADR-0185); tệp đó cũng thiếu thì chặn
  . "$(dirname "$0")/fence.sh" && fence_down permission "$1"
  echo "Hàng rào của khung hỏng và thiếu .claude/hooks/fence.sh nên lời gọi bị chặn — chạy lại install.py" >&2
  exit 2
}
payload="$(cat)"
XG_LIB=""
. "$(dirname "$0")/_lib.sh" && [ "$XG_LIB" = 2 ] || fence lib
command -v python3 >/dev/null 2>&1 || fence python
out="$(CLAUDE_PROJECT_DIR="$XT_ROOT" py_run "$(dirname "$0")/guard.py" permission ok <<<"$payload" 2>/dev/null)"
case "$?" in 0) ;; 3) fence rules ;; *) fence guard ;; esac
# Dòng đầu `ok` = guard đã xét. Không có: python3 giả, guard thoát sớm, hoặc guard cũ hơn hook này (hỏi lại bằng `nul`).
case "$out" in
ok) exit 0 ;;
ok$'\n'*) out="${out#*$'\n'}" ;;
*) guard_fields bash <<<'{}' || fence guard ;;
esac
[ -z "$out" ] || printf '%s\n' "$out"
exit 0
