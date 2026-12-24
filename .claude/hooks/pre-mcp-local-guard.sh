#!/usr/bin/env bash
# pre-mcp-local-guard.sh — PreToolUse hook (matcher: mọi tool MCP). Tool MCP chạy lệnh hoặc ghi tệp cục bộ đi qua đúng luật
# của Bash và Edit (ADR-0184, R-41): `mcp_local.py` đọc tham số thành payload tương đương, từng payload chạy qua
# `pre-bash-guard.sh` (gồm cổng commit) hoặc `pre-edit-guard.sh`. Hook này không có luật chặn riêng.
# Tool chỉ đọc dừng ở bộ lọc dưới đây, trước khi khởi động python (nạp guard.py tốn vài trăm ms). Bộ lọc phải là TẬP CHA
# của các khoá mà `mcp_local.py` hiểu (`tests/test_hook_matchers.py` so hai bên): khớp thừa thì chậm hơn, bỏ sót thì lọt.
# Giới hạn: tool có tên và tham số lạ vẫn lọt; ghi PR/commit ở máy chủ git là việc của `pre-mcp-guard.sh`.
set -uo pipefail

payload="$(cat)"
EXEC_RE='"(command|cmd|commands|command[_-]?line|shell[_-]?command|script)"[[:space:]]*:'
CONTENT_RE='"(contents?|(file[_-]?|new[_-]?|insert[_-]?)?text|data|new[_-]?str(ing)?|new[_-]?source|repl(ace(ment)?)?|patch|diff|code[_-]?edit|edits?|changes|operations)"[[:space:]]*:'
PATH_RE='"((file|notebook|relative|absolute|output)?[_-]?path|path[_-]?in[_-]?project|(target[_-]?)?file|file[_-]?name|uri)"[[:space:]]*:'
NAME_RE='"tool_name"[[:space:]]*:[[:space:]]*"mcp__[^"]*(delete|remove|unlink|rmdir|trash|move|rename|copy)'
ACTION_RE='"(mode|action|operation|op|type)"[[:space:]]*:[[:space:]]*"[^"]*(delete|remove|unlink|rmdir|trash|move|rename|copy)'
PATCH_RE='"(patch|diff)"[[:space:]]*:'
shopt -s nocasematch
if ! [[ $payload =~ $EXEC_RE || $payload =~ $NAME_RE || $payload =~ $ACTION_RE || $payload =~ $PATCH_RE ]]; then
  [[ $payload =~ $CONTENT_RE && $payload =~ $PATH_RE ]] || exit 0
fi
shopt -u nocasematch
fence() { # hàng rào không xét được: `fence.sh` quyết định rồi thoát (ADR-0185); tệp đó cũng thiếu thì chặn
  . "$(dirname "$0")/fence.sh" && fence_down "${2:-tool}" "$1"
  echo "Hàng rào của khung hỏng và thiếu .claude/hooks/fence.sh nên lời gọi bị chặn — chạy lại install.py" >&2
  exit 2
}
XG_LIB=""
. "$(dirname "$0")/_lib.sh" && [ "$XG_LIB" = 2 ] || fence lib
command -v python3 >/dev/null 2>&1 || fence python

done_reading="" ask="" note=""
while IFS= read -r -d '' kind && IFS= read -r -d '' item; do
  case "$kind" in
  end)
    done_reading=1
    break
    ;;
  bash) guard="$(dirname "$0")/pre-bash-guard.sh" ;;
  edit) guard="$(dirname "$0")/pre-edit-guard.sh" ;;
  # hai loại dưới cấm ở cả `strict`: việc cần làm là của agent, và lời hỏi sẽ che tệp bị cấm nằm trong lời gọi
  quote) pretool_decision deny "Bản vá có đường dẫn trong nháy không giải mã được — dùng tool Edit, hoặc viết lại tên tệp" ;;
  *) pretool_decision deny "Lời gọi MCP quá lớn hoặc đụng quá nhiều tệp hay lệnh để xét từng cái — chia nhỏ rồi gọi lại" ;;
  esac
  out="$(XT_GUARD_POLICY="$XT_POLICY_GIVEN" XT_GUARD_PHASE="$XT_PHASE_GIVEN" bash "$guard" <<<"$item")" || exit "$?" # exit 2 = cổng commit đỏ, lý do đã ở stderr
  case "$out" in
  *'"permissionDecision": "deny"'*)
    printf '%s\n' "$out"
    exit 0
    ;;
  *'"permissionDecision": "ask"'*) ask="${ask:-$out}" ;; # xét tiếp: mục sau có thể bị cấm, hay là commit phải qua cổng
  *'"permissionDecision": "allow"'*) ;; # khung không duyệt hộ lời gọi MCP: để luật quyền quyết
  *) note="${out:-$note}" ;;
  esac
done < <(py_run "$(dirname "$0")/mcp_local.py" <<<"$payload" 2>/dev/null)
[ -n "$done_reading" ] || fence reader mcp
[ -n "$ask$note" ] || pretool_pass
printf '%s\n' "${ask:-$note}"
exit 0
