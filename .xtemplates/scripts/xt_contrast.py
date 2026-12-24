"""Tương phản WCAG của cặp token màu trong CSS (`xt.py contrast`, UX-DS-003/020); dời khỏi `xt.py` theo ADR-0090
(phần contrast của T-5829). Mô-đun lá: không import `xt` và không cần phần lõi; `xt.py` giữ lại các tên cũ
(`xt.contrast_check`, `xt.css_themes`…). Chỉ stdlib."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
CSS_DECL_RE = re.compile(r"(--[\w-]+)\s*:\s*([^;{}]+)")
# Một selector gốc: không có tổ hợp con cháu (`.dark .card` là khối của component), chỉ `:root`/`html`/`body`/`*`/`:host`
# và/hoặc lớp/thuộc tính chọn theme (`.dark`, `.light`, `.theme-x`, `[data-theme=…]`); `:not(…)` bị bỏ khi phân loại.
CSS_ROOT_PART_RE = re.compile(r"(?:(?::root|html|body|\*|:host))?(?:\.[\w-]+|\[[^\]]*\]|:[\w-]+(?:\([^)]*\))?)*")
CSS_ROOT_HEAD_RE = re.compile(r"(?::root|html|body|\*|:host)")
CSS_THEME_HINT_RE = re.compile(r"\.(?:dark|light)(?![\w-])|\.theme-[\w-]+|\[data-(?:theme|mode|color-scheme)")
CSS_DARK_RE = re.compile(
    r"\.(?:dark|theme-dark)(?![\w-])|\[data-(?:theme|mode|color-scheme)\s*[~|^$*]?=\s*[\"']?dark", re.I
)
CSS_SKIP_CTX_RE = re.compile(r"prefers-contrast|forced-colors|print|prefers-reduced")
# Token chữ đi kèm token nền `--X`: `--X-foreground`, `--X-fg`, `--on-X`, `--text-on-X` (shadcn, Material, Radix…).
ON_TOKEN_PATTERNS = (r"--(.+)-foreground", r"--(.+)-fg", r"--on-(.+)", r"--text-on-(.+)")
BARE_HSL_RE = re.compile(r"[\d.]+(?:deg)?\s+[\d.]+%\s+[\d.]+%")
CONTRAST_TEXT_MIN = 4.5
CONTRAST_UI_MIN = 3.0
CONTRAST_REQUIRE_ON = "primary,destructive"
RGB = Tuple[float, float, float, float]  # r, g, b, alpha — đều 0..1


CSS_NEST_MAX = 32  # độ sâu lồng tối đa được đọc (CSS thật < 5); sâu hơn bỏ qua, không đệ quy tới tràn ngăn xếp
CSS_SELECTOR_MAX = 4096  # selector ghép dài hơn bỏ qua (`a,b{` lồng nhiều tầng nhân đôi độ dài)


def _css_blocks(text: str, ctx: str = "", parent: str = "", depth: int = 0) -> List[Tuple[str, str, str]]:
    """(ngữ cảnh at-rule, selector, khai báo) của mọi khối quy tắc; vào trong `@media`/`@layer`/`@supports`; thân `@theme` /
    `@theme inline` của Tailwind v4 là khai báo token gốc (selector `:root`). CSS lồng (`:root { &.dark {…} }`,
    `.dark { .card {…} }`): khối con mang selector đã ghép với cha, khai báo của nó không lẫn vào khối cha."""
    out: List[Tuple[str, str, str]] = []
    if depth > CSS_NEST_MAX:
        return out
    for prelude, body in _css_rules(text):
        if prelude.split(" ")[0] == "@theme" and not parent:
            out.append((ctx, ":root", body))
        elif prelude.startswith("@"):
            inner = f"{ctx} {prelude}".strip()
            if parent and _css_flat(body).strip():  # khai báo trần trong `@media` lồng thuộc selector cha
                out.append((inner, parent, _css_flat(body)))
            out += _css_blocks(body, inner, parent, depth + 1)
        else:
            sel = _css_nest(prelude, parent)
            if len(sel) > CSS_SELECTOR_MAX:
                continue
            out.append((ctx, sel, _css_flat(body)))
            out += _css_blocks(body, ctx, sel, depth + 1) if "{" in body else []
    return out


def _css_rules(text: str) -> List[Tuple[str, str]]:
    """(prelude, thân) của các khối cấp ngoài cùng trong `text`."""
    out: List[Tuple[str, str]] = []
    pos = 0
    while (i := text.find("{", pos)) >= 0:
        depth, j = 1, i + 1
        while j < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[j], 0)
            j += 1
        out.append((text[pos:i].rsplit(";", 1)[-1].rsplit("}", 1)[-1].strip(), text[i + 1 : j - 1]))
        pos = j
    return out


def _css_flat(body: str) -> str:
    """Thân khối bỏ các khối lồng (và selector của chúng): chỉ khai báo của chính khối."""
    out: List[str] = []
    pos = 0
    while (i := body.find("{", pos)) >= 0:
        seg = body[pos:i]
        out.append(seg[: max(seg.rfind(";"), seg.rfind("}")) + 1])
        depth, j = 1, i + 1
        while j < len(body) and depth:
            depth += {"{": 1, "}": -1}.get(body[j], 0)
            j += 1
        pos = j
    return "".join(out) + body[pos:]


def _css_nest(selector: str, parent: str) -> str:
    """Selector lồng ghép với cha: `&` thay bằng cha, không có `&` thì là con cháu (`cha con`)."""
    if not parent:
        return selector
    parts = _css_split(selector)
    return ", ".join(c.replace("&", p) if "&" in c else f"{p} {c}" for p in _css_split(parent) for c in parts)


def _css_split(selector: str) -> List[str]:
    """Selector tách theo dấu phẩy cấp ngoài (không tách trong `:is(.a, .b)`, `[x='a,b']`)."""
    out: List[str] = []
    cur: List[str] = []
    depth, quote = 0, ""
    for ch in selector:
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif ch == "," and depth == 0:
            out.append("".join(cur).strip())
            cur = []
            continue
        cur.append(ch)
    return [*out, "".join(cur).strip()]


def _theme_kind(selector: str) -> str:
    """`dark` / `light` nếu selector là khối gốc của theme đó, rỗng nếu là khối của component (`.btn`, `.dark .card`)."""
    kinds: Set[str] = set()
    for part in (p.strip() for p in selector.split(",")):
        plain = re.sub(r":not\([^)]*\)", "", part)
        if not plain or re.search(r"[\s>+~]", part) or not CSS_ROOT_PART_RE.fullmatch(plain):
            continue
        if CSS_ROOT_HEAD_RE.match(plain) or CSS_THEME_HINT_RE.search(plain):
            kinds.add("dark" if CSS_DARK_RE.search(plain) else "light")
    return "dark" if "dark" in kinds else ("light" if kinds else "")


def css_themes(text: str) -> Dict[str, Dict[str, str]]:
    """Token màu theo theme: `light` = mọi khối gốc (`:root`, `html`, `[data-theme=light]`, `@theme`…) gộp theo thứ tự;
    `dark` = light phủ các khối tối (`.dark`, `[data-theme=dark]`, `@media (prefers-color-scheme: dark)`) — chỉ khi có
    khối tối."""
    light: Dict[str, str] = {}
    dark: Dict[str, str] = {}
    for ctx, sel, body in _css_blocks(CSS_COMMENT_RE.sub("", text)):
        kind = _theme_kind(sel)
        if CSS_SKIP_CTX_RE.search(ctx) or not kind:
            continue
        target = dark if kind == "dark" or re.search(r"prefers-color-scheme:\s*dark", ctx) else light
        for name, value in CSS_DECL_RE.findall(body):
            target[name] = value.replace("!important", "").strip()
    return {"light": light, **({"dark": {**light, **dark}} if dark else {})}


def _css_vars(value: str, env: Dict[str, str], depth: int = 0) -> str:
    """Thay `var(--x[, dự phòng])` bằng giá trị trong `env` (đệ quy, tối đa 8 tầng); không thấy → dự phòng hoặc giữ nguyên."""
    pat = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,\s*((?:[^()]|\([^()]*\))*))?\)")

    def sub(m: "re.Match[str]") -> str:
        got = env.get(m.group(1), m.group(2))
        return _css_vars(got, env, depth + 1) if got is not None and depth < 8 else m.group(0)

    return pat.sub(sub, value)


def _oklch_to_rgb(lightness: float, chroma: float, hue: float) -> Tuple[float, float, float]:
    a = chroma * math.cos(math.radians(hue))
    b = chroma * math.sin(math.radians(hue))
    l_ = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    lin = (
        4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
        -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
        -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_,
    )
    enc = [
        12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055 for c in (max(0.0, min(1.0, x)) for x in lin)
    ]
    return enc[0], enc[1], enc[2]


def _hsl_to_rgb(h: float, s: float, light: float) -> Tuple[float, float, float]:
    def ch(n: float) -> float:
        k = (n + h / 30) % 12
        return light - s * min(light, 1 - light) * max(-1.0, min(k - 3, 9 - k, 1.0))

    return ch(0), ch(8), ch(4)


def _css_num(tok: str, scale: float = 1.0) -> float:
    """Số CSS: `50%` → 0.5·scale, `0.5` → 0.5 (scale chỉ áp cho phần trăm)."""
    return float(tok[:-1]) / 100 * scale if tok.endswith("%") else float(tok.removesuffix("deg"))


def _color_args(value: str) -> Tuple[str, List[str]]:
    m = re.fullmatch(r"([a-z]+)\(([^()]*)\)", value.strip().lower())
    if not m:
        return "", []
    return m.group(1), [t for t in re.split(r"[\s,/]+", m.group(2).strip()) if t]


def _hex_color(value: str) -> Optional[RGB]:
    h = value.lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8}", h):
        return None
    if len(h) <= 4:
        h = "".join(c * 2 for c in h)
    v = [int(h[i : i + 2], 16) / 255 for i in range(0, len(h), 2)]
    return v[0], v[1], v[2], v[3] if len(v) == 4 else 1.0


def _func_color(value: str) -> Optional[RGB]:
    fn, a = _color_args(value)
    try:
        # alpha `none` (CSS Color 4) vẽ như 0 — trước đây sập lệnh vì nằm ngoài try (AUD-XFEAT-008)
        alpha = (0.0 if a[3] == "none" else _css_num(a[3])) if len(a) > 3 else 1.0
        if fn in ("rgb", "rgba") and len(a) >= 3:
            r, g, b = (_css_num(t, 1.0) if t.endswith("%") else float(t) / 255 for t in a[:3])
            return r, g, b, alpha
        if fn in ("hsl", "hsla") and len(a) >= 3:
            return (*_hsl_to_rgb(_css_num(a[0]), _css_num(a[1]), _css_num(a[2])), alpha)[:3] + (alpha,)
        if fn == "oklch" and len(a) >= 3:
            return (*_oklch_to_rgb(_css_num(a[0]), _css_num(a[1], 0.4), _css_num(a[2])), alpha)[:3] + (alpha,)
    except ValueError:
        return None
    return None


def parse_css_color(value: str, env: Dict[str, str]) -> Optional[RGB]:
    """Màu CSS → (r, g, b, alpha) 0..1: `#hex`, `rgb()`, `hsl()` (kể cả bộ ba trần `0 0% 100%` của shadcn), `oklch()`,
    `white`/`black`/`transparent`, `var()` đã thay. Dạng khác (`color-mix`, `lab`, `color()`) → None (bỏ qua)."""
    v = _css_vars(value, env).strip()
    if v.startswith("#"):
        return _hex_color(v)
    if BARE_HSL_RE.fullmatch(v):
        return _func_color(f"hsl({v})")
    named = {"white": (1.0, 1.0, 1.0, 1.0), "black": (0.0, 0.0, 0.0, 1.0), "transparent": (0.0, 0.0, 0.0, 0.0)}
    return named.get(v.lower()) or _func_color(v)


def relative_luminance(c: RGB) -> float:
    def lin(x: float) -> float:
        return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(c[0]) + 0.7152 * lin(c[1]) + 0.0722 * lin(c[2])


def contrast_ratio(fg: RGB, bg: RGB) -> float:
    """Tỷ lệ tương phản WCAG 2.x; chữ trong suốt một phần được trộn lên nền (nền phải đặc)."""
    a = fg[3]
    mixed = (fg[0] * a + bg[0] * (1 - a), fg[1] * a + bg[1] * (1 - a), fg[2] * a + bg[2] * (1 - a), 1.0)
    hi, lo = sorted((relative_luminance(mixed), relative_luminance(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _on_base(name: str) -> Optional[str]:
    """`--primary-foreground` → `--primary`; không phải tên token chữ đi kèm → None."""
    for pat in ON_TOKEN_PATTERNS:
        m = re.fullmatch(pat, name)
        if m:
            return f"--{m.group(1)}"
    return None


def read_contrast_pairs(text: str) -> List[Tuple[str, str, float]]:
    """File cặp tường minh: mỗi dòng `FG on BG [min N]` (`#` mở comment); tên có hoặc không có `--`."""
    out: List[Tuple[str, str, float]] = []
    for raw in text.splitlines():
        m = re.fullmatch(r"\s*(\S+)\s+on\s+(\S+)(?:\s+min\s+([\d.]+))?\s*", raw.split("#", 1)[0])
        if m:
            fg, bg = (n if n.startswith("--") else f"--{n}" for n in (m.group(1), m.group(2)))
            out.append((fg, bg, float(m.group(3) or CONTRAST_TEXT_MIN)))
    return out


def auto_contrast_pairs(env: Dict[str, str]) -> List[Tuple[str, str, float]]:
    """Cặp suy ra từ tên: `--X-foreground|--X-fg|--on-X|--text-on-X` trên `--X`; `--foreground` trên `--background`;
    `--ring` (viền focus) trên `--background` ≥ 3:1."""
    pairs = [(n, b, CONTRAST_TEXT_MIN) for n in sorted(env) for b in [_on_base(n)] if b and b in env]
    for pre in ("--", "--color-"):  # shadcn (`--foreground`) và Tailwind v4 `@theme` (`--color-foreground`)
        if f"{pre}foreground" in env and f"{pre}background" in env:
            pairs.append((f"{pre}foreground", f"{pre}background", CONTRAST_TEXT_MIN))
    if "--ring" in env and "--background" in env:
        pairs.append(("--ring", "--background", CONTRAST_UI_MIN))
    return pairs


def missing_on_tokens(env: Dict[str, str], require: List[str], pairs: List[Tuple[str, str, float]]) -> List[str]:
    """Token nền hành động (`--primary`, `--destructive`…) không có token chữ đi kèm và không có cặp tường minh nào
    lấy nó làm nền — agent sẽ tự đặt chữ trắng (UX-DS-020)."""
    covered = {b for n in env for b in [_on_base(n)] if b} | {p[1] for p in pairs}
    return [f"--{r}" for r in require if f"--{r}" in env and f"--{r}" not in covered]


def _contrast_theme(theme: str, env: Dict[str, str], pairs: List[Tuple[str, str, float]]) -> List[Dict[str, object]]:
    rows: List[Dict[str, object]] = []
    for fg, bg, floor in pairs:
        if fg not in env or bg not in env:
            continue
        cf, cb = parse_css_color(env[fg], env), parse_css_color(env[bg], env)
        row: Dict[str, object] = {"theme": theme, "fg": fg, "bg": bg, "min": floor}
        if cf is None or cb is None or cb[3] < 1.0:
            rows.append({**row, "status": "skip", "why": "màu không đọc được hoặc nền trong suốt"})
            continue
        ratio = contrast_ratio(cf, cb)
        rows.append({**row, "status": "ok" if ratio >= floor else "fail", "ratio": math.floor(ratio * 100) / 100})
    return rows


def contrast_check(
    css: str, pairs_text: str = "", require_on: str = CONTRAST_REQUIRE_ON
) -> Tuple[List[Dict[str, object]], List[str]]:
    """(kết quả từng cặp theo theme, token nền hành động thiếu token chữ). Cặp tường minh được cộng vào cặp tự suy."""
    explicit = read_contrast_pairs(pairs_text)
    themes = css_themes(css)
    rows: List[Dict[str, object]] = []
    for theme, env in themes.items():
        auto = auto_contrast_pairs(env)
        pairs = auto + [p for p in explicit if p[:2] not in [a[:2] for a in auto]]
        rows += _contrast_theme(theme, env, pairs)
    last = list(themes.values())[-1]
    wanted = [r.strip() for r in require_on.split(",") if r.strip()]
    return rows, missing_on_tokens(last, wanted, explicit)


def cmd_contrast(args: argparse.Namespace) -> int:
    css = "\n".join(Path(f).read_text(encoding="utf-8", errors="replace") for f in args.files)
    pairs_text = Path(args.pairs).read_text(encoding="utf-8", errors="replace") if args.pairs else ""
    rows, missing = contrast_check(css, pairs_text, args.require_on)
    judged = [r for r in rows if r["status"] != "skip"]
    bad = [r for r in rows if r["status"] == "fail"]
    skipped = [] if args.allow_skip else [r for r in rows if r["status"] == "skip"]
    if args.json:
        n_skip = sum(r["status"] == "skip" for r in rows)  # cả khi `--allow-skip` (review #162)
        print(json.dumps({"pairs": rows, "missing_on": missing, "skipped": n_skip}, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            mark = {"ok": "✓", "fail": "✗", "skip": "–"}[str(r["status"])]
            tail = f"{r['ratio']}:1 (cần ≥ {r['min']})" if "ratio" in r else str(r["why"])
            print(f"{mark} [{r['theme']}] {r['fg']} trên {r['bg']}  {tail}")
        for m in missing:
            print(f"✗ {m}: không có token chữ đi kèm (--on-…/…-foreground) — agent sẽ tự đặt chữ trắng/đen (UX-DS-020)")
    if not judged:
        print(
            "✗ Không có cặp nào để kiểm: khai cặp tường minh bằng --pairs hoặc đặt tên theo --X/--X-foreground.",
            file=sys.stderr,
        )
        return 1
    if not args.json:
        print(f"{len(judged)} cặp đã kiểm, {len(bad)} đỏ, {len(missing)} thiếu token chữ.")
    if skipped:  # cặp không phán được không phải cặp đạt (UX-DS-003 "mọi cặp", AUD-XFEAT-006)
        print(
            f"✗ {len(skipped)} cặp không đọc được màu (color-mix/lab/color()/nền trong suốt): khai màu đọc được, "
            "hoặc --allow-skip và ghi lý do ở PR",
            file=sys.stderr,
        )
    return 1 if bad or missing or skipped else 0
