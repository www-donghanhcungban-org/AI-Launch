"""Mã UI chép vào repo có ghi nguồn, license không hạn chế (`xt.py vendor-check`, CMP-LIC-022).

Dời khỏi `xt.py` theo ADR-0090 (phần vendor-check của T-5829). Mô-đun lá: không import `xt`, nhận lõi `xt` làm `core`; `xt.py` giữ lại tên cũ
của các hàm. Chỉ stdlib."""

from __future__ import annotations

import argparse
import fnmatch
import json
import posixpath
import re
from pathlib import Path
from types import ModuleType
from typing import Any, Dict, List, Set, Tuple

VENDOR_DIRS = ("vendor", "third_party", "third-party", "external")
# Khớp NGUYÊN tên file: `LICENSE`, `LICENSE-MIT`, `license-apache.txt`, `COPYING.LESSER`, `THIRD-PARTY-NOTICES`,
# `LICENSES.chromium.html`, `SOURCE.md`… (từ khoá đứng riêng giữa các dấu `-_.`). Đuôi file là danh sách CHO PHÉP
# (tài liệu, hoặc đoạn viết hoa/số như `.LESSER`, `-2.0`), không phải danh sách đuôi mã bị cấm: `data_source.c`,
# `license_header.h`, `notice.less`, `license.svg`, `source.map`, `SourceSelect.tsx`, `LICENSE.d.ts` không phải file ghi
# nguồn (AUD-XFEAT-007, review #162 ×2).
VENDOR_NOTICE_RE = re.compile(
    r"(?:[a-z0-9]+[-_.])*(?:licen[cs]es?|copying|notices?|sources?|origins?)(?:[-_.][a-z0-9]+)*"
    r"|readme\.vendor(?:\.(?:md|txt))?",
    re.I,
)
VENDOR_DOC_EXT_RE = re.compile(r"md|markdown|txt|rst|adoc|html?", re.I)


def vendor_notice_name(name: str) -> bool:
    if not VENDOR_NOTICE_RE.fullmatch(name):
        return False
    _stem, dot, ext = name.rpartition(".")
    return not dot or bool(VENDOR_DOC_EXT_RE.fullmatch(ext)) or ext.isupper() or ext.isdigit()


VENDOR_RISKY_RE = re.compile(
    r"Commons Clause|Non-?Commercial|\bCC[- ]BY(?:[- ]SA)?[- ]NC\b|Fair Use License|Tailwind (?:Plus|UI) License"
    r"|\bBUSL\b|\bSSPL\b|Elastic License",
    re.I,
)
VENDOR_SOURCE_RE = re.compile(
    r"(SOURCE|ORIGIN)S?(\.\w+)?", re.I
)  # file ghi nguồn tự viết: phải có `License:` và URL nguồn
SKILLS_DIR = ".claude/skills"  # skill chép từ kho khác (UX-DS-022); skill của khung (manifest) và `--own` được bỏ qua
HARNESS_MANIFEST = ".xtemplates/harness.sha256.json"
NPM_ALIAS_RE = re.compile(r"npm:((?:@[^/@]+/)?[^@]+)")
VENDOR_READ_BYTES = 16384
NPM_DEP_KEYS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")


def _vendor_notices(d: Path) -> List[Path]:
    try:
        return sorted(p for p in d.iterdir() if p.is_file() and vendor_notice_name(p.name))
    except OSError:  # symlink treo, không đủ quyền: không có file ghi nguồn đọc được
        return []


def _read_head(p: Path) -> str:
    with p.open("rb") as fh:
        return fh.read(VENDOR_READ_BYTES).decode("utf-8", "replace")


