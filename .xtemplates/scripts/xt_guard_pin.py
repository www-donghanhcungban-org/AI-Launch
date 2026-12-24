"""Dòng ghim bytecode của guard (ADR-0190): `guard_run` trong `.claude/hooks/_lib.sh` chỉ chạy bytecode có băm nằm trong khối
`PINS` của chính tệp đó.

Ở repo khung, khối rỗng hoặc có đúng một dòng cho mỗi bản Python khung hỗ trợ, ghi cho `guard.py` hiện tại: `write` điền lúc cắt
bản, `drop` làm rỗng khi sửa guard, `check` dựng lại để so (CI), `release-check` đòi có. `warm` do `session-start.sh` gọi, đổ kho
bytecode ở máy. Kho không cần đáng tin: hook băm lại đúng những byte nó sắp nạp.

Bytecode luôn dựng trong một tiến trình Python sạch bằng `BUILD`. Chạy: `python3 scripts/xt_guard_pin.py write|check|drop|warm`.
Chỉ stdlib."""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import ModuleType

PYTHONS = ("3.13", "3.14", "3.15")  # mỗi bản một dòng ghim, đúng thứ tự này
GUARD = ".claude/hooks/guard.py"
LIB = ".claude/hooks/_lib.sh"
BEGIN, END = '\n# guard-pin: begin\nPINS = """\n', '"""\n# guard-pin: end\n'
ROW_RE = re.compile(r"cpython-(3)(\d\d)-[0-9a-f]{8}-O0 [1-9]\d{0,7} [0-9a-f]{64} [0-9a-f]{64}\n")
KEEP_SECONDS = 30 * 86400  # bytecode không phiên nào dùng lâu hơn thế thì xoá khỏi kho
STORED_RE = re.compile(r"(?:[0-9a-f]{64}|\.tmp-[a-z0-9_]{8})\.bin")  # tên do `put` đặt
MINE = f"{sys.version_info[0]}.{sys.version_info[1]}"
# Cờ y như hook. `-I` bỏ mọi biến PYTHON*: PYTHONNODEBUGRANGES làm đổi bytecode.
FLAGS = ("-X", "utf8", "-I", "-S", "-B")
# Khoá Python, cách biên dịch và cách băm phải khớp `guard_run` (test chạy cả hai trên mọi bản Python có ở máy).
BUILD = """import marshal, sys
from _frozen_importlib_external import MAGIC_NUMBER
from _sha2 import sha256
raw = sys.stdin.buffer.read()
blob = marshal.dumps(compile(raw, "guard.py", "exec", dont_inherit=True))
key = f"{sys.implementation.cache_tag}-{MAGIC_NUMBER.hex()}{getattr(sys, 'abiflags', '')}-O{sys.flags.optimize}"
src = sha256(raw).hexdigest()
row = f"{key} {len(blob)} {src} {sha256(f'{key} {src} '.encode() + blob).hexdigest()}"
sys.stdout.buffer.write(row.encode() + b"\\n" + blob)
"""


class PinError(Exception):
    """Khối ghim sai, hoặc không dựng lại được để đối chiếu."""


def split(root: Path) -> tuple[str, str, str]:
    """`_lib.sh` tách thành (phần trước, các dòng ghim, phần sau)."""
    before, begin, rest = (root / LIB).read_bytes().decode().partition(BEGIN)
    rows, end, after = rest.partition(END)
    if not end or BEGIN in after or END in after:
        raise PinError("không có đúng một khối `PINS` giữa hai dấu mốc guard-pin")
    return before + begin, rows, end + after


def by_version(rows: str) -> dict[str, str]:
    """Bản Python → dòng ghim (cả xuống dòng); chỗ không đúng dạng thì bỏ qua."""
    return {f"{m[1]}.{m[2]}": m[0] for m in ROW_RE.finditer(rows)}


def canonical(rows: str, source: bytes) -> dict[str, str]:
    lines = by_version(rows)
    if tuple(lines) != PYTHONS or "".join(lines.values()) != rows:
        raise PinError(f"phải có đúng một dòng cho mỗi bản CPython {', '.join(PYTHONS)}, không thêm gì khác")
    if {line.split()[2] for line in lines.values()} != {hashlib.sha256(source).hexdigest()}:
        raise PinError("ghi cho một guard.py khác")
    return lines


def pinned(root: Path) -> dict[str, str]:
    """Khối ghim của repo khung: {} khi rỗng; không thì phải đúng dạng chuẩn và ghi cho `guard.py` hiện tại. Chưa dựng lại."""
    rows = split(root)[1]
    return canonical(rows, (root / GUARD).read_bytes()) if rows else {}


def build(python: str, source: bytes) -> tuple[str, bytes]:
    """(dòng ghim cả xuống dòng, bytecode) do trình `python` dựng trong một tiến trình mới."""
    r = subprocess.run([python, *FLAGS, "-c", BUILD], input=source, capture_output=True, timeout=120, check=False)
    if r.returncode:
        raise PinError(f"{python} không biên dịch được guard.py: {r.stderr.decode('utf-8', 'replace').strip()[-300:]}")
    line, _, blob = r.stdout.partition(b"\n")
    return f"{line.decode()}\n", blob


def python_for(version: str) -> str | None:
    """Trình Python của bản `version`: chính tiến trình này, hoặc `python<version>` trên PATH."""
    return sys.executable if version == MINE else shutil.which(f"python{version}")


def rebuild(source: bytes) -> dict[str, str]:
    """Dòng ghim dựng lại cho từng bản có ở máy."""
    return {v: build(python, source)[0] for v in PYTHONS if (python := python_for(v))}


