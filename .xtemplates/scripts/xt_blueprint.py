"""Ghép blueprint (`xt.py compose`, `POST /api/blueprint`): chọn tài liệu, dựng tệp chính và backlog, giữ trạng thái cũ
theo ID, ghi tệp (T-5805, ADR-0090). Mô-đun không import `xt`: hàm cần phần lõi nhận `core` là mô-đun `xt` do nơi gọi truyền
vào; `xt.py` giữ lại các tên cũ (`xt.compose`, `xt.carry_states`…). Chỉ stdlib."""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import posixpath
import re
import shlex
import sys
import unicodedata
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional, Protocol, Sequence, Set, Tuple

import xt_blueprint_pair as pairs


class Item(Protocol):
    id: str
    text: str


class Doc(Protocol):
    rel: str
    kind: str
    title: str
    meta: Dict[str, object]
    items: List[Item]


class Core(pairs.Core, Protocol):
    """Phần của `xt` mà nhóm ghép dùng; test AST ở `test_ops_setup_edges` giữ khớp hai phía."""

    __file__: str
    DEFAULT_FRAMEWORK: Path
    DEFAULT_SCALE: str
    FEATURE_FACTS: Tuple[str, ...]
    ITEM_RE: re.Pattern[str]
    LEVELS: Tuple[str, ...]
    LOOSE_ITEM_RE: re.Pattern[str]
    NORM_TAIL_RE: re.Pattern[str]
    STALE_NOTE_RE: re.Pattern[str]
    FRONT_BLOCK_RE: re.Pattern[str]
    _as_list: Callable[[object], List[str]]
    _blueprint_front: Callable[[Path, str], Optional[Tuple[str, str, str]]]
    _note_segment: Callable[[str], str]
    _reg_version: Callable[[Path], Optional[Tuple[str, Tuple[int, int, int], bool]]]
    _rel_link: Callable[[Path], str]
    blueprint_files: Callable[[Path], List[Path]]
    effective_level: Callable[..., str]
    essential_ids: Callable[[Doc, Iterable[str]], Set[str]]
    load_docs: Callable[[Path], Tuple[List[Doc], List[str]]]
    _parse_value: Callable[[str], object]
    yaml_scalar: Callable[[str], str]
    resolve_modules: Callable[[Iterable[str], Dict[str, Doc]], Tuple[List[Doc], List[str]]]


