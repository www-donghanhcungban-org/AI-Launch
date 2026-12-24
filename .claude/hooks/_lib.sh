#!/usr/bin/env bash
# _lib.sh — hàm dùng chung cho hook của khung X-Templates. Nguồn (source) từ hook khác.
# Chỉ dùng bash + python3. Hook phụ trợ lỗi thì bỏ qua, không kẹt phiên; hook guard không xét được thì `fence.sh` quyết
# (chặn trừ lệnh chỉ đọc và lệnh khôi phục, ADR-0185).

XT_ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"

# Đường dẫn xt.py: dự án đích cài khung vào .xtemplates/, còn repo khung thì ở scripts/.
xt_py() {
  for p in "$XT_ROOT/.xtemplates/scripts/xt.py" "$XT_ROOT/scripts/xt.py"; do
    [ -f "$p" ] && { printf '%s' "$p"; return 0; }
  done
  return 1
}

# Chạy file Python của khung như module (`main()`), sys.path[0] = thư mục của file như khi chạy script (không lấy cwd).
# `-I` (cách ly): bỏ biến PYTHON*, user-site (`usercustomize.py`) và cwd — mã agent đặt ở đó không chạy trước guard
# (AUD-SEC-065). `-B`: Python không ghi bytecode (không đẻ `__pycache__` cạnh hook). KHÔNG cache bytecode: biên dịch từ
# nguồn mỗi lần — thư mục agent ghi được không thể tin (header pyc checked-hash tính được từ nguồn công khai, phần
# marshal không ai kiểm — AUD-SEC-074, review PR #182). Ngoại lệ duy nhất là `guard_run` dưới đây, có băm ghim. Bộ nạp giống hệt
# `PY_LOADER` của guard.py (test so). `-X utf8` ở mọi python3 dưới đây: Python trước 3.15 trên Windows đọc stdin và in theo
# bảng mã của máy, gặp chữ Việt thì ném lỗi trước khi luật nào chạy (ADR-0185).
py_run() { # $1=đường dẫn .py (có main()) $2…=đối số
  python3 -X utf8 -I -S -B -c 'import sys
p = sys.argv[1]
d, _, f = p.rpartition("/")
sys.path.insert(0, d or ".")
code = compile(open(p, "rb").read(), p, "exec", dont_inherit=True)
m = type(sys)(f[:-3])
m.__file__ = p
sys.modules[m.__name__] = m
sys.argv = sys.argv[1:]
exec(code, m.__dict__)
sys.exit(m.main())
' "$@"
}

# Như `py_run`, chỉ cho guard.py: biên dịch nó tốn hơn 400 ms mỗi lời gọi (ADR-0190). Bytecode trong kho ở máy chỉ được chạy
# khi băm của đúng những byte sắp nạp, cùng khoá Python và băm nguồn vừa đọc, khớp một dòng của `PINS`. Kho không cần đáng tin:
# mọi lệch, thiếu, hỏng → biên dịch từ nguồn. `PINS` rỗng, hoặc do `scripts/xt_guard_pin.py write` ở repo khung ghi lúc cắt bản
# (CI dựng lại); dự án sửa guard.py thì cứ để nguyên, dòng không khớp nguồn không có hiệu lực. Không chạy tiến trình con, không
# đụng stdin trước guard: payload nằm ở đó. Thư viện nạp trước khi chèn thư mục hook vào sys.path. Khoá và cách băm phải khớp
# `BUILD` ở scripts/xt_guard_pin.py.
guard_run() { # $1=đường dẫn guard.py $2…=đối số
  python3 -X utf8 -I -S -B -c 'import sys
# guard-pin: begin
PINS = """
cpython-313-f30d0d0a-O0 2062189 98bb6a26e0995e52c97c988cd569e122ed8596fcabe8b055666a7e8232f147be 5e808b87c661b259a723c44aca46b43338465ffceb6770f541d3349ef7fd036a
cpython-314-2b0e0d0a-O0 2426999 98bb6a26e0995e52c97c988cd569e122ed8596fcabe8b055666a7e8232f147be 7d6129fc4307a9ddb4868922caebbf286e8c7005437165f01fec756e74903c40
cpython-315-520e0d0a-O0 2472974 98bb6a26e0995e52c97c988cd569e122ed8596fcabe8b055666a7e8232f147be 7034031689e4f88332b343114448f10b49c8640d2099258c9fd5db7b9fb66892
"""
# guard-pin: end
def read(path, size):
    flags = os.O_RDONLY
    for n in ("O_NONBLOCK", "O_NOFOLLOW", "O_BINARY"):
        flags |= getattr(os, n, 0)
    if os.lstat(path).st_mode >> 12 != 8:
        raise OSError
    with open(os.open(path, flags), "rb") as h:
        return h.read(size + 1)
p = sys.argv[1]
d, _, f = p.rpartition("/")
raw = open(p, "rb").read()
code = None
try:
    import marshal, os
    from _frozen_importlib_external import MAGIC_NUMBER
    from _sha2 import sha256
    abi = getattr(sys, "abiflags", "")
    key = f"{sys.implementation.cache_tag}-{MAGIC_NUMBER.hex()}{abi}-O{sys.flags.optimize}"
    src = sha256(raw).hexdigest()
    (size, want), = [(int(r[1]), r[3]) for r in map(str.split, PINS.splitlines()) if r[:1] == [key]]
    home = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    blob = read(os.path.join(home, "x-templates", "guard", want + ".bin"), size)
    if sha256(f"{key} {src} ".encode() + blob).hexdigest() == want:
        code = marshal.loads(blob)
except Exception:
    pass
sys.path.insert(0, d or ".")
code = code or compile(raw, p, "exec", dont_inherit=True)
m = type(sys)(f[:-3])
m.__file__ = p
sys.modules[m.__name__] = m
sys.argv = sys.argv[1:]
exec(code, m.__dict__)
sys.exit(m.main())
' "$@"
}