def write(root: Path) -> str:
    before, _, after = split(root)
    source = (root / GUARD).read_bytes()
    rows = "".join(rebuild(source).values())
    canonical(rows, source)  # thiếu bản nào, hay `python3.13` là bản khác, thì dừng ở đây
    (root / LIB).write_bytes((before + rows + after).encode())
    return f"đã ghim guard.py cho CPython {', '.join(PYTHONS)} trong {LIB}"


def drop(root: Path) -> str:
    before, _, after = split(root)
    (root / LIB).write_bytes((before + after).encode())
    return f"khối ghim trong {LIB} đã rỗng: hook biên dịch guard.py từ nguồn"


def check(root: Path, everything: bool = False) -> str:
    """`everything` (CI): mọi bản Python phải dựng lại được. Khối rỗng thì đạt."""
    want = pinned(root)
    if not want:
        return "khối ghim rỗng: hook biên dịch guard.py từ nguồn"
    built = rebuild((root / GUARD).read_bytes())
    if wrong := [v for v, line in built.items() if line != want[v]]:
        raise PinError(f"bytecode của CPython {', '.join(wrong)} không trùng khi dựng lại từ guard.py")
    unseen = ", ".join(v for v in PYTHONS if v not in built)
    if unseen and everything:
        raise PinError(f"thiếu CPython {unseen} trên PATH nên chưa dựng lại đủ")
    return "dòng ghim đúng cho guard.py hiện tại" + (f"; chưa dựng lại cho CPython {unseen}" if unseen else "")


# --- Kho bytecode ở máy ---


def store() -> Path:
    """Kho bytecode ở máy, cùng chỗ `guard_run` đọc."""
    home = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return Path(home, "x-templates", "guard")


def _stored(path: Path, row: str) -> bool:
    """Kho đã có đúng bytecode mà `row` ghim."""
    key, size, src, digest = row.split()
    try:
        info = path.lstat()
        fits = stat.S_ISREG(info.st_mode) and info.st_size == int(size)
        return fits and hashlib.sha256(f"{key} {src} ".encode() + path.read_bytes()).hexdigest() == digest
    except OSError:
        return False


def _prune(folder: Path, now: float) -> None:
    """Bỏ bytecode của các bản guard không còn dùng (khoảng 2,5 MB mỗi tệp). Chỉ đụng tệp thường mang tên do công cụ này đặt, và
    không đi xuyên liên kết: thư mục kho có thể trỏ vào dữ liệu của người dùng."""
    if folder.is_symlink() or folder.parent.is_symlink():
        return
    for old in folder.iterdir():
        try:
            info = old.lstat()
            if STORED_RE.fullmatch(old.name) and stat.S_ISREG(info.st_mode) and now - info.st_mtime > KEEP_SECONDS:
                old.unlink()
        except OSError:
            continue  # phiên khác vừa xoá


def put(path: Path, data: bytes) -> None:
    """Ghi nguyên tử: hook thấy tệp cũ hoặc tệp mới, không thấy tệp dở."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".bin")
    try:
        with open(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except OSError:
        os.unlink(tmp)
        raise


def warm(root: Path) -> str:
    """Đầu phiên: dựng bytecode từ nguồn, trùng dòng ghim của Python đang chạy thì mới đổ vào kho."""
    source = (root / GUARD).read_bytes()
    row = by_version(split(root)[1]).get(MINE, "")
    if hashlib.sha256(source).hexdigest() not in row.split()[2:3]:
        return "không có dòng ghim cho guard.py và Python này: hook chạy từ nguồn"
    path = store() / f"{row.split()[3]}.bin"
    if _stored(path, row):
        os.utime(path)
        return "kho đã có bytecode"
    line, blob = build(sys.executable, source)
    if line != row:
        return "Python này dựng ra bytecode khác dòng ghim: hook chạy từ nguồn"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _prune(path.parent, time.time())
    put(path, blob)
    return f"đã ghi {path}"


def release_rows(runtime: ModuleType, base: Path) -> list[dict[str, str]]:
    """Bản phát hành của khung phải mang dòng ghim đúng nguồn. Dự án đích không phát hành guard nên không có hàng này."""
    if not (base / "framework/00-method/README.md").is_file() or not (base / GUARD).is_file():
        return []
    try:
        if not pinned(base):
            raise PinError("rỗng — chạy `python3 scripts/xt_guard_pin.py write` rồi commit")
    except (PinError, OSError) as exc:
        return [runtime._release_row("guard_pin", "FAIL", f"khối ghim trong {LIB}: {exc}")]
    return [
        runtime._release_row("guard_pin", "PASS", "ghi cho guard.py hiện tại; job checks của CI dựng lại đủ ba bản")
    ]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="ví dụ:\n  python3 scripts/xt_guard_pin.py check\n  python3 scripts/xt_guard_pin.py drop\n\n"
        "Dòng ghim bytecode của guard ở repo khung (ADR-0190): write lúc cắt bản, drop khi sửa guard.py.",
    )
    ap.add_argument("action", choices=("write", "check", "drop", "warm"))
    ap.add_argument("root", nargs="?", type=Path, default=Path(__file__).resolve().parent.parent, help="gốc dự án")
    ap.add_argument("--all", action="store_true", help="check: thiếu bản Python nào để dựng lại cũng là lỗi (CI)")
    args = ap.parse_args(argv)
    try:
        if args.action == "check":
            print(check(args.root, args.all))
        else:
            print({"write": write, "drop": drop, "warm": warm}[args.action](args.root))
    except (PinError, OSError, subprocess.SubprocessError) as exc:
        print(f"✗ khối ghim trong {LIB}: {exc} — sửa guard.py thì chạy `drop`, cắt bản thì `write`", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