# `·` cũng là dấu ghi chú: dự án hay nối `· Bằng chứng: …` sau `· Nguồn:` như chữ của khung (hotel-manager, 3.1.0).
LOOSE_NOTE_RE = re.compile(r"\s(?:[—–-]{1,2}\s*|·\s*|\()(?:Bằng chứng|Miễn|Không áp dụng|Thiếu|Kiểm)\s*:.*$")
# Chỗ ghi chú của dự án bắt đầu khi không so được với chữ mới: như trên, thêm lời duyệt, hạn và dấu `— Cũ (rev …)`.
NOTE_START_RE = re.compile(
    r"\s(?:[—–-]{1,2}\s*|·\s*|\()"
    r"(?:(?:Bằng chứng|Miễn|Không áp dụng|Thiếu|Kiểm|Duyệt|Hạn)\s*:|Cũ \(rev ).*$"
)
SOURCE_MARK = "· Nguồn:"
NOTE_TAIL_RE = re.compile(r"\s*$|\s+[—–·(-]")  # phần còn lại sau `· Nguồn: …` là ghi chú, không phải nguồn bị rút ngắn
# Từ khoá có nghĩa với máy (miễn, duyệt, lệnh kiểm…): ghi chú lưu trữ đổi `Miễn:` thành `Miễn (cũ):` để không máy nào nhận.
NOTE_KEY_RE = re.compile(r"\b(Bằng chứng|Miễn|Không áp dụng|Thiếu|Kiểm|Duyệt|Hạn|Nguồn)\s*:")
# Gốc liên kết tới khung theo nơi chạy (`XT_FRAMEWORK_LINK`), không thuộc yêu cầu: đổi gốc không được đặt lại trạng thái.
LINK_ROOT_RE = re.compile(r"\]\((?:[^)\s]*/)?framework/")
BULLET_RE = re.compile(r"^[*+](?= \[)")
LOOSE_ID_RE = re.compile(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d{2,}|T-\d+")
DEFAULT_OUT = "BLUEPRINT.md"
MAX_IDS = 20
LINK_SUB_RE = re.compile(r"(\[[^\]]*\])\(([^)\s]+)\)")
FORMAT = 2  # định dạng blueprint (ADR-0183); tệp không có khoá `format` là định dạng 1
OWN_HEADING = "## Mục riêng của dự án"
ROW_START = "\n- [ ] `"
PARTS = ("Bắt buộc khi lên M", "Bắt buộc khi lên L", "Tuỳ chọn")  # ba phần của backlog, theo mức gốc của mục


class Config(NamedTuple):
    """Cấu hình của một lần ghép, đọc lại được từ frontmatter (ADR-0183). `framework`/`compose_id` rỗng: tệp không ghi."""

    profile: str
    industries: List[str]
    extra: List[str]
    scale: str
    features: List[str]
    include_may: bool
    layout: str  # split | single
    framework: str = ""
    compose_id: str = ""
    fmt: int = FORMAT


class ForeignTarget(ValueError):
    """Đích ghi là tệp có sẵn không do `compose` sinh. Không có cờ vượt qua."""


class StateLoss(ValueError):
    """Ghi bản mới sẽ làm mất trạng thái hoặc ghi chú của dự án; chưa có gì được ghi. `losses`: (lý do, [ID]); danh sách
    ID rỗng nghĩa là không biết đã mất gì (thiếu một tệp của cặp)."""

    def __init__(self, losses: List[Tuple[str, List[str]]]) -> None:
        self.losses = losses
        self.removed = _unique(i for _, ids in losses for i in ids)
        super().__init__("chưa ghi gì.\n" + "\n".join(f"  {why}" + _id_list(ids) for why, ids in losses))


def _unique(ids: Iterable[str]) -> List[str]:
    return list(dict.fromkeys(ids))


def _id_list(ids: List[str]) -> str:
    """` (N): A, B…`, cắt ở `MAX_IDS` và nói còn bao nhiêu; danh sách rỗng → ""."""
    more = f" … và còn {len(ids) - MAX_IDS} mục" if len(ids) > MAX_IDS else ""
    return f" ({len(ids)}): {', '.join(ids[:MAX_IDS])}{more}" if ids else ""


def _has_may(core: Core, path: Path) -> bool:
    """Bản cũ (tệp chính hoặc backlog nó khai) có mục MAY của khung không; phần mục riêng của dự án không tính."""
    for p in core.blueprint_files(path):
        text = p.read_text(encoding="utf-8") if p.is_file() else ""
        items = map(core.ITEM_RE.match, text.split(f"\n{OWN_HEADING}", 1)[0].splitlines())
        if any(m and m["level"] == "MAY" for m in items):
            return True
    return False


def _front(core: Core, path: Path) -> Dict[str, object]:
    """Khoá frontmatter của tệp đã ghép, đọc dễ tính như cổng: nháy, comment, và khoá riêng của dự án (`reviewed-by:`) không
    làm hỏng cả khối. Tệp không đọc được hay không có frontmatter → {}."""
    try:
        fm = core.FRONT_BLOCK_RE.match(path.read_bytes().decode("utf-8").replace("\r\n", "\n"))
    except (OSError, UnicodeDecodeError):
        return {}
    pairs = (line.partition(":") for line in (fm[1] if fm else "").split("\n"))
    return {key.strip(): core._parse_value(core.yaml_scalar(raw)) for key, sep, raw in pairs if sep}


def blueprint_config(core: Core, path: Path) -> Optional[Config]:
    """Cấu hình của blueprint đã ghép ở `path`: một nơi đọc cho ghép lại, dashboard và phép so với khung đang cài. Tệp định
    dạng 1 vẫn đọc được: `include_may` suy từ có mục MAY hay không, `layout` suy từ khoá `backlog`. Hồ sơ/quy mô đọc bằng
    `_blueprint_front` như cổng (thiếu/lạ → ""). Không đọc được tệp hay frontmatter → None."""
    front, meta = core._blueprint_front(path.parent, path.name), _front(core, path)
    if front is None or not meta:
        return None
    may, layout, fmt = (str(meta.get(k) or "") for k in ("include_may", "layout", "format"))
    return Config(
        profile=front[1],
        industries=core._as_list(meta.get("industries")),
        extra=core._as_list(meta.get("extra")),
        scale=front[0],
        features=[f for f in core._as_list(meta.get("features")) if f in core.FEATURE_FACTS],
        include_may=may == "true" if may in ("true", "false") else _has_may(core, path),
        layout=layout if layout in ("split", "single") else "split" if meta.get("backlog") else "single",
        framework=str(meta.get("framework") or ""),
        compose_id=str(meta.get("compose_id") or ""),
        fmt=int(fmt) if fmt.isdecimal() else 1,
    )


def find_by_slug(docs: List[Doc], kind: str, slug: str) -> Optional[Doc]:
    for d in docs:
        if d.kind == kind and str(d.meta.get("slug")) == slug:
            return d
    return None


def _pick_sources(docs: List[Doc], profile: str, industries: List[str]) -> Tuple[Doc, List[Doc]]:
    """Hồ sơ + các gói ngành theo slug; không có thì thoát kèm gợi ý lệnh `list`."""
    prof = find_by_slug(docs, "profile", profile)
    if prof is None:
        raise SystemExit(f"Không có hồ sơ '{profile}'. Xem: xt.py list profiles")
    inds: List[Doc] = []
    for s in industries:
        ind = find_by_slug(docs, "industry", s)
        if ind is None:
            raise SystemExit(f"Không có gói ngành '{s}'. Xem: xt.py list industries")
        inds.append(ind)
    return prof, inds


def _applies(core: Core, d: Doc, profile: str, extra_rels: Set[str]) -> bool:
    """Module có áp dụng cho hồ sơ không? `--add` là lựa chọn có chủ đích của người dùng → bỏ lọc `applies_to`."""
    if d.rel in extra_rels:
        return True
    at = core._as_list(d.meta.get("applies_to"))
    return not at or "all" in at or profile in at


def _compose_order(
    core: Core, docs: List[Doc], profile: str, prof: Doc, inds: List[Doc], extra: List[str]
) -> List[Doc]:
    """Thứ tự ghép: baseline → module (hồ sơ, ngành, `--add`) → hồ sơ → ngành; bỏ trùng, lọc `applies_to`."""
    by_rel = {d.rel: d for d in docs}
    baseline = sorted((d for d in docs if d.kind == "baseline"), key=lambda d: d.rel)
    patterns: List[str] = []
    for src in [prof, *inds]:
        patterns.extend(core._as_list(src.meta.get("modules")))
    patterns.extend(extra)
    mods, missing = core.resolve_modules(patterns, by_rel)
    bad_extra = [m for m in missing if m in extra]
    if bad_extra:
        raise SystemExit("Module --add không tồn tại: " + ", ".join(bad_extra) + " (xem: xt.py list modules)")

    extra_rels = {d.rel for d in core.resolve_modules(extra, by_rel)[0]}
    ordered: List[Doc] = []
    seen = set()
    for d in [*baseline, *mods, prof, *inds]:
        if d.rel in seen:
            continue
        if d.kind in ("module", "baseline", "standard") and not _applies(core, d, profile, extra_rels):
            continue
        seen.add(d.rel)
        ordered.append(d)
    return ordered


def _part(core: Core, it: Item, kind: str, essential: bool) -> int:
    """Phần của mục trong backlog: 0 thành MUST khi lên M, 1 khi lên L, 2 không bao giờ. Tính bằng chính
    `effective_level` nên gồm cả sàn theo loại tài liệu và mục thiết yếu của `--feature`."""
    return next((i for i, sc in enumerate(("M", "L")) if core.effective_level(it, sc, kind, essential) == "MUST"), 2)


def _compose_sections(
    core: Core,
    root: Path,
    ordered: List[Doc],
    scale: str,
    include_may: bool,
    levels: Optional[Tuple[str, ...]] = None,
    features: Sequence[str] = (),
    part: Optional[int] = None,
) -> Tuple[List[str], Dict[str, int]]:
    """Mỗi tài liệu có mục thành một phần `### tiêu đề` + danh sách mục ở mức hiệu lực theo quy mô; đếm theo mức.
    `levels`: chỉ in mục ở các mức này (đếm vẫn đủ); phần không còn mục nào thì bỏ. `features`: fact bật (ADR-0030).
    `part`: chỉ in mục thuộc phần đó của backlog (chỉ số trong `PARTS`)."""
    shown = core.LEVELS if levels is None else levels
    counts = {lv: 0 for lv in core.LEVELS}
    sections: List[str] = []
    for d in ordered:
        rows = []
        ess = core.essential_ids(d, features)
        for it in d.items:
            lv = core.effective_level(it, scale, d.kind, it.id in ess)
            if lv == "MAY" and not include_may:
                continue
            counts[lv] += 1
            if lv in shown and part in (None, _part(core, it, d.kind, it.id in ess)):
                rows.append(f"- [ ] `{it.id}` **{lv}** {_rebase_links(it.text, f'{d.rel}.md', core._rel_link(root))}")
        if not rows:
            continue
        link = f"{core._rel_link(root)}/{d.rel}.md"
        sections.append(f"### {d.title}\n\nNguồn khung: [`{d.rel}.md`]({link})\n\n" + "\n".join(rows))
    return sections, counts


def _format_keys(cfg: Config) -> List[str]:
    """Khoá frontmatter chung của hai tệp cùng một lần ghép; `compose_id` trùng nhau là cùng cặp."""
    framework = [f"framework: {cfg.framework}"] if cfg.framework else []
    return [f"format: {cfg.fmt}", *framework, f"compose_id: {cfg.compose_id}"]


def _compose_header(
    cfg: Config, today: str, counts: Dict[str, int], link_root: str, backlog: Optional[str] = None
) -> List[str]:
    """Frontmatter + đầu trang + bảng đếm mục của BLUEPRINT.md (các dòng, chưa nối). `backlog`: tên file SHOULD/MAY.
    `features` (ADR-0030) chỉ in khi có fact bật."""
    profile, ind_slugs, extra, scale, features = cfg[:5]
    ind_names = ", ".join(ind_slugs) or "(không)"
    # xt.py nằm cạnh framework/ theo cùng gốc liên kết: dự án đích `.xtemplates/scripts/xt.py`, repo khung `scripts/xt.py`.
    xt_cmd = posixpath.join(posixpath.dirname(link_root), "scripts", "xt.py")
    header = [
        "---",
        "title: Blueprint dự án",
        "kind: blueprint",
        f"profile: {profile}",
        f"industries: [{', '.join(ind_slugs)}]",
        f"extra: [{', '.join(extra)}]",
        f"scale: {scale}",
        f"include_may: {str(cfg.include_may).lower()}",
        f"layout: {cfg.layout}",
        *_format_keys(cfg),
        f"generated: {today}",
        *([f"backlog: {backlog}"] if backlog else []),
        *([f"features: [{', '.join(features)}]"] if features else []),
        "---",
        "",
        "# Blueprint dự án",
        "",
        f"> Sinh bởi `xt.py compose` ngày {today} — hồ sơ **{profile}**, ngành **{ind_names}**, quy mô **{scale}**.",
        "> Trạng thái: `[ ]` chưa · `[x]` đạt kèm `— Kiểm: `<lệnh chạy lại được>`` (không có lệnh thì `— Bằng chứng: <file|URL>`)",
        "> · `[~]` kèm `— Không áp dụng: <điều kiện>` hoặc",
        '> `— Miễn: <lý do> · Duyệt: "<lời chủ dự án>" <ngày> · Hạn: YYYY-MM-DD` (`Duyệt` bắt buộc ở MUST, nhận cả link —',
        "> LOOP-STOP-024; `Hạn` là ngày xét lại — ADR-0183).",
        f"> Kiểm tiến độ: `python3 {xt_cmd} blueprint-status BLUEPRINT.md --strict --run` (còn MUST chưa đạt hoặc lệnh kiểm",
        "> đỏ → exit 1; `loop verify` chạy lại cùng các lệnh trước khi autopilot dừng — LOOP-DESIGN-023).",
        *(
            [
                f"> File này chỉ chứa MUST ở quy mô {scale}; SHOULD/MAY ở [`{backlog}`]({backlog}) — không chặn verdict,"
                " `blueprint-status` đọc cả hai, ghép lại thì mục chuyển file theo ID (ADR-0012)."
            ]
            if backlog
            else []
        ),
        *(
            [
                f"> Feature: {', '.join(features)} — mục thiết yếu của các fact này là MUST ở quy mô M dù ghi `MUST@L`;"
                " ghép lại bằng `compose --refresh` để giữ (ADR-0030)."
            ]
            if features
            else []
        ),
        "",
        "| Mức | Số mục |",
        "|---|---|",
        f"| MUST | {counts['MUST']} |",
        f"| SHOULD | {counts['SHOULD']} |",
    ]
    if cfg.include_may:
        header.append(f"| MAY | {counts['MAY']} |")
    header.append("")
    return header


def compose(
    core: Core,
    root: Path,
    profile: str,
    industries: List[str],
    scale: str,
    include_may: bool,
    today: Optional[str] = None,
    extra: Optional[List[str]] = None,
    features: Optional[List[str]] = None,
    promoted: Optional[List[str]] = None,
) -> str:
    """Blueprint một file mọi mức. `features`/`promoted`: như `compose_split`."""
    given = Config(profile, industries, extra or [], scale, norm_features(core, features), include_may, "single")
    ordered, cfg = _prepare(core, root, given)
    feats = cfg.features
    today = today or _dt.date.today().isoformat()
    sections, counts = _compose_sections(core, root, ordered, scale, include_may, features=feats)
    header = _compose_header(cfg, today, counts, core._rel_link(root))
    if promoted is not None:
        promoted.extend(essential_promoted(core, ordered, scale, feats))
    return "\n".join(header) + "\n" + "\n\n".join(sections) + "\n"


def _compose_id(core: Core, ordered: List[Doc], cfg: Config) -> str:
    """12 hex tất định của lần ghép: cấu hình + phiên bản khung + (ID, mức, chữ quy phạm) của mọi mục được chọn. Không gồm
    ngày, trạng thái hay gốc liên kết, nên ghép lại cùng đầu vào ra cùng giá trị."""
    rows = []
    for d in ordered:
        ess = core.essential_ids(d, cfg.features)
        for it in d.items:
            lv = core.effective_level(it, cfg.scale, d.kind, it.id in ess)
            if lv != "MAY" or cfg.include_may:
                text = unicodedata.normalize("NFC", core.NORM_TAIL_RE.split(it.text, maxsplit=1)[0]).strip()
                rows.append([it.id, lv, text])
    blob = json.dumps([[*cfg], sorted(rows)], ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def _prepare(core: Core, root: Path, given: Config) -> Tuple[List[Doc], Config]:
    """Tài liệu theo thứ tự ghép + cấu hình đủ khoá để ghi frontmatter (phiên bản khung, `compose_id`)."""
    ordered, slugs = _compose_sources(core, root, given.profile, given.industries, given.extra)
    ver = core._reg_version(root)
    cfg = given._replace(industries=slugs, framework=ver[0] if ver else "")
    return ordered, cfg._replace(compose_id=_compose_id(core, ordered, cfg))


def norm_features(core: Core, features: Optional[Iterable[str]]) -> List[str]:
    """Fact theo thứ tự `FEATURE_FACTS`, bỏ trùng — ghép hai lần cùng tập fact ra cùng byte; fact lạ → SystemExit."""
    given = set(features or [])
    unknown = sorted(given - set(core.FEATURE_FACTS))
    if unknown:
        raise SystemExit(f"Feature không hỗ trợ: {', '.join(unknown)} (chọn trong: {', '.join(core.FEATURE_FACTS)})")
    return [f for f in core.FEATURE_FACTS if f in given]


def essential_promoted(core: Core, ordered: List[Doc], scale: str, features: Sequence[str]) -> List[str]:
    """ID mục lên MUST nhờ fact (so với ghép không `--feature`) — báo cáo diff MUST/SHOULD của ADR-0030."""
    out: List[str] = []
    for d in ordered:
        ess = core.essential_ids(d, features)
        out.extend(
            it.id
            for it in d.items
            if core.effective_level(it, scale, d.kind, it.id in ess) != core.effective_level(it, scale, d.kind)
        )
    return out


def _compose_sources(
    core: Core, root: Path, profile: str, industries: List[str], extra: List[str]
) -> Tuple[List[Doc], List[str]]:
    """Tài liệu theo thứ tự ghép + slug gói ngành; khung lỗi/hồ sơ lạ → SystemExit."""
    docs, errors = core.load_docs(root)
    if errors:
        raise SystemExit("Khung có lỗi, chạy 'xt.py validate' trước:\n  " + "\n  ".join(errors[:20]))
    prof, inds = _pick_sources(docs, profile, industries)
    return _compose_order(core, docs, profile, prof, inds, extra), [str(i.meta.get("slug")) for i in inds]


def compose_split(
    core: Core,
    root: Path,
    profile: str,
    industries: List[str],
    scale: str,
    include_may: bool,
    today: Optional[str] = None,
    extra: Optional[List[str]] = None,
    backlog_name: str = "BLUEPRINT-BACKLOG.md",
    features: Optional[List[str]] = None,
    promoted: Optional[List[str]] = None,
) -> Tuple[str, str]:
    """ADR-0012: (BLUEPRINT.md chỉ MUST hiệu lực ở quy mô, backlog SHOULD/MAY). Agent đọc file chính mỗi vòng; quy mô
    chỉ đổi nhãn nên bản một file nặng như nhau ở S/M/L (web-app + ecommerce ~690 KB), MUST ở S chỉ ~40 KB.
    `features`: fact của dự án (ADR-0030); có `promoted` thì thêm ID mục thiết yếu được đưa lên MUST."""
    given = Config(profile, industries, extra or [], scale, norm_features(core, features), include_may, "split")
    ordered, cfg = _prepare(core, root, given)
    feats = cfg.features
    today = today or _dt.date.today().isoformat()
    must, counts = _compose_sections(core, root, ordered, scale, include_may, ("MUST",), feats)
    parts = [
        _compose_sections(core, root, ordered, scale, include_may, ("SHOULD", "MAY"), feats, i)[0]
        for i in range(len(PARTS))
    ]
    header = _compose_header(cfg, today, counts, core._rel_link(root), backlog_name)
    if promoted is not None:
        promoted.extend(essential_promoted(core, ordered, scale, feats))
    bl_header = [
        "---",
        "title: Blueprint dự án — backlog SHOULD/MAY",
        "kind: blueprint-backlog",
        f"scale: {scale}",
        *_format_keys(cfg),
        f"generated: {today}",
        "---",
        "",
        "# Blueprint dự án — backlog SHOULD/MAY",
        "",
        f"> Sinh cùng blueprint chính bởi `xt.py compose` ngày {today}, quy mô **{scale}** (ADR-0012). Mục ở đây không",
        "> chặn verdict; làm khi còn ngân sách. Trạng thái như blueprint chính: `[x]` đạt kèm bằng chứng · `[~]` miễn",
        "> trừ ghi `— Miễn: <lý do>` / `— Không áp dụng: <điều kiện>`. Đổi quy mô thì ghép lại: mục chuyển file theo ID.",
        "> Mục xếp theo lúc nó thành MUST: khi lên M, khi lên L, hoặc không bao giờ (ADR-0183).",
        "",
        "| Mức | Số mục |",
        "|---|---|",
        f"| SHOULD | {counts['SHOULD']} |",
        *([f"| MAY | {counts['MAY']} |"] if include_may else []),
        "",
        "| Phần | Số mục |",
        "|---|---|",
        *(f"| {t} | {sum(sec.count(ROW_START) for sec in p)} |" for t, p in zip(PARTS, parts, strict=True) if p),
        "",
    ]
    main = "\n".join(header) + "\n" + "\n\n".join(must) + "\n"
    rest = "\n\n".join("\n\n".join([f"## {t}", *p]) for t, p in zip(PARTS, parts, strict=True) if p)
    return main, "\n".join(bl_header) + "\n" + rest + "\n"


class Old(NamedTuple):
    """Một mục ở bản cũ: ô trạng thái, dòng (đã đưa về `- `), chữ sau mức, phần quy phạm."""

    state: str
    line: str
    text: str
    norm: str


def _note_of(core: Core, old_text: str, new_text: str) -> Optional[str]:
    """Ghi chú dự án thêm sau chữ của mục: chữ không đổi → phần đuôi NGUYÊN VĂN (mọi định dạng, kể cả khi đổi mức); chỉ chữ
    trước `· Nguồn:` đổi → phần sau nguồn; còn lại → tìm ghi chú có từ khoá (cả `-`, `–`, `(Miễn: …)`). Không tìm được → None
    (không biết có ghi chú hay không); chắc chắn không có → ""."""
    if old_text.startswith(new_text):
        return old_text[len(new_text) :]
    seg, new_seg = core._note_segment(old_text), core._note_segment(new_text)
    if new_seg.startswith(SOURCE_MARK) and seg.startswith(new_seg) and NOTE_TAIL_RE.match(seg, len(new_seg)):
        return seg[len(new_seg) :]
    nm = NOTE_START_RE.search(seg)
    return nm.group(0) if nm else None


def _read_items(core: Core, text: str) -> Tuple[Dict[str, Old], List[Tuple[str, bool]]]:
    """Mục của bản cũ theo ID (`* [x]`, `+ [x]` đọc như `- [x]`) và những dòng không mang sang được: (ID, có trạng thái hay
    ghi chú). Gồm dòng giống mục mà sai dạng, và mục ghi hai nơi khác nhau: nơi đầu (tệp chính) thắng."""
    items: Dict[str, Old] = {}
    bad: List[Tuple[str, bool]] = []
    for raw in unicodedata.normalize("NFC", text).splitlines():
        line = BULLET_RE.sub("-", raw)
        m = core.ITEM_RE.match(line)
        if m is None:
            if core.LOOSE_ITEM_RE.match(line):
                blank = re.search(r"\[\s*\]", line) is not None and NOTE_START_RE.search(line) is None
                bad.append((LOOSE_ID_RE.findall(line)[0], not blank))
            continue
        new = Old(m["state"], line, m["text"], _normative(core, m))
        old = items.setdefault(m["id"], new)
        if (old.state, old.text) != (new.state, new.text) and _marked(core, new, None):
            bad.append((m["id"], True))
    return items, bad


def _marked(core: Core, old: Old, text: Optional[str]) -> bool:
    """Mục có trạng thái hoặc ghi chú của dự án không; `text`: chữ hiện tại của khung để tách phần đuôi, không có → None."""
    note = _note_of(core, old.text, text) if text else NOTE_START_RE.search(core._note_segment(old.text))
    return old.state != " " or bool(note)


def _normative(core: Core, m: "re.Match[str]") -> str:
    """Phần quy phạm của mục: chữ yêu cầu TRƯỚC `→ Kiểm:`/`· Nguồn:` — đổi chữ là đổi yêu cầu (REC-06). Mức MUST/SHOULD và
    ngưỡng quy mô KHÔNG tính (đổi quy mô chuyển mức mà yêu cầu giữ nguyên — ADR-0012: bằng chứng cũ vẫn đúng); đổi cách
    kiểm hoặc nguồn cũng không làm bằng chứng cũ hết giá trị."""
    parts = core.NORM_TAIL_RE.split(m["text"], maxsplit=1)
    head = core.STALE_NOTE_RE.split(parts[0], maxsplit=1)[0]
    note = LOOSE_NOTE_RE.search(head) if len(parts) == 1 else None  # chỉ mục KHÔNG đuôi: thân có thể tự nhắc `— Miễn:`
    return LINK_ROOT_RE.sub("](framework/", head[: note.start()] if note else head).strip()


def reworded(core: Core, old: Old, text: str, norm: str) -> bool:
    """Chữ yêu cầu của mục có đổi không (`text`, `norm`: chữ và phần quy phạm hiện tại). Mục không đuôi thì `_normative` không
    tách được ghi chú tự do (`— xong ở PR #12`): chữ cũ bắt đầu bằng đúng chữ hiện tại, tiếp bằng dấu mở ghi chú → không đổi."""
    if old.norm == norm:
        return False
    tailless = not any(map(core.NORM_TAIL_RE.search, (old.text, text)))
    return not (tailless and old.norm.startswith(norm) and NOTE_TAIL_RE.match(old.norm, len(norm)))


def _norm_rev(norm: str) -> str:
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:8]


def _archive(core: Core, old: Old, note: Optional[str]) -> str:
    """Ghi chú cũ của mục đổi chữ yêu cầu, giữ nguyên lời duyệt/lý do/bằng chứng nhưng không máy nào nhận là miễn trừ hay lệnh
    kiểm. Không tách được ghi chú (None) → giữ cả phần sau `· Nguồn:`."""
    seg = core._note_segment(old.text)
    kept = note if note is not None else seg if seg.startswith(SOURCE_MARK) else ""
    kept = NOTE_KEY_RE.sub(r"\1 (cũ):", re.sub(r"^[\s—–·-]+", "", kept)).rstrip()
    return f" · ghi chú cũ: {kept}" if kept else ""


def _carry_line(
    core: Core, line: str, m: "re.Match[str]", old: Old, dropped: List[str], stale: List[str]
) -> Tuple[str, int]:
    """Một mục có ở cả hai bản: (dòng mới đã mang trạng thái/ghi chú, 1 nếu có mang)."""
    note = _note_of(core, old.text, m["text"])
    # Đổi yêu cầu: không mang `[x]`/`[~]` sang (REC-06).
    if old.state != " " and reworded(core, old, m["text"], _normative(core, m)):
        stale.append(m["id"])
        old_note = _archive(core, old, note)
        return f"{line} — Cũ (rev {_norm_rev(old.norm)}, trước đó [{old.state.lower()}]){old_note}", 1
    if note is None and old.state != " ":
        dropped.append(m["id"])
    if (old.state, note or "") != (" ", ""):
        return f"- [{old.state}]{line[5:]}{note or ''}", 1
    return line, 0


def carry_states(
    core: Core,
    old: str,
    new: str,
    framework_ids: Optional[Set[str]] = None,
    dropped: Optional[List[str]] = None,
    stale: Optional[List[str]] = None,
) -> Tuple[str, int]:
    """Chuyển ô trạng thái + ghi chú (— Bằng chứng/Miễn/Thiếu: …) từ blueprint cũ sang bản ghép mới theo ID.
    Có `framework_ids`: mục cũ có ID KHÔNG thuộc khung (mục riêng của dự án) được giữ nguyên ở cuối, không mất im lặng.
    Có `dropped`: thêm ID mục `[x]`/`[~]` mà chữ đổi và không tìm được ghi chú để mang theo — người gọi cảnh báo.
    Chữ yêu cầu (phần quy phạm) đổi (REC-06, T-1505): mục `[x]`/`[~]` KHÔNG mang trạng thái sang — về `[ ]` kèm
    `— Cũ (rev <8 hex của chữ yêu cầu cũ>, trước đó [x|~]) · ghi chú cũ: …`, ID vào `stale` (bằng chứng cũ không chứng minh
    yêu cầu mới)."""
    prev = _read_items(core, old)[0]
    dropped, stale = [] if dropped is None else dropped, [] if stale is None else stale
    kept, lines, new_ids = 0, [], set()
    for line in unicodedata.normalize("NFC", new).splitlines():  # cả hai phía NFC (AUD-HAR-070)
        m = core.ITEM_RE.match(line)
        if m:
            new_ids.add(m["id"])
            if m["id"] in prev:
                line, hit = _carry_line(core, line, m, prev[m["id"]], dropped, stale)
                kept += hit
        lines.append(line)
    own = [o.line for i, o in prev.items() if framework_ids is not None and i not in new_ids | framework_ids]
    if own:
        lines += ["", f"{OWN_HEADING} (giữ từ bản trước khi ghép lại)", "", *own]
    return "\n".join(lines) + "\n", kept


def _rebase_links(text: str, doc_rel: str, link_root: str) -> str:
    """Liên kết tương đối trong mục (tính từ file module) -> tính từ BLUEPRINT.md qua link_root. `doc_rel`: đường file
    module CÓ `.md` (`Doc.rel` thì không — anchor nội trang thiếu đuôi thành link gãy, bản vá 3.30.1)."""
    base = posixpath.dirname(doc_rel)

    def sub(m: "re.Match[str]") -> str:
        target = m.group(2)
        if re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith("/"):
            return m.group(0)
        if target.startswith("#"):  # anchor nội trang của module: sang BLUEPRINT phải trỏ về chính file module
            return f"{m.group(1)}({link_root}/{doc_rel}{target})"
        return f"{m.group(1)}({link_root}/{posixpath.normpath(posixpath.join(base, target))})"

    return LINK_SUB_RE.sub(sub, text)


def _backlog_path(out: Path) -> Path:
    return out.with_name(f"{out.stem}-BACKLOG{out.suffix}")


def _filled(path: Path) -> bool:
    return path.exists() and bool(path.read_bytes().strip())


def check_target(core: Core, out: Path) -> None:
    """Chỉ ghi đè tệp do `compose` sinh: `out` và backlog của nó đã có, không rỗng mà `kind` khác → `ForeignTarget`."""
    for path, kind in ((out, "blueprint"), (_backlog_path(out), "blueprint-backlog")):
        if _filled(path) and _front(core, path).get("kind") != kind:
            raise ForeignTarget(
                f"{path} có sẵn và không phải tệp `kind: {kind}` (hoặc frontmatter hỏng) — không ghi đè; chọn --out khác"
            )


def _old_files(core: Core, out: Path, full: bool) -> Tuple[List[Path], str, Optional[Path]]:
    """(tệp cũ mang trạng thái, lý do cặp không đủ hoặc "", backlog nằm trên đĩa mà tệp chính không khai). Sau `--full`,
    backlog cũ còn lại là hợp lệ: ghép tiếp bằng `--full` không đụng tới nó nên không xét."""
    bl = _backlog_path(out)
    if not _filled(out):
        return ([bl], f"còn {bl.name} nhưng mất {out.name}", None) if _filled(bl) else ([], "", None)
    declared = core.blueprint_files(out)[1:]
    if declared and declared[0] != bl:
        return [out], f"{out.name} khai backlog `{declared[0].name}`, không phải `{bl.name}` cạnh nó", None
    cfg = blueprint_config(core, out)
    if declared or (cfg and cfg.layout == "split"):
        if not _filled(bl):
            return [out], f"{out.name} thuộc cặp hai tệp mà {bl.name} mất", None
        return [out, bl], pairs.pair_problem(out, out.read_text(encoding="utf-8"), bl.read_text(encoding="utf-8")), None
    known_single = full and cfg is not None and cfg.fmt >= FORMAT
    return [out], "", bl if _filled(bl) and not known_single else None


def _config_diff(old: Optional[Config], new: Config) -> str:
    """Khác biệt cấu hình hay làm mục rơi khỏi bản ghép, để người dùng biết quên cờ nào."""
    if old is None:
        return "không đọc được cấu hình của bản cũ để so"
    out = [f"đổi hồ sơ {old.profile} → {new.profile}"] if old.profile != new.profile else []
    for flag, was, now in (("industry", old.industries, new.industries), ("add", old.extra, new.extra)):
        out += [f"thiếu --{flag} {x}" for x in was if x not in now]
    out += ["thiếu --include-may"] if old.include_may and not new.include_may else []
    out += [f"bỏ --feature {x}" for x in old.features if x not in new.features]
    same = "cấu hình như cũ nhưng khung đã đổi: mục không còn áp cho hồ sơ này, hoặc đã thành MAY (cần --include-may)"
    return "; ".join(out) or same


def _losses(
    core: Core, texts: Dict[str, str], old: str, orphan: Optional[Path], new: str, why: str
) -> List[Tuple[str, List[str]]]:
    """Trạng thái/ghi chú của bản cũ `old` không có chỗ ở bản mới `new`: (lý do, [ID]). `texts`: ID → chữ của khung."""
    items, bad = _read_items(core, old)
    new_ids = {m["id"] for m in map(core.ITEM_RE.match, new.splitlines()) if m}
    gone = [i for i, o in items.items() if i not in new_ids and _marked(core, o, texts.get(i))]
    unread = _unique(i for i, marked in bad if marked or i not in texts)
    found = [
        (f"Mục có trạng thái hoặc ghi chú không còn ở bản mới, vì {why}", gone),
        ("Dòng không đọc được, hoặc cùng ID mà hai nơi ghi khác nhau; sửa về một dòng `- [x] `ID` **MUST** …`", unread),
    ]
    if orphan is not None:
        left = _read_items(core, orphan.read_text(encoding="utf-8"))[0]
        found.append(
            (
                f"Mục có trạng thái chỉ còn ở {orphan.name}, tệp chính không khai; thêm `backlog: {orphan.name}` vào "
                "frontmatter để giữ",
                [i for i, o in left.items() if i not in items and _marked(core, o, texts.get(i))],
            )
        )
    return [(reason, ids) for reason, ids in found if ids]


def _unsure(core: Core, items: Dict[str, Old], texts: Dict[str, str]) -> List[str]:
    """Mục còn `[ ]` mà khung đổi cả chữ lẫn nguồn: không so được nên không biết phần cuối dòng cũ là nguồn hay ghi chú tự do."""
    return [i for i, o in items.items() if o.state == " " and i in texts and _note_of(core, o.text, texts[i]) is None]


def _carry_merge(
    core: Core, fw: Path, olds: List[Path], orphan: Optional[Path], main: str, backlog: Optional[str], why: str
) -> Tuple[str, Optional[str], Dict[str, Any]]:
    """Ghép lại: giữ tick/miễn trừ/bằng chứng theo ID từ mọi file cũ (bản một file hoặc chính + backlog), mục chuyển
    file khi đổi quy mô vẫn giữ trạng thái; mục riêng của dự án về cuối file chính. Không in gì; trả thêm
    `{"kept": int, "stale": [id], "dropped": [id], "unsure": [id], "own": [id], "losses": [(lý do, [id])]}` — `kept` = số mục
    `carry_states` mang trạng thái/ghi chú sang trừ mục đổi chữ yêu cầu (`stale`), đúng số in ở dòng `↺ Giữ trạng thái`."""
    link_root = core._rel_link(fw)
    texts = {
        it.id: unicodedata.normalize("NFC", _rebase_links(it.text, f"{d.rel}.md", link_root))
        for d in core.load_docs(fw)[0]
        for it in d.items
    }
    fw_ids = set(texts)
    old = "\n".join(p.read_text(encoding="utf-8") for p in olds)
    dropped: List[str] = []
    stale: List[str] = []
    main, kept = carry_states(core, old, main, fw_ids, dropped, stale)
    if backlog is not None:
        backlog, kept_bl = carry_states(core, old, backlog, dropped=dropped, stale=stale)
        kept += kept_bl
    own = [m["id"] for m in map(core.ITEM_RE.match, main.splitlines()) if m and m["id"] not in fw_ids]
    losses = _losses(core, texts, old, orphan, f"{main}\n{backlog or ''}", why)
    info = {"kept": kept - len(stale), "stale": stale, "dropped": dropped, "own": own, "losses": losses}
    info["unsure"] = _unsure(core, _read_items(core, old)[0], texts)
    return main, backlog, info


def _report_carry(info: Dict[str, Any]) -> None:
    """stderr: kết quả `_carry_merge` (giữ trạng thái, mục đổi chữ, mục mất ghi chú, mục riêng của dự án)."""
    stale: List[str] = info["stale"]
    dropped: List[str] = info["dropped"]
    own: List[str] = info["own"]
    print(f"↺ Giữ trạng thái {info['kept']} mục theo ID từ bản cũ", file=sys.stderr)
    if stale:
        print(
            f"⚠ {len(stale)} mục đổi chữ yêu cầu — đã đặt lại [ ] kèm `— Cũ (rev …)`, "
            f"cần làm/kiểm lại theo yêu cầu mới: {', '.join(stale)}",
            file=sys.stderr,
        )
    if dropped:
        print(
            f"⚠ {len(dropped)} mục [x]/[~] đổi chữ mà không mang được ghi chú (Bằng chứng/Kiểm/Miễn) — so với bản cũ, "
            f"ghi lại: {', '.join(dropped)}",
            file=sys.stderr,
        )
    if info["unsure"]:
        print(
            "ℹ Mục [ ] đổi cả chữ lẫn nguồn; nếu bạn từng viết ghi chú không từ khoá ở cuối dòng thì chép lại từ git"
            + _id_list(info["unsure"]),
            file=sys.stderr,
        )
    if own:
        print(f"↺ Giữ {len(own)} mục riêng của dự án ở cuối: {', '.join(own[:10])}", file=sys.stderr)
    for why, ids in info["losses"]:
        print(f"⚠ Đã bỏ theo --accept-drop. {why}{_id_list(ids)}", file=sys.stderr)


def _report_essential(features: List[str], scale: str, promoted: List[str]) -> None:
    """stderr: diff MUST/SHOULD do `--feature` (ADR-0030); fact bật ở S/L không đổi mức nào thì nói rõ."""
    if not features:
        return
    if promoted:
        print(
            f"↑ {len(promoted)} mục thiết yếu lên MUST ở quy mô {scale} (feature {', '.join(features)}; ADR-0030): "
            + ", ".join(promoted),
            file=sys.stderr,
        )
    else:
        why = (
            "không module nào trong hồ sơ/gói đã ghép khai mục thiết yếu cho fact này"
            if scale == "M"
            else "fact chỉ đổi mức ở quy mô M"
        )
        print(
            f"ℹ --feature {', '.join(features)} không đổi mức mục nào ở quy mô {scale} ({why} — ADR-0030)",
            file=sys.stderr,
        )


def _old_features(core: Core, path: Path) -> List[str]:
    """`features:` của blueprint đã ghép trước (chỉ fact hợp lệ); file không có/không đọc được → []."""
    cfg = blueprint_config(core, path)
    return cfg.features if cfg else []


def _warn_dropped_features(
    core: Core,
    src: Tuple[Path, str, List[str], str, bool],
    extra: List[str],
    out_path: Path,
    feats: List[str],
    promoted: List[str],
) -> None:
    """stderr: ghép lại bỏ fact mà bản cũ đã bật → mục thiết yếu của fact đó rơi về SHOULD (ADR-0030); im lặng nếu không bỏ.
    `src` = (framework, profile, industries, scale, include_may) như `compose`."""
    old = _old_features(core, out_path)
    dropped = [f for f in old if f not in feats]
    if not dropped:
        return
    framework, profile, industries, scale, _include_may = src
    ordered, _ = _compose_sources(core, framework, profile, industries, extra)
    lost = [i for i in essential_promoted(core, ordered, scale, old) if i not in promoted]
    print(
        f"⚠ bỏ feature {', '.join(dropped)}: {len(lost)} mục về SHOULD" + (f" ({', '.join(lost)})" if lost else ""),
        file=sys.stderr,
    )


def compose_write(
    core: Core,
    framework: Path,
    profile: str,
    industries: List[str],
    scale: str,
    include_may: bool,
    out_path: Path,
    extra: Optional[List[str]] = None,
    features: Optional[List[str]] = None,
    full: bool = False,
    quiet: bool = False,
    accept_drop: bool = False,
    confirmed: Optional[Callable[[StateLoss], bool]] = None,
) -> Dict[str, Any]:
    """Đường ghi của `compose --out` (CLI và `POST /api/blueprint` dùng chung): ghép trong bộ nhớ, giữ tick/miễn trừ theo ID từ
    cặp tệp cũ, so rồi mới ghi cả cặp như một khối trong khoá giữa các tiến trình (`xt_blueprint_pair`; hỏng → `PairError`). Lỗi như `compose` (SystemExit); đích không phải blueprint →
    `ForeignTarget`; có trạng thái/ghi chú sắp mất hoặc cặp cũ thiếu một tệp mà không `accept_drop` → `StateLoss`, chưa ghi gì.
    `confirmed`: dashboard xét đúng danh sách của lần ghi này; trả True thì ghi như `accept_drop`.
    Trả `{"written": [Path], "kept", "dropped", "stale" (int), "promoted": [id], "removed": [id]}`: `kept` = số mục mang được
    trạng thái/ghi chú từ bản cũ trừ mục đổi chữ (số của dòng `↺ Giữ trạng thái`), `dropped` = số mục `[x]`/`[~]` không mang
    được ghi chú, `stale` = số mục đổi chữ yêu cầu bị đặt lại `[ ]`, `removed` = ID mất trạng thái theo `accept_drop`/`confirmed`;
    không có bản cũ → 0. `quiet`: không in stderr."""
    src = (framework, profile, industries, scale, include_may)
    allow = (lambda _loss: True) if accept_drop else confirmed or (lambda _loss: False)
    with pairs.pair_lock(core, out_path, _backlog_path(out_path)) as note:
        _say(note if not quiet else "")
        return _write_locked(core, src, out_path, extra or [], norm_features(core, features), full, quiet, allow)


def _say(note: str) -> None:
    if note:
        print(f"⚠ {note}", file=sys.stderr)


def _write_locked(
    core: Core,
    src: Tuple[Path, str, List[str], str, bool],
    out_path: Path,
    extra: List[str],
    feats: List[str],
    full: bool,
    quiet: bool,
    allow: Callable[[StateLoss], bool],
) -> Dict[str, Any]:
    """Phần của `compose_write` chạy trong khoá: đọc cặp cũ, ghép, so, ghi. `allow`: cho ghi dù sắp mất trạng thái."""
    bl_path = _backlog_path(out_path)
    before = pairs.snapshot(out_path, bl_path)
    check_target(core, out_path)
    framework, *_ = src
    given = Config(src[1], src[2], extra, src[3], feats, src[4], "single" if full else "split")
    backlog: Optional[str] = None
    promoted: List[str] = []
    if full:
        main = compose(core, *src, extra=given.extra, features=feats, promoted=promoted)
    else:
        main, backlog = compose_split(
            core, *src, extra=given.extra, backlog_name=bl_path.name, features=feats, promoted=promoted
        )
    olds, broken, orphan = _old_files(core, out_path, full)
    info: Dict[str, Any] = {"kept": 0, "stale": [], "dropped": [], "own": [], "unsure": [], "losses": []}
    if olds:
        why = _config_diff(blueprint_config(core, olds[0]) if olds[0] == out_path else None, given)
        main, backlog, info = _carry_merge(core, framework, olds, orphan, main, backlog, why)
        if broken:
            info["losses"].insert(0, (f"{broken}; không biết đã mất trạng thái nào, khôi phục từ git trước", []))
    loss = StateLoss(info["losses"])
    if loss.losses and not allow(loss):
        raise loss
    if not quiet:
        _report_essential(feats, given.scale, promoted)
        _warn_dropped_features(core, src, given.extra, out_path, feats, promoted)
        if olds:
            _report_carry(info)
    new = {out_path: main} | ({bl_path: backlog} if backlog is not None else {})
    pairs.replace_pair(core, before, new)
    return {
        "written": list(new),
        "kept": int(info["kept"]),
        "dropped": len(info["dropped"]),
        "stale": len(info["stale"]),
        "promoted": promoted,
        "removed": loss.removed,
    }


def _old_scale(core: Core, path: Path) -> str:
    """`scale:` của blueprint đã ghép trước, đọc bằng chính bộ đọc của cổng (`_blueprint_front`: nháy, comment, chữ
    thường — AUD-HAR-437); file không đọc được/giá trị lạ → ""."""
    got = core._blueprint_front(path.parent, path.name)
    return got[0] if got else ""


def compose_scale(core: Core, given: Optional[str], out: Optional[str]) -> str:
    """Quy mô của lần ghép (ADR-0081): `--scale` truyền vào thắng; vắng → giữ quy mô của bản đã ghép ở `--out` (ghép lại
    không ngầm hạ M/L xuống S); chưa có bản nào → `DEFAULT_SCALE`. Vắng `--scale` thì in một dòng stderr nói rõ nguồn."""
    if given:
        return given
    old = ""
    if (
        out and Path(out).exists()
    ):  # chưa có bản nào → mặc định; có mà không đọc được quy mô → đòi `--scale` (fail-closed)
        old = _old_scale(core, Path(out))
        if not old:
            raise ValueError(
                f"không đọc được quy mô của {out} (frontmatter `scale:` hỏng hay lạ) — truyền `--scale S|M|L`"
            )
    why = (
        "giữ theo bản đã ghép"
        if old
        else "mặc định: lên M khi đã có người dùng thật (`--scale M`), thường ở `/complete`"
    )
    print(f"ℹ quy mô {old or core.DEFAULT_SCALE} ({why}) — ADR-0081", file=sys.stderr)
    return old or core.DEFAULT_SCALE


def _fill_from_old(core: Core, args: argparse.Namespace) -> None:
    """`--refresh`: cờ nào không truyền thì lấy theo cấu hình của bản đang có ở `--out`."""
    args.out = args.out or DEFAULT_OUT
    old = blueprint_config(core, Path(args.out)) if _filled(Path(args.out)) else None
    if old is None:
        raise ValueError(f"--refresh: chưa có {args.out} để đọc cấu hình — ghép lần đầu bằng --profile")
    single = old.layout == "single"
    for name, value in zip(
        ("profile", "industry", "add", "scale", "feature", "include_may", "full"), (*old[:6], single), strict=True
    ):
        if getattr(args, name) is None:
            setattr(args, name, value)
    if not args.profile or not args.scale:
        raise ValueError(f"--refresh: không đọc được hồ sơ hoặc quy mô của {args.out} — truyền --profile/--scale")
    print(f"ℹ ghép lại theo cấu hình của {args.out}: {shlex.join(_flags(args))}", file=sys.stderr)


def _flags(args: argparse.Namespace) -> List[str]:
    """Cờ cấu hình của lần ghép, đủ để gõ lại."""
    out = ["--profile", args.profile, "--scale", args.scale]
    for flag, values in (("--industry", args.industry), ("--add", args.add), ("--feature", args.feature)):
        out += [x for v in values or [] for x in (flag, v)]
    return out + ["--include-may"] * bool(args.include_may) + ["--full"] * bool(args.full)


def _print_loss(core: Core, args: argparse.Namespace, loss: StateLoss) -> None:
    """stderr: thứ sắp mất và lệnh chạy lại: lấy lại tệp thiếu của cặp, hoặc giữ cấu hình cũ (khi lần này không
    phải `--refresh`), hoặc chấp nhận mất."""
    cmd = ["python3", os.path.relpath(core.__file__)]
    if args.framework != core.DEFAULT_FRAMEWORK:
        cmd += ["--framework", str(args.framework)]
    print(f"✗ {loss}", file=sys.stderr)
    out = Path(args.out)
    missing = [str(p) for p in (out, _backlog_path(out)) if not _filled(p)]
    broken = any(not ids for _, ids in loss.losses)
    if broken and missing:
        print(f"  Lấy lại tệp thiếu: {shlex.join(['git', 'restore', '--', *missing])}", file=sys.stderr)
    elif not broken and not args.refresh:
        keep = shlex.join([*cmd, "compose", "--refresh", "--out", args.out])
        print(f"  Giữ cấu hình cũ: {keep}", file=sys.stderr)
    drop = shlex.join([*cmd, "compose", *_flags(args), "--out", args.out, "--accept-drop"])
    print(f"  Chấp nhận mất: {drop}", file=sys.stderr)


def _check_args(core: Core, args: argparse.Namespace) -> None:
    """Đích, cấu hình và quy mô của lần ghép; sai → ValueError (exit 2), chưa ghi gì."""
    if args.out or args.refresh:
        check_target(core, Path(args.out or DEFAULT_OUT))
    if args.refresh:
        _fill_from_old(core, args)
    elif not args.profile:
        raise ValueError("cần --profile, hoặc --refresh để ghép lại theo cấu hình của bản đang có")
    args.scale = compose_scale(core, args.scale, args.out)


def _cmd_write(core: Core, args: argparse.Namespace) -> int:
    """`compose --out`/`--refresh`, chạy trong khoá từ lúc đọc cấu hình cũ tới lúc ghi xong."""
    _check_args(core, args)
    src = (args.framework, args.profile, args.industry or [], args.scale, bool(args.include_may))
    try:
        res = compose_write(
            core,
            *src,
            Path(args.out),
            extra=args.add or [],
            features=args.feature or [],
            full=bool(args.full),
            accept_drop=args.accept_drop,
        )
    except StateLoss as exc:
        _print_loss(core, args, exc)
        return 1
    bl_name = _backlog_path(Path(args.out)).name
    print(f"✓ Đã ghi {args.out}" + (f" + {bl_name}" if len(res["written"]) > 1 else ""))
    return 0


def cmd_compose(core: Core, args: argparse.Namespace) -> int:
    try:
        if args.out or args.refresh:
            out = Path(args.out or DEFAULT_OUT)
            with pairs.pair_lock(core, out, _backlog_path(out)) as note:
                _say(note)
                return _cmd_write(core, args)
        _check_args(core, args)
    except ValueError as exc:
        print(f"✗ {exc}", file=sys.stderr)
        return 2
    src = (args.framework, args.profile, args.industry or [], args.scale, bool(args.include_may))
    feats = args.feature or []
    bl_path = _backlog_path(Path(DEFAULT_OUT))
    backlog: Optional[str] = None
    promoted: List[str] = []
    if args.full:
        main = compose(core, *src, extra=args.add or [], features=feats, promoted=promoted)
    else:
        main, backlog = compose_split(
            core, *src, extra=args.add or [], backlog_name=bl_path.name, features=feats, promoted=promoted
        )
    _report_essential(norm_features(core, feats), args.scale, promoted)
    sys.stdout.write(main)
    if backlog is not None:
        n = sum(1 for ln in backlog.splitlines() if core.ITEM_RE.match(ln))
        print(f"ℹ {n} mục SHOULD/MAY không in — dùng --out (ghi kèm {bl_path.name}) hoặc --full", file=sys.stderr)
    return 0
