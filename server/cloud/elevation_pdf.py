"""Elevation PDF (A4 landscape, he + en): Yuval's שרטוט-2 drawing code (draw.py: draw_wall, wall_extent, qty_table,
header, page_drawing – our copy, changes listed in vendor/yuval/SOURCES.md) on the analysis in elevation.py.

Two versions (T-012):
- customer copy (D-91): numbered fronts, empty dimension lines to fill in on site, no mm anywhere;
- with mm (D-113, D-111): built only when a scale is given (the real width of one front, 100–3000 mm). mm are printed
  only on the wall of that front and on walls with a front linked to it by "same size as" (`size_like`), each wall
  scaled from its own linked front; other walls get no mm and a note. The API keeps this version switched off
  (ELEVATION_MM_ENABLED) until a server-side signed-final-quote record exists.

Fonts: the bundled Noto Sans Hebrew Regular + Bold (D-121, SIL OFL 1.1, server/fonts/NotoSansHebrew, docs/licences.md)
by default; ELEVATION_FONT_PATH (and optionally ELEVATION_FONT_BOLD_PATH) override it (config.py). Called without a font
path, English uses reportlab's built-in Helvetica (not embedded) and Hebrew refuses (FontMissing). python-bidi (LGPL, D-103) is used only through `visual()`.
All PDF wording comes from cloud/messages/pdf/{he,en}.json.
"""
import io
import json
import re
import threading
import time
from collections import deque
from pathlib import Path

from bidi.algorithm import get_display
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from .elevation import ElevationError, analyse_map

TEXTS_DIR = Path(__file__).resolve().parent / "messages" / "pdf"
LANGS = ("he", "en")
TXT = {lang: json.loads((TEXTS_DIR / f"{lang}.json").read_text(encoding="utf-8")) for lang in LANGS}
MM_STEP = 5            # sizes are rounded to 5 mm: photo-based sizes must not look exact (D-113)
MIN_MM, MAX_MM = 100, 3000          # a typed front width outside this is a typo, not a front
HEBREW = re.compile(r"[\u0590-\u05FF]")
# sizes are never printed from user text (a title like "Kitchen 3200 mm", "10 ft", "3200×600"), D-91:
# any N×N(×N) pattern, then any number followed by a length unit (metric, imperial, Hebrew, ' " ′ ″ ״)
_NUM = r"\d+(?:[.,]\d+)?"
_UNIT = (r"(?:(?:mm|cm|m|millimet(?:er|re)s?|centimet(?:er|re)s?|met(?:er|re)s?|ft|feet|foot|in|inch(?:es)?|"
         r"מ[״\"]מ|ס[״\"]מ|מ'|מטר(?:ים)?|סנטימטר(?:ים)?|מילימטר(?:ים)?|אינץ['׳]?|רגל)(?![A-Za-z\u0590-\u05FF])"
         r"|'|\"|′|″|״|׳|’|”)")
DIMS_IN_TEXT = re.compile(rf"{_NUM}\s*{_UNIT}?\s*(?:[x×X*]\s*{_NUM}\s*{_UNIT}?\s*)+", re.IGNORECASE)
SIZE_IN_TEXT = re.compile(rf"{_NUM}\s*{_UNIT}", re.IGNORECASE)


class FontMissing(RuntimeError):
    """Hebrew asked for, but ELEVATION_FONT_PATH is not set."""


class ScaleInvalid(ValueError):
    """The scale front is not in a drawn wall, or its width is outside MIN_MM–MAX_MM."""


class TooManyFronts(ValueError):
    pass


class ElevationTimeout(TimeoutError):
    pass


def safe_title(title: str, lang: str, builtin_font: bool) -> str:
    """User text for the header / PDF metadata: no sizes in it; a neutral title when it can't be shown right."""
    t = SIZE_IN_TEXT.sub("", DIMS_IN_TEXT.sub("", title or ""))
    t = re.sub(r"\s{2,}", " ", t).strip(" -–·,")
    if lang == "en" and HEBREW.search(t):
        t = ""                                   # Hebrew in a left-to-right English header would come out garbled
    if builtin_font:
        try:
            t.encode("cp1252")
        except UnicodeEncodeError:
            t = ""
    return t or TXT[lang]["neutral_title"]


