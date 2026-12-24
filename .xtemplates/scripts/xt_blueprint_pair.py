"""Ghi cặp `BLUEPRINT.md` + backlog như một khối (ADR-0183 §8, T-5808): khoá giữa các tiến trình, so nguồn ngay trước khi thay,
nhật ký để lần chạy sau đưa cặp về một trạng thái nhất quán. Mô-đun không import `xt`: nhận `core` là mô-đun `xt`. Chỉ stdlib."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import re
import threading
import time
import types
from pathlib import Path
from typing import Callable, Dict, FrozenSet, Iterator, List, NamedTuple, Optional, Protocol, Set, Tuple

LOCK_TIMEOUT = 30.0  # giây chờ lượt; một lần ghép giữ khoá khoảng một giây
LOCK_POLL = 0.05
COMPOSE_ID_RE = re.compile(r"^compose_id:[ \t]*([0-9a-f]+)[ \t\r]*$", re.M)  # \r: tệp CRLF đọc nguyên văn
_HELD = (
    threading.local()
)  # thư mục luồng này đang giữ khoá: `compose` khoá từ lúc đọc cấu hình, `compose_write` gọi lồng bên trong


class Core(Protocol):
    """Phần của `xt` mà nhóm này dùng; test AST ở `test_ops_setup_edges` giữ khớp hai phía."""

    _NO_LOCK_ERRNOS: FrozenSet[int]
    _fcntl: Callable[[], Optional[types.ModuleType]]
    write_atomic: Callable[..., None]


class PairError(ValueError):
    """Không ghi được cặp tệp một cách an toàn: khoá bận hay không hỗ trợ, nguồn vừa bị sửa, nhật ký không dùng được."""


class Row(NamedTuple):
    """Một tệp trong nhật ký: nội dung trước (None: chưa có tệp) và nội dung sẽ ghi."""

    name: str
    old: Optional[str]
    new: str


def journal_path(out: Path) -> Path:
    """Nhật ký nằm cạnh cặp tệp, chỉ tồn tại trong lúc ghi hoặc sau khi tiến trình chết giữa chừng."""
    return out.with_name(f".{out.name}.compose.json")


def _compose_id(text: Optional[str]) -> str:
    m = COMPOSE_ID_RE.search((text or "").split("\n---", 1)[0])
    return m[1] if m else ""


def pair_problem(out: Path, main: str, backlog: Optional[str]) -> str:
    """Vì sao cặp tệp không phải của cùng một lần ghép, hoặc "". `backlog` None: tệp chính không có backlog để so. Cả hai không ghi
    `compose_id` (định dạng 1) thì không có gì để so; chỉ một bên ghi là hai lần ghép khác nhau."""
    if journal_path(out).exists():
        return f"lần ghép trước của {out.name} dừng giữa chừng (còn {journal_path(out).name}) — chạy lại `compose --refresh`"
    if backlog is not None and _compose_id(main) != _compose_id(backlog):
        return (
            f"{out.name} và backlog của nó thuộc hai lần ghép khác nhau (`compose_id` lệch): có thể đã mất trạng thái"
        )
    return ""


def _read(path: Path) -> Optional[str]:
    """Nội dung nguyên văn (không dịch xuống dòng); chưa có tệp → None."""
    try:
        return path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None


def snapshot(*paths: Path) -> Dict[Path, Optional[bytes]]:
    """Nội dung các tệp ở đúng lúc bắt đầu đọc, để `replace_pair` so lại ngay trước khi thay."""
    return {p: p.read_bytes() if p.exists() else None for p in paths}


def _require_same(before: Dict[Path, Optional[bytes]]) -> None:
    now = snapshot(*before)
    changed = [p.name for p in before if now[p] != before[p]]
    if changed:
        raise PairError(f"{', '.join(changed)} vừa bị sửa trong lúc ghép — chưa ghi gì; chạy lại lệnh")


def _put(core: Core, path: Path, text: Optional[str]) -> None:
    """Đưa tệp về đúng `text` (None: xoá), đẩy xuống đĩa trước khi bước tiếp để mất điện không đảo thứ tự."""
    if text is None:
        path.unlink(missing_ok=True)
    else:
        core.write_atomic(path, text, keep_mode=True)
        _sync(path)
    with contextlib.suppress(OSError):  # có hệ tệp không cho fsync thư mục
        _sync(path.parent)


def _sync(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)  # tệp giữ quyền cũ, có thể là chỉ đọc
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _digest(rows: List[Row]) -> str:
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode("utf-8")).hexdigest()


def _load(journal: Path, allowed: List[str]) -> List[Row]:
    """Các dòng của nhật ký; hỏng, sai băm hay trỏ tệp khác → PairError, không đoán."""
    try:
        raw = json.loads(journal.read_bytes())
        rows = [Row(*r) for r in raw["files"]]
        good = raw["schema"] == 1 and raw["sha256"] == _digest(rows) and all(r.name in allowed for r in rows)
    except (ValueError, KeyError, TypeError):
        good = False
    if not good:
        raise PairError(
            f"nhật ký {journal} hỏng nên không biết cặp tệp đang ở đâu — chưa đổi gì. So hai tệp với git, rồi xoá nhật ký"
        )
    return rows


def _side(row: Row, now: Optional[str]) -> Tuple[Set[str], bool]:
    """(phía mà nội dung hiện tại thuộc về trong `old`/`new`, tệp còn nguyên hay đã bị sửa tay sau khi dừng). Tệp đã sửa thì
    nhận phía theo `compose_id`: hai phía cùng ID → cả hai; không khớp phía nào → rỗng."""
    if now in (row.old, row.new):
        return {"new" if now == row.new else "old"}, True
    texts = {"old": row.old, "new": row.new}
    return {g for g, t in texts.items() if None not in (now, t) and _compose_id(t) == _compose_id(now)}, False


def _settle(core: Core, folder: Path, rows: List[Row], goals: Tuple[str, ...]) -> str:
    """Đưa mọi tệp về cùng một phía theo thứ tự ưu tiên `goals` và trả phía đó; chỉ ghi đè tệp chưa ai sửa từ lúc dừng. Có tệp
    đã sửa mà hai phía cùng `compose_id`: cặp vốn cùng một lần ghép, để nguyên và trả "". Không xếp được → PairError, không
    đổi gì."""
    sides = {r: _side(r, _read(folder / r.name)) for r in rows}
    if any(len(at) == 2 for at, _ in sides.values()):
        return ""
    for goal in goals:
        other = [r for r in rows if goal not in sides[r][0]]
        if all(sides[r][1] for r in other):
            for r in other:
                _put(core, folder / r.name, r.new if goal == "new" else r.old)
            return goal
    raise PairError(
        f"{', '.join(r.name for r in rows)} bị sửa sau khi lần ghép trước dừng giữa chừng, không tự ghép lại được — "
        f"chưa đổi gì. So hai tệp với git, sửa về cùng một lần ghép rồi xoá {journal_path(folder / rows[0].name).name}"
    )


def _recover(core: Core, out: Path, names: List[str]) -> str:
    """Dọn dấu vết của lần ghép chết giữa chừng; trả câu báo hoặc ""."""
    journal = journal_path(out)
    tmp = re.compile(rf"\.(?:{'|'.join(map(re.escape, (*names, journal.name)))})\.[a-z0-9_]{{8}}\.tmp")
    for p in [p for p in out.parent.iterdir() if tmp.fullmatch(p.name)]:  # tệp tạm của `write_atomic` khi bị giết
        p.unlink(missing_ok=True)
    if not journal.exists():
        return ""
    rows = _load(journal, names)
    goal = _settle(core, out.parent, rows, ("new", "old"))
    _put(core, journal, None)
    what = {"new": "đã hoàn tất", "old": "đã quay lại bản trước của", "": "đã được sửa tay sau đó, giữ nguyên"}[goal]
    return f"lần ghép trước dừng giữa chừng — {what} {', '.join(r.name for r in rows)}"


def _flock(core: Core, fd: int, folder: Path) -> None:
    fc = core._fcntl()
    if fc is None:
        raise PairError(
            "không có fcntl nên không khoá được — chưa ghi gì; chạy trong Linux, macOS hoặc WSL2 (ADR-0054)"
        )
    deadline = time.monotonic() + LOCK_TIMEOUT
    while True:
        try:
            fc.flock(fd, fc.LOCK_EX | fc.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise PairError(f"tiến trình khác đang ghép ở {folder} quá {LOCK_TIMEOUT:g} s — chưa ghi gì") from None
            time.sleep(LOCK_POLL)
        except OSError as exc:
            if exc.errno not in core._NO_LOCK_ERRNOS | {errno.EBADF}:  # EBADF: NFS không khoá được thư mục
                raise
            raise PairError(f"hệ tệp của {folder} không hỗ trợ flock — chưa ghi gì (ADR-0054)") from exc


@contextlib.contextmanager
def pair_lock(core: Core, out: Path, backlog: Path) -> Iterator[str]:
    """Giữ lượt ghi cặp tệp: `flock` trên chính thư mục chứa chúng, nên không có tệp khoá nào để lại. Lấy được khoá thì khôi phục
    lần ghép chết giữa chừng (câu báo trả qua `as`). Gọi lồng trong cùng luồng thì không khoá lại."""
    folder = out.parent
    made = [d for d in (folder, *folder.parents) if not d.exists()]
    folder.mkdir(parents=True, exist_ok=True)
    key = folder.resolve()
    held = _HELD.__dict__.setdefault("folders", set())
    if key in held:
        yield ""
        return
    fd = os.open(folder, os.O_RDONLY)
    try:
        _flock(core, fd, folder)
        held.add(key)
        yield _recover(core, out, [out.name, backlog.name])
    finally:
        held.discard(key)
        os.close(fd)
        for d in made:  # lệnh lỗi thì không để lại thư mục rỗng vừa tạo
            with contextlib.suppress(OSError):
                d.rmdir()


def replace_pair(core: Core, before: Dict[Path, Optional[bytes]], new: Dict[Path, str]) -> None:
    """Thay các tệp `new` thành một khối. `before`: `snapshot` lúc đọc, tệp đầu là tệp chính. Có tệp nào khác `before` → PairError,
    chưa ghi gì. Lỗi giữa chừng → trả lại nội dung cũ rồi ném tiếp; không trả lại được hoặc tiến trình chết → nhật ký còn đó
    cho lần sau (`pair_lock`)."""
    _require_same(before)
    rows = [Row(p.name, None if (b := before[p]) is None else b.decode("utf-8"), text) for p, text in new.items()]
    rows = [r for r in rows if r.old != r.new]
    if not rows:
        return
    folder, journal = next(iter(before)).parent, journal_path(next(iter(before)))
    record = {"schema": 1, "sha256": _digest(rows), "files": rows}
    tried: List[Row] = []
    try:
        _put(core, journal, json.dumps(record, ensure_ascii=False))
        for r in rows:
            _require_same({folder / r.name: before[folder / r.name]})
            tried.append(r)
            _put(core, folder / r.name, r.new)
    except BaseException:
        _settle(core, folder, tried, ("old",))
        _put(core, journal, None)
        raise
    _put(core, journal, None)