# Chạy guard.py một lần, đặt XG_DECISION XG_REASON XG_COMMIT XG_NO_VERIFY XG_COMMIT_DIR XG_COMMIT_ALONE XG_FAILED XG_PWSH_LOST (định dạng `nul` của guard.py) — không
# sinh thêm tiến trình python để tách trường. Trả 1 khi guard.py không trả kết quả (lỗi cú pháp, bị kill, thiếu file).
# Gọi bằng `guard_fields <mode> <<<"$payload"` (không qua ống: ống chạy hàm trong subshell, mất biến).
# shellcheck disable=SC2034 # XG_* là kết quả cho hook đã source file này
guard_fields() { # $1=bash|edit|mcp
  local ok=""
  XG_DECISION="" XG_REASON="" XG_COMMIT="" XG_NO_VERIFY="" XG_COMMIT_DIR="" XG_COMMIT_ALONE="" XG_FAILED="" XG_PWSH_LOST=""
  {
    IFS= read -r -d '' ok
    IFS= read -r -d '' XG_DECISION
    IFS= read -r -d '' XG_REASON
    IFS= read -r -d '' XG_COMMIT
    IFS= read -r -d '' XG_NO_VERIFY
    IFS= read -r -d '' XG_COMMIT_DIR
    IFS= read -r -d '' XG_COMMIT_ALONE || true # guard cũ không có trường này: rỗng = không khẳng định (T-4013)
    IFS= read -r -d '' XG_FAILED || true       # `true` = guard ném lỗi lúc xét (ADR-0185)
    IFS= read -r -d '' XG_PWSH_LOST || true    # `true` = lệnh PowerShell mà `pwsh_plain.py` không dùng được
  } < <(CLAUDE_PROJECT_DIR="$XT_ROOT" guard_run "$(dirname "$0")/guard.py" "$1" nul 2>/dev/null)
  [ "$ok" = ok ]
}

# Đọc một trường trong payload JSON (stdin của hook) bằng python3; rỗng nếu thiếu.
json_field() { # $1=payload $2=đường dẫn dạng a.b.c
  printf '%s' "$1" | python3 -X utf8 -I -S -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(0)
for k in sys.argv[1].split("."):
    d = d.get(k) if isinstance(d, dict) else None
    if d is None:
        sys.exit(0)
sys.stdout.write(d if isinstance(d, str) else json.dumps(d, ensure_ascii=False))
' "$2" 2>/dev/null
}

# Cảnh báo của hook PreToolUse phải tới agent dù hook cho qua: stderr của exit 0 không vào ngữ cảnh (AUD-HAR-623). Hook
# gom vào XG_WARN; `pretool_decision` và `ask_strict` đưa vào `additionalContext` (stdout chỉ được một đối tượng JSON).
XG_WARN=""
warn() { # $1=nội dung
  XG_WARN="${XG_WARN:+$XG_WARN
}$1"
  echo "$1" >&2
}