def _harness_skills(base: Path) -> Set[str]:
    """Tên skill do khung cài (`.claude/skills/<tên>/…` trong manifest của `install.py`) — không phải mã vendor."""
    try:
        files = json.loads((base / HARNESS_MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    prefix = f"{SKILLS_DIR}/"
    return {k[len(prefix) :].split("/")[0] for k in files if isinstance(files, dict) and k.startswith(prefix)}


def vendor_dir_problems(base: Path, name: str, own: Set[str]) -> List[str]:
    """Mỗi mục trong thư mục vendor phải có LICENSE/NOTICE/SOURCE (hoặc có file ở chính thư mục vendor cho file lẻ) và
    văn bản license không mang điều khoản hạn chế (Commons Clause, phi thương mại, Fair Use, BUSL, SSPL…). `own`: mục tự
    viết, không phải vendor (bỏ qua)."""
    root = base / name
    if not root.is_dir():
        return []
    shared = _vendor_notices(root)
    out: List[str] = []
    for child in sorted(root.iterdir()):
        if child in shared or child.name in own or child.name.startswith("."):  # `.gitkeep`/`.DS_Store` (AUD-XFEAT-009)
            continue
        notices = _vendor_notices(child) if child.is_dir() else shared
        if not notices:
            out.append(f"{name}/{child.name}: không có LICENSE/NOTICE/SOURCE ghi nguồn và license của mã vendor")
    for note in sorted(
        {p for c in root.iterdir() if c.is_dir() and c.name not in own for p in _vendor_notices(c)} | set(shared)
    ):
        hit = VENDOR_RISKY_RE.search(_read_head(note))
        if hit:
            out.append(
                f"{note.relative_to(base)}: license có điều khoản hạn chế ('{hit.group(0)}') — rà trước khi dùng"
            )
    return out


def vendor_source_gaps(base: Path, name: str, own: Set[str]) -> List[str]:
    """File SOURCE/ORIGIN tự viết thiếu dòng `License:` hoặc URL nguồn — cảnh báo (exit 1 khi `--strict`)."""
    root = base / name
    if not root.is_dir():
        return []
    notes = [n for c in sorted(root.iterdir()) if c.is_dir() and c.name not in own for n in _vendor_notices(c)]
    out = []
    for note in [*_vendor_notices(root), *notes]:
        text = _read_head(note) if VENDOR_SOURCE_RE.fullmatch(note.name) else ""
        if text and not (
            re.search(r"^\s*[-*]?\s*[*_]*License[*_]*\s*:", text, re.I | re.M) and re.search(r"https?://", text)
        ):
            out.append(
                f"{note.relative_to(base)}: ghi nguồn thiếu dòng `License:` hoặc URL repo gốc (kèm commit, ngày)"
            )
    return out


def _package_jsons(base: Path) -> List[Path]:
    """`package.json` ở gốc và hai cấp dưới (apps/*, packages/*), bỏ `node_modules`/`.git`."""
    found = [base / "package.json", *sorted(base.glob("*/package.json")), *sorted(base.glob("*/*/package.json"))]
    return [p for p in found if p.is_file() and not {"node_modules", ".git"} & set(p.relative_to(base).parts)]


def _npm_deps(files: List[Path]) -> Set[str]:
    """Tên gói trong mọi nhóm phụ thuộc; bí danh `"x": "npm:preline@3"` tính theo gói thật."""
    names: Set[str] = set()
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for k in NPM_DEP_KEYS:
            for n, v in (data.get(k) if isinstance(data.get(k), dict) else {}).items():
                alias = NPM_ALIAS_RE.match(str(v))
                names |= {n, alias.group(1)} if alias else {n}
    return names


def vendor_watch_hits(base: Path, entries: List[Dict[str, Any]], dirs: Tuple[str, ...]) -> List[Dict[str, Any]]:
    """Mục trong danh sách theo dõi (`ui-vendor-watchlist.json`) xuất hiện trong `package.json` (tên gói, kể cả bí danh
    `npm:`) hoặc trong văn bản ghi nguồn: `package.json`, NOTICE/LICENSE/SOURCE ở gốc và trong thư mục vendor — không đọc
    mã vendor (chậm, và nhắc tên một thư viện trong mã không phải là dùng nó)."""
    pkgs = _package_jsons(base)
    deps = _npm_deps(pkgs)
    texts = [*pkgs, *_vendor_notices(base)]
    for d in dirs:
        root = base / d
        if root.is_dir():
            texts += _vendor_notices(root) + [
                n for c in sorted(root.iterdir()) if c.is_dir() for n in _vendor_notices(c)
            ]
    blob = "\n".join(_read_head(p) for p in texts)
    hits = []
    for e in entries:
        pkg = next((n for n in deps for pat in e.get("npm", []) if fnmatch.fnmatchcase(n, pat)), "")
        pat_text = next((t for t in e.get("text", []) if re.search(t, blob, re.I)), "")
        if pkg or pat_text:
            hits.append({**e, "found": pkg or pat_text})
    return hits


def cmd_vendor_check(core: ModuleType, args: argparse.Namespace) -> int:
    base = core.project_dir()
    watchlist: Path = core.VENDOR_WATCHLIST  # test và bản cài đổi đường này trên `xt`
    asked = tuple(d.strip() for d in args.dirs.split(",") if d.strip()) if args.dirs else VENDOR_DIRS
    outside = [d for d in asked if not (base / d).resolve().is_relative_to(base.resolve())]
    dirs = tuple(posixpath.normpath(d) for d in asked if d not in outside)
    allowed = {a.strip().lower() for a in (args.allow or "").split(",") if a.strip()}
    own_names = {o.strip() for o in (args.own or "").split(",") if o.strip()}
    own = {d: own_names | (_harness_skills(base) if d == SKILLS_DIR else set()) for d in dirs}
    watch = json.loads(watchlist.read_text(encoding="utf-8")) if watchlist.is_file() else {"entries": []}
    problems = [p for d in dirs for p in vendor_dir_problems(base, d, own[d])]
    hits = [h for h in vendor_watch_hits(base, watch["entries"], dirs) if h["name"].lower() not in allowed]
    errors = [f"--dirs {d}: nằm ngoài dự án" for d in outside] + problems
    errors += [f"{h['name']} ({h['license']}): {h['why']}" for h in hits if h["level"] == "deny"]
    warns = [f"{h['name']} ({h['license']}): {h['why']}" for h in hits if h["level"] != "deny"]
    warns += [g for d in dirs for g in vendor_source_gaps(base, d, own[d])]
    if args.json:
        print(
            json.dumps({"errors": errors, "warnings": warns, "checked": watch.get("checked", "")}, ensure_ascii=False)
        )
    else:
        print("\n".join([*(f"✗ {e}" for e in errors), *(f"⚠ {w}" for w in warns)]) or "✓ vendor UI: không vấn đề.")
    return 1 if errors or (warns and args.strict) else 0