def visual(s: str) -> str:
    """Logical → display order (right-to-left). The only use of python-bidi (docs/licences.md)."""
    return get_display(s)


_fonts_lock = threading.Lock()
_registered: dict[str, str] = {}


def _font(path: str) -> str:
    with _fonts_lock:
        name = _registered.get(path)
        if name is None:
            name = f"RulerFont{len(_registered) + 1}"
            pdfmetrics.registerFont(TTFont(name, path))
            _registered[path] = name
        return name


def fonts(lang: str, font_path: str | None = None, bold_path: str | None = None) -> tuple[str, str]:
    if font_path:
        reg = _font(font_path)
        return reg, (_font(bold_path) if bold_path else reg)
    if lang == "he":
        raise FontMissing("ELEVATION_FONT_PATH")
    return "Helvetica", "Helvetica-Bold"


M = 28                 # page margin (pt)
FOOT_Y = 20            # footer baseline: at least 18 pt above the paper edge, clear of the printer's edge (L3)
LEGEND_W = 150         # one legend column (pt); a second column is added when one is too tall (L4)
GAP = 6                # between zones (pt)
CODES = "BWTPG"        # row codes, in legend order


class _Doc:
    """Canvas + language + fonts + scale. Keeps every string drawn (display order) for the tests, and its box with the
    zone it belongs to (layout rule L5: no text box leaves its zone, no two zones meet)."""

    def __init__(self, c, lang, reg, bold, scales=None, deadline=None, pw=0.0, ph=0.0):
        self.c, self.lang, self.R, self.B = c, lang, reg, bold
        self.scales = scales or {}                   # wall index -> mm per unit (only walls with a measured front)
        self.scaled = scales is not None             # the mm version
        self.k = None                                # scale of the wall being drawn
        self.deadline = deadline
        self.T = TXT[lang]
        self.pw, self.ph = pw, ph
        self.texts: list[str] = []
        self.zone = "page"                           # zone of the text being drawn
        self.zones: dict[str, tuple[float, float, float, float]] = {}
        self.boxes: list[tuple[str, tuple[float, float, float, float], str]] = []

    def check_time(self) -> None:
        if self.deadline is not None and time.monotonic() > self.deadline:
            raise ElevationTimeout()

    def s(self, text: str) -> str:
        return visual(text) if self.lang == "he" else text

    def text(self, how: str, x: float, y: float, s: str, font: str, size: float) -> None:
        self.c.setFont(font, size)
        getattr(self.c, how)(x, y, s)
        self.texts.append(s)
        w = pdfmetrics.stringWidth(s, font, size)
        x0 = x if how == "drawString" else x - w if how == "drawRightString" else x - w / 2
        asc, desc = pdfmetrics.getAscentDescent(font, size)
        self.boxes.append((self.zone, (x0, y + desc, x0 + w, y + asc), s))

    def mm(self, units: float) -> int:
        return int(MM_STEP * round(units * self.k / MM_STEP))

    def with_unit(self, n: int) -> str:
        return self.s(f"{n} {self.T['unit']}")

    # page furniture mirrors in Hebrew (start = right); the kitchen drawing never does
    def X(self, u: float) -> float:
        """Page x of a distance `u` from the start side of the page."""
        return u if self.lang == "en" else self.pw - u

    def put(self, align: str, u: float, y: float, s: str, font: str, size: float) -> None:
        """One line of page-furniture text at `u` from the start side; align = start / end / centre (reading order)."""
        if align == "centre":
            how = "drawCentredString"
        else:
            how = "drawString" if (align == "start") == (self.lang == "en") else "drawRightString"
        self.text(how, self.X(u), y, self.s(s), font, size)

    def rect_u(self, u: float, y: float, w: float, h: float, **kw) -> None:
        self.c.rect(min(self.X(u), self.X(u + w)), y, w, h, **kw)

    def set_zone(self, name: str, u0: float, y0: float, u1: float, y1: float) -> None:
        x0, x1 = sorted((self.X(u0), self.X(u1)))
        self.zones[name] = (x0, y0, x1, y1)
        self.zone = name

    def wrap(self, s: str, font: str, size: float, width: float) -> list[str]:
        """Logical lines of `s` no wider than `width` (measured in the real font). A word wider than a line is cut."""
        fits = lambda t: pdfmetrics.stringWidth(t, font, size) <= width  # noqa: E731
        lines, cur = [], ""
        for word in s.split():
            while not fits(word):                       # one long word: cut it where it still fits
                n = max(1, max(i for i in range(1, len(word) + 1) if fits(word[:i]) or i == 1))
                if cur:
                    lines.append(cur); cur = ""
                lines.append(word[:n]); word = word[n:]
            t = f"{cur} {word}" if cur else word
            if fits(t):
                cur = t
            else:
                lines.append(cur); cur = word
        if cur:
            lines.append(cur)
        return lines or [""]