# Biến chính sách gõ sai (`Strict`, `strcit`) từng bị coi như không đặt, tức nghiêng về phía lỏng (R-44). Giá trị lạ → mức
# chặt nhất của biến đó, và nói ra. `XT_*_GIVEN` giữ giá trị gốc cho hook gọi hook khác, để hook con tự báo.
# shellcheck disable=SC2034 # XT_*_GIVEN đọc ở pre-mcp-local-guard.sh
XT_POLICY_GIVEN="${XT_GUARD_POLICY:-}" XT_PHASE_GIVEN="${XT_GUARD_PHASE:-}"
case "${XT_GUARD_POLICY:-}" in
"" | default | strict) ;;
*)
  export XT_GUARD_POLICY=strict
  warn "⚠️ Biến môi trường XT_GUARD_POLICY có giá trị lạ nên khung dùng mức strict. Giá trị nhận: strict, default, hoặc bỏ trống."
  ;;
esac
case "${XT_GUARD_PHASE:-}" in
"" | harden) ;;
*)
  export XT_GUARD_PHASE=harden
  warn "⚠️ Biến môi trường XT_GUARD_PHASE có giá trị lạ nên khung dùng mức harden. Giá trị nhận: harden, hoặc bỏ trống (khi đó đọc delivery_phase ở xt.yaml)."
  ;;
esac

# In JSON quyết định PreToolUse (deny|ask|allow) kèm lý do, rồi exit 0.
pretool_decision() { # $1=deny|ask $2=lý do
  python3 -X utf8 -I -S -c '
import json, sys
out = {"hookEventName": "PreToolUse", "permissionDecision": sys.argv[1], "permissionDecisionReason": sys.argv[2]}
if sys.argv[3]:
    out["additionalContext"] = sys.argv[3]
print(json.dumps({"hookSpecificOutput": out}, ensure_ascii=False))
' "$1" "$2" "$XG_WARN" || { # python3 hỏng đúng lúc này: không in được JSON thì chặn bằng exit code
    echo "$2" >&2
    exit 2
  }
  exit 0
}

# Hook cho qua: chỉ in khi có cảnh báo. Luôn exit 0.
pretool_pass() {
  [ -n "$XG_WARN" ] && context_output PreToolUse "$XG_WARN"
  exit 0
}

# Hỏi người CHỈ khi `XT_GUARD_POLICY=strict` (hành vi cũ); mặc định cho qua để phiên không dừng chờ (ADR-0018). Luôn exit 0.
ask_strict() { # $1=lý do
  [ "${XT_GUARD_POLICY:-}" = strict ] && pretool_decision ask "$1"
  pretool_pass
}

# Khung không còn gọi. Hook từ 3.49.0 trở về trước mà dự án đã sửa thì bộ cài giữ nguyên, và chúng gọi hàm này khi guard hỏng:
# thiếu hàm là lệnh bị cấm được cho qua.
fence_closed() { # $1=lý do
  pretool_decision deny "${1#Khung cần xác nhận: }"
}

# Cắt stdin tối đa $1 byte KHÔNG cắt giữa ký tự UTF-8 (head -c từng làm hỏng tiếng Việt — AUD-HAR-011).
utf8_head() {
  python3 -X utf8 -I -S -c 'import sys; sys.stdout.write(sys.stdin.buffer.read()[: int(sys.argv[1])].decode("utf-8", "ignore"))' "$1" 2>/dev/null
}

# In JSON additionalContext cho SessionStart/UserPromptSubmit.
context_output() { # $1=hookEventName $2=nội dung
  python3 -X utf8 -I -S -c '
import json, sys
print(json.dumps({"hookSpecificOutput": {"hookEventName": sys.argv[1],
      "additionalContext": sys.argv[2]}}, ensure_ascii=False))
' "$1" "$2"
}

# Phải là dòng cuối: hook guard đòi đúng số này nên nhận ra tệp cụt và tệp cũ hơn hook (bản dự án tự sửa mà `install.py` giữ
# lại). Thêm hay đổi hàm, biến mà hook guard dùng thì tăng số ở đây và ở các hook đó.
# shellcheck disable=SC2034 # đọc ở hook đã source file này
XG_LIB=2
