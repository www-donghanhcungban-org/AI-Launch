#!/usr/bin/env bash
# pre-mcp-guard.sh — PreToolUse hook (matcher: tool MCP merge PR, bật/tắt auto-merge, ghi PR/commit). Hỏi người
# (AUD-SEC-020), trừ merge ghim `expectedHeadSha` mà `xt.py merge-check` = merge (ADR-0014). Tool bật auto-merge luôn bị
# chặn — mọi mức tự chủ, mọi PR, cả XT_GUARD_POLICY=strict; máy chỉ merge ghim head (ADR-0036).
# Quyết định ở guard.py (`mcp`); guard không xét được → `fence.sh` chặn mọi tool ở đây (ADR-0185, thay phần cho qua của
# D-057); riêng tool tắt auto-merge cho qua: auto-merge chỉ người bật được, máy phải tắt được (`pr next`/steward
# `disable-auto-merge` — ADR-0036, LOOP-STOP-005).
set -uo pipefail
fence() { # hàng rào không xét được: `fence.sh` quyết định rồi thoát (ADR-0185); tệp đó cũng thiếu thì chặn
  . "$(dirname "$0")/fence.sh" && fence_down mcp "$1"
  echo "Hàng rào của khung hỏng và thiếu .claude/hooks/fence.sh nên lời gọi bị chặn — chạy lại install.py" >&2
  exit 2
}

payload="$(cat)"
disable_re='"tool_name"[[:space:]]*:[[:space:]]*"[^"]*disable'
enable_re='"tool_name"[[:space:]]*:[[:space:]]*"[^"]*enable'
# Lối tắt chỉ khi payload có ĐÚNG MỘT khoá `"tool_name"` (khoá lồng trong `tool_input` của tool merge từng né guard —
# AUD-SEC-066); có hơn một → guard đọc `tool_name` cấp đầu từ JSON đã parse. Tên vừa có `enable` vừa có `disable`
# không được đi lối tắt: bật auto-merge luôn bị guard deny (ADR-0036).
tool_key_re='"tool_name"[[:space:]]*:'
after_first="${payload#*\"tool_name\"}"
[[ $payload =~ $disable_re ]] && ! [[ $payload =~ $enable_re ]] && ! [[ $after_first =~ $tool_key_re ]] && exit 0
XG_LIB=""
. "$(dirname "$0")/_lib.sh" && [ "$XG_LIB" = 2 ] || fence lib
command -v python3 >/dev/null 2>&1 || fence python
guard_fields mcp <<<"$payload" || fence guard
[ "$XG_FAILED" = true ] && fence rules
# deny: luật chặn thẳng (bật auto-merge — ADR-0036) hoặc chính sách ADR-0018 đổi ask nguy hiểm (ngoại lệ cứng — ADR-0019)
# thành chặn.
[ "$XG_DECISION" = "deny" ] && pretool_decision deny "$XG_REASON"
[ "$XG_DECISION" = "ask" ] && pretool_decision ask "Khung cần xác nhận: $XG_REASON"
# allow chỉ khi merge ghim `expectedHeadSha` và `xt.py merge-check` = merge cho đúng PR/repo (ADR-0014).
[ "$XG_DECISION" = "allow" ] && pretool_decision allow "Khung cho tự merge (ADR-0014) — $XG_REASON"
pretool_pass