def wall_name(T, i: int) -> str:
    names = T["walls"]
    return names[i] if i < len(names) else str(i + 1)


# ---------- drawing, from draw.py ----------
def draw_wall(d: _Doc, w, X, Y, S, fs_max=12):
    """X, Y = top-left corner in points; S = points per unit; y grows downwards."""
    c, T = d.c, d.T
    P = lambda x, y: (X + x * S, Y - y * S)  # noqa: E731
    c.setStrokeColorRGB(0, 0, 0)
    bi = w["base"]
    allx0 = min(b[0] for b in w["boxes"].values()); allx1 = max(b[2] for b in w["boxes"].values())
    if bi:                                                       # floor line and plinth
        c.setLineWidth(0.5); c.setDash()
        fy = bi["floor_y"]
        c.line(*P(allx0 - 0.02, fy), *P(allx1 + 0.02, fy))
        c.setLineWidth(0.35); c.setDash(2, 2)
        low = max(bb[3] for bb in w["boxes"].values())
        for b in w["boxes"].values():
            if abs(b[3] - low) < 0.01:
                c.line(*P(b[0], b[3]), *P(b[0], fy)); c.line(*P(b[2], b[3]), *P(b[2], fy))
        c.setDash()
        has_base_row = bi["ct_y"] is not None and any(w["cat"][k] == "B" for k in w["boxes"])
        if has_base_row:                                         # countertop
            c.setLineWidth(0.7)
            x0, x1, y = bi["ct_x0"] - 0.01, bi["ct_x1"] + 0.01, bi["ct_y"]
            c.rect(*P(x0, y), (x1 - x0) * S, bi["ct_t"] * S, stroke=1, fill=0)
            c.setFillGray(0.4)
            px, py = P(x1 + 0.015, y)
            d.text("drawString", px, py + 1, d.s(T["ct"]), d.R, 6.5); c.setFillGray(0)
        c.setFillGray(0.4)
        px, py = P(allx1 + 0.025, fy)
        d.text("drawString", px, py + 1.5, d.s(T["pl"]), d.R, 6.5); c.setFillGray(0)
    for h in w["holes"]:                                         # appliances / openings
        b = h["box"]; c.setLineWidth(0.5); c.setDash(3, 2)
        c.rect(X + b[0] * S, Y - b[3] * S, (b[2] - b[0]) * S, (b[3] - b[1]) * S, stroke=1, fill=0)
        c.setDash(); c.setFillGray(0.35)
        t = T.get(h["name"], "?"); t = d.s(t)
        cx, cy = P((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        d.text("drawCentredString", cx, cy - 3, t, d.B if t == "?" else d.R, 11 if t == "?" else 7.5)
        c.setFillGray(0)
    for k, b in w["boxes"].items():                              # fronts
        d.check_time()
        c.setLineWidth(0.9); c.setDash()
        c.rect(X + b[0] * S, Y - b[3] * S, (b[2] - b[0]) * S, (b[3] - b[1]) * S, stroke=1, fill=0)
        lab = w["label"][k]
        wpt, hpt = (b[2] - b[0]) * S, (b[3] - b[1]) * S
        fs = max(5.5, min(fs_max, hpt * 0.45, wpt / (0.78 * len(lab) + 0.7)))
        cx, cy = P((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        cap = f"{d.mm(b[2] - b[0])}×{d.mm(b[3] - b[1])}" if d.k else None
        room = bool(cap) and hpt > 3 * fs
        dy = fs * 0.36 - (fs * 0.35 if room else 0)
        d.text("drawCentredString", cx, cy - dy, lab, d.B, fs)
        if cap:
            c.setFillGray(0.35)
            d.text("drawCentredString", cx, cy - dy - fs * 0.95, cap, d.R, max(5, fs * 0.55 if room else 5))
            c.setFillGray(0)
    # dimension lines: empty (to fill in with a pen) on the customer copy; numbers only in the mm version
    c.setStrokeGray(0.6); c.setLineWidth(0.3)
    xs = sorted(set(round(v, 4) for b in w["boxes"].values() for v in (b[0], b[2])))
    ys = sorted(set(round(v, 4) for b in w["boxes"].values() for v in (b[1], b[3])))
    ybot = (bi["floor_y"] if bi else max(ys)) + 0.07
    yy = Y - ybot * S
    c.line(X + xs[0] * S, yy, X + xs[-1] * S, yy)
    for x in xs:
        c.line(X + x * S, yy - 3, X + x * S, yy + 3)
    yy2 = Y - (ybot + 0.06) * S
    c.line(X + xs[0] * S, yy2, X + xs[-1] * S, yy2)
    for x in (xs[0], xs[-1]):
        c.line(X + x * S, yy2 - 3, X + x * S, yy2 + 3)
    xr = X + (max(xs) + 0.06) * S
    c.line(xr, Y - ys[0] * S, xr, Y - ys[-1] * S)
    for y in ys:
        c.line(xr - 3, Y - y * S, xr + 3, Y - y * S)
    c.setStrokeGray(0)
    if d.k:
        c.setFillGray(0.25)
        for a, b in zip(xs, xs[1:]):
            if (b - a) * S > 16 and d.mm(b - a) > 0:
                d.text("drawCentredString", X + (a + b) / 2 * S, yy + 2, str(d.mm(b - a)), d.R, 5.5)
        d.text("drawCentredString", X + (xs[0] + xs[-1]) / 2 * S, yy2 + 2, d.with_unit(d.mm(xs[-1] - xs[0])), d.R, 6.5)
        c.setFillGray(0)


def wall_extent(w):
    xs = [v for b in w["boxes"].values() for v in (b[0], b[2])]
    ys = [v for b in w["boxes"].values() for v in (b[1], b[3])]
    bi = w["base"]
    ybot = (bi["floor_y"] if bi else max(ys)) + 0.15
    return min(xs) - 0.03, min(ys) - 0.05, max(xs) + 0.12, ybot


def table_rows(d: _Doc, A):
    T = d.T
    walls = A["walls"]
    rows = []
    for i, w in enumerate(walls):
        nm = f"{T['wall']} {wall_name(T, i)}" if len(walls) > 1 else T["kitchen"]
        if not w["drawn"]:
            nm += " " + T["nd"]
        ct, (lo, hi) = w["counts"], w["units"]
        rows.append([nm, ct["door"], ct["drawer"], ct["panel"], ct["total"], f"{lo}" if lo == hi else f"{lo}–{hi}"])
    if len(walls) > 1:
        tot = [T["kitchen"]] + [sum(r[j] for r in rows) for j in range(1, 5)]
        lo = sum(w["units"][0] for w in walls); hi = sum(w["units"][1] for w in walls)
        tot.append(f"{lo}" if lo == hi else f"{lo}–{hi}"); rows.append(tot)
    return list(T["qty"]), [92, 40, 44, 40, 36, 48], rows


def qty_table(d: _Doc, A, pw, y0, warnings):
    """Zone "table": the counts table at the start side, warnings at the end side, bottom at y0. → the zone's top."""
    c, lang = d.c, d.lang
    hdr, cw, rows = table_rows(d, A)
    rh, fs = 11, 7.5
    tw = sum(cw)
    wfs, wlh = 7.5, 9.5
    ww = pw - 2 * M - tw - 24                                   # warnings: what is left beside the table
    wlines = [ln for t in warnings for ln in d.wrap(t, d.R, wfs, ww)]
    h = max(rh * (len(rows) + 1) + 6, wlh * len(wlines) + 6)
    d.set_zone("table", M, y0, pw - M, y0 + h)
    yh = y0 + h - 8                                             # header baseline
    if lang == "he":
        cw = cw[::-1]; hdr = [visual(x) for x in hdr[::-1]]
        rows = [[visual(x) if isinstance(x, str) else x for x in r][::-1] for r in rows]
    x0 = M if lang == "en" else pw - M - tw                    # start side
    y = yh
    xx = x0
    for wd, t in zip(cw, hdr):
        if t:
            d.text("drawCentredString", xx + wd / 2, y, str(t), d.B, fs)
        xx += wd
    c.setLineWidth(0.5); c.line(x0, y - 3, x0 + tw, y - 3)
    for ri, r in enumerate(rows):
        y -= rh; last = ri == len(rows) - 1 and len(rows) > 1
        xx = x0
        for wd, t in zip(cw, r):
            d.text("drawCentredString", xx + wd / 2, y, str(t), d.B if last else d.R, fs); xx += wd
        c.setStrokeGray(0.75 if not last else 0); c.setLineWidth(0.3); c.line(x0, y - 3, x0 + tw, y - 3); c.setStrokeGray(0)
    if wlines:
        c.setFillColorRGB(0.6, 0.1, 0.1)
        for i, ln in enumerate(wlines):
            d.put("end", pw - M, yh - i * wlh, ln, d.R, wfs)
        c.setFillGray(0)
    return y0 + h


def header(d: _Doc, pw, ph, name, date_text, note):
    c, T, lang = d.c, d.T, d.lang
    m = M
    lw, lh = 120, 40
    d.set_zone("header", m, ph - m - lh - 6, pw - m, ph - 8)
    c.setLineWidth(0.6); c.setDash(3, 2); c.setStrokeGray(0.5)
    lx = m if lang == "en" else pw - m - lw
    c.rect(lx, ph - m - lh, lw, lh); c.setDash(); c.setStrokeGray(0)
    c.setFillGray(0.5)
    d.text("drawCentredString", lx + lw / 2, ph - m - lh / 2 - 4, d.s(T["logo"]), d.R, 10); c.setFillGray(0)
    title = T["title_mm"] if d.scaled else T["title"]
    line2 = f"{T['date']}: {date_text}   ·   {name}"
    if lang == "en":
        d.text("drawRightString", pw - m, ph - m - 14, title, d.B, 15)
        d.text("drawRightString", pw - m, ph - m - 28, line2, d.R, 8.5)
        d.text("drawRightString", pw - m, ph - m - 40, note, d.R, 8.5)
    else:
        d.text("drawRightString", pw - m - lw - 12, ph - m - 14, visual(title), d.B, 15)
        d.text("drawRightString", pw - m - lw - 12, ph - m - 28, visual(line2), d.R, 8.5)
        d.text("drawRightString", pw - m - lw - 12, ph - m - 40, visual(note), d.R, 8.5)
    c.setLineWidth(0.4); c.line(m, ph - m - lh - 8, pw - m, ph - m - lh - 8)
    return ph - m - lh - 8                                      # the header rule: the zones below stay under it


def footer(d: _Doc, pw, page=1, npages=1):
    """L2: the footer band holds the page number only, at the end side; the legend is never here (L7: its own call)."""
    d.set_zone("footer", M, FOOT_Y - 6, pw - M, FOOT_Y + 11)
    d.c.setStrokeGray(0.8); d.c.setLineWidth(0.4)
    d.c.line(M, FOOT_Y + 13, pw - M, FOOT_Y + 13); d.c.setStrokeGray(0)
    d.put("end", pw - M, FOOT_Y, d.T["page"].format(n=page, total=npages), d.R, 7)


def notes(d: _Doc, pw, texts, y0):
    """Zone "note": the note lines above the footer band, wrapped to the page width. → the zone's top."""
    fs, lh = 6.5, 8.5
    lines = [ln for t in texts for ln in d.wrap(t, d.R, fs, pw - 2 * M)]
    d.set_zone("note", M, y0, pw - M, y0 + lh * len(lines) + 2)
    d.c.setFillGray(0.3)
    for i, ln in enumerate(lines):
        d.put("start", M, y0 + 3 + lh * (len(lines) - 1 - i), ln, d.R, fs)
    d.c.setFillGray(0)
    return y0 + lh * len(lines) + 2


# ---------- legend (L4): a box in the legend column at the end side of the drawing ----------
LEG_FS, LEG_LH, LEG_TITLE = 7.5, 9.5, 16
LEG_TEXT_U = 30                                                 # text start inside a column (after the symbol)


def legend_rows(d: _Doc, walls) -> list[tuple[str, str, str]]:
    """(kind, payload, label) of every legend row used on this page. Row codes as a boxed letter + one word (B2)."""
    used = {w["cat"][k] for w in walls for k in w["boxes"]}
    names = dict(d.T["codes"])
    return [("code", c, names[c]) for c in CODES if c in used]


def legend_size(d: _Doc, rows, avail_h):
    """→ (columns: list of [(row, lines, h)], width, height). Rows are measured in the real font; a second column
    is used when one column would be taller than the room."""
    tw = LEGEND_W - LEG_TEXT_U - 8
    items = []
    for r in rows:
        lines = d.wrap(r[2], d.R, LEG_FS, tw)
        items.append((r, lines, max(12.0, LEG_LH * len(lines) + 2.5)))
    total = LEG_TITLE + sum(h for *_, h in items) + 6
    if total <= avail_h or len(items) < 2:
        return [items], LEGEND_W, total
    half, acc, cut = (total - LEG_TITLE) / 2, 0.0, len(items)
    for i, (*_, h) in enumerate(items):
        acc += h
        if acc >= half:
            cut = i + 1
            break
    cols = [items[:cut], items[cut:]]
    return cols, 2 * LEGEND_W, LEG_TITLE + max(sum(h for *_, h in col) for col in cols) + 6


def draw_symbol(d: _Doc, kind, payload, u, y):
    """The symbol of one legend row in a 16 × 10 box whose start-side bottom corner is (u, y)."""
    c = d.c
    if kind == "code":
        c.setFillGray(0.92); d.rect_u(u, y, 14, 10, stroke=0, fill=1); c.setFillGray(0)
        d.text("drawCentredString", d.X(u + 7), y + 2.5, payload, d.B, 7)


def legend(d: _Doc, pw, rows, y_top, avail_h):
    """Draws the legend box at the end side, top at y_top. → its width (0 when there is nothing to list)."""
    if not rows:
        return 0
    cols, lw, lh = legend_size(d, rows, avail_h)
    u0 = pw - M - lw
    d.set_zone("legend", u0, y_top - lh, pw - M, y_top)
    d.c.setStrokeColorRGB(0.81, 0.8, 0.76); d.c.setLineWidth(0.6)
    d.rect_u(u0, y_top - lh, lw, lh, stroke=1, fill=0); d.c.setStrokeGray(0)
    d.put("start", u0 + 8, y_top - 12, d.T["legend_title"], d.B, 9)
    for ci, col in enumerate(cols):
        cu = u0 + ci * LEGEND_W
        y = y_top - LEG_TITLE - 4
        for (kind, payload, _), lines, h in col:
            draw_symbol(d, kind, payload, cu + 8, y - 8)
            for i, ln in enumerate(lines):
                d.put("start", cu + LEG_TEXT_U, y - 6 - i * LEG_LH, ln, d.R, LEG_FS)
            y -= h
    return lw


def page_drawing(d: _Doc, A, pw, ph, name, date_text, note):
    """L1 zones, top to bottom: header · drawing + legend column · table + warnings · note line · footer band. Each
    zone is measured first; the drawing's scale is chosen last, so the drawing shrinks instead of overlapping (L4)."""
    c, T = d.c, d.T
    walls = [w for w in A["walls"] if w["drawn"]]
    if not walls:
        raise ElevationError("NOTHING_DRAWN")
    head_bottom = header(d, pw, ph, name, date_text, note)
    footer(d, pw)
    note_top = notes(d, pw, [T["qnote"], T["unote"]], FOOT_Y + 14)
    warn = [T["skipped"]] if any(not w["drawn"] for w in A["walls"]) else []
    table_top = qty_table(d, A, pw, note_top + GAP, warn)
    y_lo, y_hi = table_top + GAP, head_bottom - 4
    lw = legend(d, pw, legend_rows(d, walls), y_hi, y_hi - y_lo)
    u_lo, u_hi = M, pw - M - (lw + 12 if lw else 0)             # the drawing's room, from the start side
    d.set_zone("drawing", u_lo, y_lo, u_hi, y_hi)
    x_lo, x_hi = d.zones["drawing"][0], d.zones["drawing"][2]   # the drawing itself is never mirrored
    # wall heads: name, and the D-111 "no sizes" note, wrapped to the wall's room
    ext = [wall_extent(w) for w in walls]
    gap = 0.18
    totw = sum(e[2] - e[0] for e in ext) + gap * (len(walls) - 1)
    toth = max(e[3] - e[1] for e in ext)
    side = max(pdfmetrics.stringWidth(d.s(T[k]), d.R, 6.5) for k in ("ct", "pl")) + 4   # labels right of the counter
    S = min((x_hi - x_lo - side) / totw, (y_hi - y_lo - 30) / toth)
    no_sc = {}
    for w, e in zip(walls, ext):
        wi = A["walls"].index(w)
        if d.scaled and d.scales.get(wi) is None:
            no_sc[wi] = d.wrap(T["no_scale"], d.R, 6.5, max((e[2] - e[0]) * S, 150))
    extra = max((len(v) for v in no_sc.values()), default=0)
    yl = y_hi - 11                                              # wall-name baseline
    top = yl - 9 - max(0, extra - 1) * 8
    S = min(S, (top - 18 - y_lo - 2) / toth)
    x = x_lo + ((x_hi - x_lo - side) - totw * S) / 2
    for w, e in zip(walls, ext):                # walls stay in photo order (left → right) in both languages
        wi = A["walls"].index(w)
        d.k = d.scales.get(wi)
        X = x - e[0] * S; Y = top - 14 + e[1] * S
        if len(A["walls"]) > 1:
            lbl = f"{T['wall']} {wall_name(T, wi)}"
            d.text("drawString", X + e[0] * S, yl, d.s(lbl), d.B, 10)
        if wi in no_sc:                         # D-111: no measured front on this wall – no mm, and say so
            c.setFillColorRGB(0.6, 0.1, 0.1)
            for i, ln in enumerate(no_sc[wi]):
                d.text("drawString", min(X + e[0] * S, x_hi - pdfmetrics.stringWidth(d.s(ln), d.R, 6.5)),
                       yl - 10 - 8 * i, d.s(ln), d.R, 6.5)
            c.setFillGray(0)
        draw_wall(d, w, X, Y - 4, S)
        x += (e[2] - e[0] + gap) * S


# ---------- ours ----------
def linked_fronts(fronts: list[dict], front_id: str) -> set[str]:
    """The measured front and every front linked to it by "same size as" (`size_like`, either way, chains too)."""
    nb: dict[str, set[str]] = {}
    for f in fronts:
        o = f.get("size_like")
        if isinstance(o, str) and o:
            nb.setdefault(f["id"], set()).add(o); nb.setdefault(o, set()).add(f["id"])
    seen, todo = {front_id}, deque([front_id])
    while todo:
        for o in nb.get(todo.popleft(), ()):
            if o not in seen:
                seen.add(o); todo.append(o)
    return seen


def wall_scales(A, fronts: list[dict], front_id: str, width_mm: float) -> tuple[dict[int, float], str]:
    """D-111: one typed front width → mm per unit, per wall. Only the measured front's wall and walls holding a front
    linked to it by "same size as" get a scale, each from its own front; other walls none (no assumed scale)."""
    if not (MIN_MM <= width_mm <= MAX_MM):
        raise ScaleInvalid("width")
    linked = linked_fronts(fronts, front_id)
    scales, label = {}, None
    for i, w in enumerate(A["walls"]):
        if not w["drawn"]:
            continue
        if front_id in w["boxes"]:
            label = w["label"][front_id]
            order = [front_id]
        else:
            order = sorted(f for f in linked if f in w["boxes"])
        for f in order:
            b = w["boxes"][f]
            if b[2] - b[0] > 0:
                scales[i] = width_mm / (b[2] - b[0])
                break
    if label is None or not scales:
        raise ScaleInvalid("front")
    return scales, label


def render_pdf(A, fronts: list[dict], lang: str, *, title: str, date_text: str, font_path=None, bold_path=None,
               scale: dict | None = None, deadline: float | None = None, layout: dict | None = None):
    """Draw an analysed elevation. → (pdf bytes, strings drawn in display order). `layout` (tests): filled with the
    page's zones and every text box (rule L5)."""
    if lang not in LANGS:
        raise ValueError(lang)
    reg, bold = fonts(lang, font_path, bold_path)
    T = TXT[lang]
    title = safe_title(title, lang, builtin_font=not font_path)
    scales, note = None, T["note"]
    if scale is not None:
        width_mm = float(scale["width_mm"])
        scales, label = wall_scales(A, fronts, scale["front_id"], width_mm)
        note = T["note_mm"].format(front=label, width=f"{width_mm:g}", unit=T["unit"], step=MM_STEP)
    buf = io.BytesIO()
    pw, ph = landscape(A4)
    c = canvas.Canvas(buf, pagesize=(pw, ph), invariant=1)
    c.setTitle(title); c.setAuthor(""); c.setCreator("Ruler")
    d = _Doc(c, lang, reg, bold, scales, deadline, pw, ph)
    page_drawing(d, A, pw, ph, title, date_text, note)
    d.check_time()
    if layout is not None:
        layout.update(zones=dict(d.zones), boxes=list(d.boxes), page=(pw, ph))
    c.showPage(); c.save()
    return buf.getvalue(), d.texts


def build_pdf(map_doc: dict, width: int, height: int, lang: str, *, title: str, date_text: str,
              font_path: str | None = None, bold_path: str | None = None, scale: dict | None = None,
              max_fronts: int | None = None, timeout_s: float | None = None):
    """→ (pdf bytes, strings drawn in display order). No scale = customer copy, no mm (D-91).
    Raises FontMissing, ElevationError, ScaleInvalid, TooManyFronts, ElevationTimeout."""
    if lang not in LANGS:
        raise ValueError(lang)
    fonts(lang, font_path, bold_path)                    # refuse before the slow part
    deadline = None if timeout_s is None else time.monotonic() + timeout_s
    fronts = map_doc.get("fronts", [])
    if max_fronts is not None and len(fronts) > max_fronts:
        raise TooManyFronts(max_fronts)
    A = analyse_map(map_doc, width, height)
    if deadline is not None and time.monotonic() > deadline:
        raise ElevationTimeout()
    return render_pdf(A, fronts, lang, title=title, date_text=date_text, font_path=font_path, bold_path=bold_path,
                      scale=scale, deadline=deadline)
