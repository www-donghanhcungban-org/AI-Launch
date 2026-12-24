#!/usr/bin/env bash
# auto-format.sh — PostToolUse hook (matcher: Edit|Write|MultiEdit).
# Format ĐÚNG file vừa sửa qua dev-task.sh format-file của khung (tự dò formatter theo stack).
# No-op an toàn khi không có formatter. Luôn exit 0. Output của formatter bị bỏ; riêng dòng dev-task báo đã khôi phục
# file (GO-NO-GO, JSON) thì đưa vào ngữ cảnh — stderr của exit 0 không tới agent (AUD-HAR-399).
set -uo pipefail
. "$(dirname "$0")/_lib.sh"

payload="$(cat)"
path="$(json_field "$payload" tool_input.file_path)"
[ -n "$path" ] || exit 0
# Bản của khung trước (như `xt_py`): dự án đích có `scripts/dev-task.sh` riêng trùng tên thì không bị gọi (AUD-HAR-049).
for g in "$XT_ROOT/.xtemplates/scripts/dev-task.sh" "$XT_ROOT/scripts/dev-task.sh"; do
  [ -x "$g" ] || continue
  err="$(mktemp 2>/dev/null)" || err=""
  "$g" format-file "$path" >/dev/null 2>"${err:-/dev/null}" || true
  if [ -n "$err" ]; then
    # tệp thay vì `$(…)`: tiến trình nền của formatter giữ stderr không làm hook chờ
    note="$(grep -E '^\[dev-task\].*(khôi phục bản trước|không khôi phục được GO-NO-GO)' "$err" 2>/dev/null)"
    rm -f -- "$err"
    [ -n "$note" ] && context_output PostToolUse "$note"
  fi
  break
done
exit 0
