"""Elevation PDF (A4 landscape, he + en): Yuval's שרטוט-2 drawing code (draw.py: draw_wall, wall_extent, qty_table,
header, page_drawing – our copy, changes listed in vendor/yuval/SOURCES.md) on the analysis in elevation.py.

Two versions (T-012):
- customer copy (D-91): numbered fronts, empty dimension lines to fill in on site, no mm anywhere;
- with mm (D-113, D-111): built only when a scale is given (the real width of one front, 100–3000 mm). mm are printed
  only on the wall of that front and on walls with a front linked to it by "same size as" (`size_like`), each wall
  scaled from its own linked front; other walls get no mm and a note. Each front shows its order size – the estimate
  snapped to the standard sizes (cloud/sizes.py, the same rule and data as the app's measure sheet, CTO 2026-12-18) –
  with the size measured from the photo small beside it when they differ ("from photo"). Dimension chains (T-020 r4,
  CTO): the overall is the true length rounded once (1 mm / 1/16"), the segments add up to it exactly, every one printed
  (r5: a narrow one outside the chain with a leader line).
  T-020 (D-161, CTO 12-18): a quote stamped in inches gets a sheet in inches – every size AND every chain to 1/16"
  (cloud/sizes.py `inches_text`, the app's formatter; r2, CTO C), NO snapping (no US standard list yet). The units come
  from the quote's stamp (the request), never the account's country; no stamp = mm (r2, Vera 1–2). A front the quote
  has typed / measured sizes for orders exactly those (r2, owner-eye 6), with the photo's size small beside it. The API keeps this version switched off
  (ELEVATION_MM_ENABLED) until a server-side signed-final-quote record exists.

Fonts: the bundled Noto Sans Hebrew Regular + Bold (D-121, SIL OFL 1.1, server/fonts/NotoSansHebrew, docs/licences.md)
by default; ELEVATION_FONT_PATH (and optionally ELEVATION_FONT_BOLD_PATH) override it (config.py). Called without a font
path, English uses reportlab's built-in Helvetica (not embedded) and Hebrew refuses (FontMissing). python-bidi (LGPL, D-103) is used only through `visual()`.
All PDF wording comes from cloud/messages/pdf/{he,en}.json.

Elevation (b), design 2026-12-17 §3: when the map carries openings (the carpenter opened the editor's Openings mode),
each front gets its fill (door light blue, drawer white, toe kick green) and Yuval's symbols – dashed apex = hinge side,
lift-up, drawer grip, "Fixed", handles; hinge cups with their mm and the orange "?" of an unconfirmed guess only on the
ordering sheet (mm version). The PDF never guesses (CTO Q14): it reads `opening` / `opening_src` from the map and the
defaults from schema/hinge-rules.json (cloud/openings.py). Unconfirmed fronts are a warning line, never a refusal (Q13).
"""
import io
import math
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
from .mapdoc import front_kind
from . import openings as OP
from . import sizes as SZ

TEXTS_DIR = Path(__file__).resolve().parent / "messages" / "pdf"
LANGS = ("he", "en")
TXT = {lang: json.loads((TEXTS_DIR / f"{lang}.json").read_text(encoding="utf-8")) for lang in LANGS}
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


LRM = "\u200e"


def visual(s: str) -> str:
    """Logical → display order (right-to-left). The only use of python-bidi (docs/licences.md). T-042 P1b: a
    left-to-right mark (LRM) put before a kitchen number keeps "7 · B2" one left-to-right run inside a Hebrew line; it
    has done its work once the order is set, so it is never drawn."""
    return get_display(s).replace(LRM, "")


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
WARN_MIN_W = 120       # T-045: the narrowest warnings column beside the counts table (pt); less → under the table
CODES = "WTBPG"        # row codes, in legend and list order: wall row, tall, base (owner's eye F20), then P, G
# O3 (interim, CTO 2026-12-18): Hebrew keeps the Latin codes; the message "codes_note" (empty in English) adds one
# legend line saying so. The one swap if the owner chooses Hebrew letters: the letters here + that message.
CODE_NOTE = "codes_note"
# elevation (b): fills follow owner-eye rule A5 (as q-elevation.html); symbols dark grey, not Yuval's tan (design §3.1)
FILL = {"door": (0xDC / 255, 0xEB / 255, 0xF5 / 255), "drawer": (1, 1, 1), "kick": (0xDD / 255, 0xEE / 255, 0xD6 / 255)}
INK = (0x4A / 255, 0x47 / 255, 0x40 / 255)
CUP_INK = (0.72, 0.33, 0.04)                                     # cup distances: dark orange (his are brown)
GUESS_INK = (0.93, 0.45, 0.05)
HANDLE_COUNTED = ("bar", "knob")                                 # the "Handles" column: bought pieces


class _Doc:
    """Canvas + language + fonts + scale. Keeps every string drawn (display order) for the tests, and its box with the
    zone it belongs to (layout rule L5: no text box leaves its zone, no two zones meet)."""

    def __init__(self, c, lang, reg, bold, scales=None, deadline=None, pw=0.0, ph=0.0, units="mm"):
        self.c, self.lang, self.R, self.B = c, lang, reg, bold
        self.units = units                           # T-020: "mm" or "in" (the account country's, cloud/locale.py)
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
        self.chains: list[tuple[float, float, float]] = []   # height chains drawn: (x, y bottom, y top) in points
        self.fronts: dict[str, dict] = {}            # elevation (b): map fronts by id (opening, hinges, handle)
        self.open = False                            # the map carries openings: fills and symbols are drawn
        self.kitchen_handle: dict | None = None      # the map's handle_default
        self.order: dict[str, tuple[float, float, float, float]] = {}   # front id → order w, h (snapped), measured w, h (mm)
        self.typed: set[str] = set()                 # T-020 r2: fronts whose order size is the quote's typed size
        # T-042 P1b (D-211): the job's kitchen-wide numbers (front id → number), when the job has a kitchen; a front
        # is then named by its number with the photo's code small beside it ("7 · B2"); empty = as before
        self.numbers: dict[str, int] = {}
        # T-042 P1b owner's eye FIX 4: the page's photo number in a job of 2+ photos – its counts are that photo's, so
        # the counts row says «תמונה N» / "Photo N", never «כל המטבח» / "Kitchen" (a customer would read a wrong total)
        self.photo_no: int | None = None

    def name(self, w, k) -> str:
        """A front's name in the sheet's texts: "7 · B2" with a kitchen number, else its code (B2)."""
        n = self.numbers.get(k)
        if n is None:
            return w["label"][k]
        return f"{LRM if self.lang == 'he' else ''}{n} · {w['label'][k]}"   # LRM: one run in a Hebrew line

    def name_order(self, w, k):
        """Lists follow the kitchen numbers when there are any, else the code order (label_order)."""
        n = self.numbers.get(k)
        return (0, n, ()) if n is not None else (1, 0, label_order(w["label"][k]))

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

    def text_up(self, x: float, y: float, s: str, font: str, size: float) -> None:
        """Text turned 90° (reading upwards), centred on (x, y) with its baseline at x; its real page box is kept for
        the layout checks (T-009d r3: the height chain's numbers)."""
        self.c.saveState()
        self.c.translate(x, y); self.c.rotate(90)
        self.c.setFont(font, size)
        self.c.drawCentredString(0, 0, s)
        self.c.restoreState()
        self.texts.append(s)
        w = pdfmetrics.stringWidth(s, font, size)
        asc, desc = pdfmetrics.getAscentDescent(font, size)
        self.boxes.append((self.zone, (x - asc, y - w / 2, x - desc, y + w / 2), s))

    def backed(self, how: str, x: float, y: float, s: str, font: str, size: float, pad: float = 1.2) -> None:
        """Text on a small white backing, so a dashed symbol line never runs through it (owner's eye F7)."""
        w = pdfmetrics.stringWidth(s, font, size)
        x0 = x if how == "drawString" else x - w if how == "drawRightString" else x - w / 2
        asc, desc = pdfmetrics.getAscentDescent(font, size)
        self.c.saveState(); self.c.setFillGray(1)
        self.c.rect(x0 - pad, y + desc - pad / 2, w + 2 * pad, asc - desc + pad, stroke=0, fill=1)
        self.c.restoreState()
        self.text(how, x, y, s, font, size)

    def with_size(self, template: str, size: str) -> str:
        """`template` with "{size}" put in after the words are in display order, so "797×756" is never reversed by
        the bidi of a Hebrew line (owner's eye F3)."""
        if self.lang != "he":
            return template.format(size=size)
        return visual(template.format(size="Z")).replace("Z", size)

    def with_unit(self, n: int) -> str:
        return self.s(f"{n} {self.T['unit']}")

    # T-020: sizes as the sheet's units write them (mm: as before; inches: 1/16" also on chains (r2), no unit word – the " is
    # on each number). Size strings are drawn as they are, never through the bidi of a Hebrew line.
    def size(self, mm: float) -> str:
        """One front size: whole mm, or inches to 1/16"."""
        return SZ.inches_text(mm) if self.units == "in" else SZ.whole_mm(mm)

    def pair(self, w: float, h: float) -> str:
        """An order size "797×756" (mm, as before) or "23 5/8" × 28 1/4"" (inches)."""
        return f"{self.size(w)} × {self.size(h)}" if self.units == "in" else f"{int(w)}×{int(h)}"

    # T-020 r4: chain numbers in steps – 1/16" (inches) or 1 mm – so the overall and its segments are whole steps
    @property
    def step_mm(self) -> float:
        return SZ.MM_PER_IN / SZ.IN_STEP if self.units == "in" else 1.0

    def steps_text(self, n: int, total: bool = False) -> str | None:
        if n <= 0:
            return None
        if self.units == "in":
            return SZ.inches_text(n * self.step_mm)
        return self.with_unit(n) if total else str(n)

    def mark_width(self, s: str, font: str, size: float, approx: bool) -> float:
        w = pdfmetrics.stringWidth(s, font, size)
        return w + (pdfmetrics.stringWidth("~ ", font, size) if approx else 0)

    def mark(self, how: str, x: float, y: float, s: str, font: str, size: float, approx: bool) -> None:
        """A chain number, with "≈" before it when it comes from the photo on a wall that has typed sizes (r4)."""
        if not approx:
            return self.text(how, x, y, s, font, size)
        tw, gap, sw = (pdfmetrics.stringWidth(t, font, size) for t in ("~", " ", s))
        x0 = x - (tw + gap + sw) / 2
        tx, sx = (x0 + sw + gap, x0) if self.lang == "he" else (x0, x0 + tw + gap)
        self.c.setFont(font, size)
        self.c.drawString(sx, y, s)
        for dy in (0.13, -0.13):
            self.c.drawString(tx, y + dy * size, "~")
        asc, desc = pdfmetrics.getAscentDescent(font, size)
        self.texts += [s, "≈"]
        self.boxes.append((self.zone, (x0, y + desc, x0 + tw + gap + sw, y + asc), s))

    def mark_up(self, x: float, y: float, s: str, font: str, size: float, approx: bool) -> None:
        """A height number turned 90°, with "≈" like `mark`."""
        if not approx:
            return self.text_up(x, y, s, font, size)
        tw, gap, sw = (pdfmetrics.stringWidth(t, font, size) for t in ("~", " ", s))
        total = tw + gap + sw
        self.c.saveState()
        self.c.translate(x, y); self.c.rotate(90)
        self.c.setFont(font, size)
        self.c.drawString(-total / 2 + tw + gap, 0, s)
        for dy in (0.13, -0.13):
            self.c.drawString(-total / 2, dy * size, "~")
        self.c.restoreState()
        asc, desc = pdfmetrics.getAscentDescent(font, size)
        self.texts += [s, "≈"]
        self.boxes.append((self.zone, (x - asc, y - total / 2, x - desc, y + total / 2), s))

    def approx_backed(self, x: float, y: float, s: str, font: str, size: float, pad: float = 1.2) -> None:
        """T-020 r3 (owner-eye): a size from the photo only, centred at x with "≈" before it, as on screen (in Hebrew at
        the start = right). The PDF font has no ≈ (U+2248), so it is drawn as two stacked "~" of the same font; the
        texts kept for the checks are s, then "≈"."""
        tw, gap, sw = (pdfmetrics.stringWidth(t, font, size) for t in ("~", " ", s))
        total = tw + gap + sw
        x0 = x - total / 2
        asc, desc = pdfmetrics.getAscentDescent(font, size)
        self.c.saveState(); self.c.setFillGray(1)
        self.c.rect(x0 - pad, y + desc - pad / 2, total + 2 * pad, asc - desc + pad, stroke=0, fill=1)
        self.c.restoreState()
        tx, sx = (x0 + sw + gap, x0) if self.lang == "he" else (x0, x0 + tw + gap)
        self.c.setFont(font, size)
        self.c.drawString(sx, y, s)
        for dy in (0.13, -0.13):
            self.c.drawString(tx, y + dy * size, "~")
        self.texts += [s, "≈"]
        self.boxes.append((self.zone, (x0, y + desc, x0 + total, y + asc), s))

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
        if width <= 0:                                  # T-045: a caller with no room must say so, not loop on ""
            raise ValueError(f"wrap: no room for text (width {width:.1f} pt)")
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


def front_marks(d: _Doc, f: dict | None, row: str) -> list[str]:
    """Elevation (b): the marks drawn on one front, in legend order (same tests as the drawing)."""
    if not d.open or f is None:
        return []
    kind = front_kind(f)
    out = [f"fill_{kind}"] if kind in ("door", "drawer") else []
    o = f.get("opening")
    if o is None:
        return out
    if o in OP.SIDE_HINGED:
        out.append("apex")
    if o == "lift_up":
        out.append("lift")
    if o == "drawer":
        out.append("grip")                                       # F18: the drawer swatch shows the top line too
    if o in OP.HINGED and d.scaled:
        out.append("cup")
    if o != "fixed":
        ht = (OP.handle_of(f, kind, row, d.kitchen_handle) or {}).get("type")
        if ht in ("bar", "knob", "profile", "push"):
            out.append(ht)
    if d.scaled and f.get("opening_src") != "set":
        out.append("guess")
    return out


def front_mm(d: _Doc, b, k_mm) -> tuple[float | None, float | None]:
    """A front's width and height in mm on a wall with a scale (mm per unit), else (None, None)."""
    return ((b[2] - b[0]) * k_mm, (b[3] - b[1]) * k_mm) if k_mm else (None, None)


def unconfirmed(d: _Doc, walls) -> list[str]:
    """Labels of the fronts whose opening is still the guess (ordering sheet warning, Q13: warn, don't block)."""
    out = []
    for w in walls:
        for k in w["boxes"]:
            f = d.fronts.get(k)
            if f is not None and "opening" in f and f.get("opening_src") != "set":
                out.append((d.name_order(w, k), d.name(w, k)))
    return [x for _, x in sorted(out)]


def label_order(label: str):
    """Warning lists in reading order of the codes: the wall row first (W1, W2 …), tall T, base B, then P, G; 10 after 9."""
    m = re.match(r"(\D*)(\d*)", label)
    return (CODES.find(m[1]) % 99 if len(m[1]) == 1 else 99, m[1], int(m[2]) if m[2] else 0, label)


def handle_not_set(d: _Doc, walls) -> list[str]:
    """Labels of the fronts with an opening (not fixed) and no handle of their own or from the kitchen (D-159: an unset
    handle draws nothing; the ordering sheet lists it, Q13: warn, don't block). "None" counts as set."""
    out = []
    for w in walls:
        for k in w["boxes"]:
            f = d.fronts.get(k)
            if f is not None and f.get("opening") not in (None, "fixed") \
                    and OP.handle_of(f, front_kind(f), w["cat"][k], d.kitchen_handle) is None:
                out.append((d.name_order(w, k), d.name(w, k)))
    return [x for _, x in sorted(out)]


KCODE_SIZE = 0.65      # T-042 P1b: the photo's code beside a kitchen number, as a share of the number's size
KCODE_GAP = 0.18       # the space between the number and its code, same unit


def kitchen_label(d: _Doc, cx: float, y: float, num: str, code: str, fs: float) -> None:
    """T-042 P1b (D-211): a front's kitchen number (bold) with the photo's code small and grey beside it, centred at cx
    as one label. The drawing never mirrors, so it reads "7 · B2" in Hebrew too."""
    small = f"· {code}"
    wn = pdfmetrics.stringWidth(num, d.B, fs)
    ws = pdfmetrics.stringWidth(small, d.R, fs * KCODE_SIZE)
    x0 = cx - (wn + fs * KCODE_GAP + ws) / 2
    d.backed("drawString", x0, y, num, d.B, fs)
    d.c.setFillGray(0.35)
    d.backed("drawString", x0 + wn + fs * KCODE_GAP, y, small, d.R, fs * KCODE_SIZE)
    d.c.setFillGray(0)


def draw_opening(d: _Doc, f: dict, row: str, b, X, Y, S):
    """Elevation (b): the symbols of one front (box b in units, y down; X, Y = the wall's top-left in points)."""
    c = d.c
    o = f.get("opening")
    if o is None:
        return
    kind = front_kind(f)
    x0, x1 = X + b[0] * S, X + b[2] * S
    yt, yb = Y - b[1] * S, Y - b[3] * S                          # top and bottom edge (page y grows upwards)
    xm, ym, wpt, hpt = (x0 + x1) / 2, (yt + yb) / 2, x1 - x0, yt - yb
    c.saveState()
    c.setStrokeColorRGB(*INK); c.setFillColorRGB(*INK)
    apex = {"hinge_left": [(x1, yt), (x0, ym), (x1, yb)], "hinge_right": [(x0, yt), (x1, ym), (x0, yb)],
            "lift_up": [(x0, yb), (xm, yt), (x1, yb)], "drop_down": [(x0, yt), (xm, yb), (x1, yt)]}.get(o)
    if apex:                                                    # apex = hinge side (Yuval's convention)
        c.setLineWidth(0.7); c.setDash(4, 2.5)
        pth = c.beginPath(); pth.moveTo(*apex[0])
        for pt in apex[1:]:
            pth.lineTo(*pt)
        c.drawPath(pth, stroke=1, fill=0); c.setDash()
    if o == "drawer":
        g = min(4, hpt * 0.2)
        c.setLineWidth(0.8); c.line(x0 + 3, yt - g, x1 - 3, yt - g)
    if o == "fixed":
        d.text("drawCentredString", xm, yb + 4, d.s(d.T["fixed"]), d.R, max(4.5, min(6, hpt * 0.18)))
    if o in OP.HINGED and d.scaled:                              # cups: the ordering sheet only (sizes, D-91 / D-113)
        w_mm, h_mm = front_mm(d, b, d.k)
        cl = OP.cups(f, w_mm, h_mm)
        n = len(cl)
        for i, (edge, mm) in enumerate(cl):
            share = 0.12 + 0.76 * i / max(1, n - 1)
            if o == "lift_up":
                u = (mm / w_mm if edge == "left" else 1 - mm / w_mm) if (mm is not None and w_mm) else share
                cx, cy = x0 + u * wpt, yt - 5
            else:
                v = (mm / h_mm if edge == "top" else 1 - mm / h_mm) if (mm is not None and h_mm) else share
                cx, cy = (x0 + 5 if o == "hinge_left" else x1 - 5), yt - v * hpt
            c.setLineWidth(0.5); c.setStrokeColorRGB(*INK); c.setFillColorRGB(1, 1, 1)
            c.circle(cx, cy, 2.6, stroke=1, fill=1)
            c.setFillColorRGB(*INK); c.circle(cx, cy, 0.6, stroke=0, fill=1)
            if mm is not None and d.k:
                c.setFillColorRGB(*CUP_INK)
                lbl = SZ.inches_text(mm) if d.units == "in" else str(int(round(mm)))
                near_apex = o in OP.SIDE_HINGED and abs(cy - ym) < 7      # F7: a middle cup sits on the apex point
                ly = cy - 2 + (8 if near_apex and cy >= ym else -8 if near_apex else 0)
                if o == "lift_up":
                    d.backed("drawCentredString", cx, cy - 8.5, lbl, d.R, 5.5)
                elif o == "hinge_left":
                    d.backed("drawString", cx + 4, ly, lbl, d.R, 5.5)
                else:
                    d.backed("drawRightString", cx - 4, ly, lbl, d.R, 5.5)
                c.setFillColorRGB(*INK)
    if o != "fixed":                                             # handle
        h = OP.handle_of(f, kind, row, d.kitchen_handle) or {}
        ht, place = h.get("type"), h.get("place")
        L = min(16, 0.6 * (hpt if o in OP.SIDE_HINGED else wpt))
        if o in OP.SIDE_HINGED:
            hx = x1 - 6 if o == "hinge_left" else x0 + 6
            off = min(max(L / 2 + 3, 0.2 * hpt), hpt / 2)
            hy = {"top": yt - off, "bottom": yb + off}.get(place, ym)
            a, z = (hx, hy - L / 2), (hx, hy + L / 2)
        else:
            hx = xm
            hy = yb + min(8, 0.25 * hpt) if o == "lift_up" else yb + max(4, 0.15 * hpt) if o == "drop_down" \
                else yt - min(9, 0.4 * hpt)
            a, z = (hx - L / 2, hy), (hx + L / 2, hy)
        if ht == "bar":
            c.setLineWidth(2.2); c.setLineCap(1); c.line(*a, *z); c.setLineCap(0)
        elif ht == "knob":
            c.circle(hx, hy, 2.2, stroke=0, fill=1)
        elif ht == "push":
            d.text("drawCentredString", hx, hy - 2.2, d.s(d.T["push_mark"]), d.B, 6.5)
        elif ht == "profile":                                    # a separate grip profile above the front, not front area
            c.setFillGray(0.62); c.rect(x0, yt + 0.8, wpt, 2.4, stroke=0, fill=1)
    if d.scaled and f.get("opening_src") != "set":               # not confirmed: a working mark, ordering sheet only
        c.setFillColorRGB(*GUESS_INK)
        d.text("drawRightString", x1 - 2, yt - 8.5, "?", d.B, 8)
    c.restoreState()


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
        low = max(bb[3] for bb in w["boxes"].values())
        if d.open and fy > low:                                  # elevation (b): toe kick fill (A5)
            c.setFillColorRGB(*FILL["kick"]); c.rect(*P(allx0, fy), (allx1 - allx0) * S, (fy - low) * S, stroke=0, fill=1)
            c.setFillGray(0)
        c.setLineWidth(0.35); c.setDash(2, 2)
        for b in w["boxes"].values():
            if abs(b[3] - low) < 0.01:
                c.line(*P(b[0], b[3]), *P(b[0], fy)); c.line(*P(b[2], b[3]), *P(b[2], fy))
        c.setDash()
        has_base_row = bi["ct_y"] is not None and any(w["cat"][k] == "B" for k in w["boxes"])
        if has_base_row:                                         # countertop
            c.setLineWidth(0.7)
            # T-040: one piece per level (a lowered cooktop section steps); the label at the last piece's end
            pieces = w.get("counters") or [dict(x0=bi["ct_x0"], x1=bi["ct_x1"], y=bi["ct_y"], t=bi["ct_t"])]
            for p in pieces:
                x0, x1, y = p["x0"] - 0.01, p["x1"] + 0.01, p["y"]
                c.rect(*P(x0, y), (x1 - x0) * S, p["t"] * S, stroke=1, fill=0)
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
        f = d.fronts.get(k) if d.open else None
        fk = front_kind(f) if f is not None else None
        if fk in ("door", "drawer"):                             # elevation (b): fills (A5), then the symbols
            c.setFillColorRGB(*FILL[fk])
        c.rect(X + b[0] * S, Y - b[3] * S, (b[2] - b[0]) * S, (b[3] - b[1]) * S, stroke=1, fill=1 if fk in FILL else 0)
        c.setFillGray(0)
        if f is not None:
            draw_opening(d, f, w["cat"][k], b, X, Y, S)
        lab = w["label"][k]
        wpt, hpt = (b[2] - b[0]) * S, (b[3] - b[1]) * S
        num = d.numbers.get(k)
        if num is None:
            fs = max(5.5, min(fs_max, hpt * 0.45, wpt / (0.78 * len(lab) + 0.7)))
        else:                                                    # T-042 P1b: "7" with "· B2" small beside it
            unit = pdfmetrics.stringWidth(str(num), d.B, 1) + KCODE_GAP + pdfmetrics.stringWidth(f"· {lab}", d.R, KCODE_SIZE)
            fs = max(5.5, min(fs_max, hpt * 0.45, wpt * 0.86 / unit))
        cx, cy = P((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        od = d.order.get(k) if d.k else None
        cap = d.pair(od[0], od[1]) if od else None             # the order size (snapped estimate; inches: as measured)
        # the small second size is the photo's: "from photo" on every front (r5, owner-eye R4-1; before: "measured" on
        # snapped fronts)
        meas = (d.with_size(d.T["from_photo"], d.pair(od[2], od[3]))
                if od and d.pair(*od[:2]) != d.pair(*od[2:]) else None)
        room = bool(cap) and hpt > 3 * fs
        dy = fs * 0.36 - (fs * 0.35 if room else 0)
        if num is None:
            d.backed("drawCentredString", cx, cy - dy, lab, d.B, fs)
        else:
            kitchen_label(d, cx, cy - dy, str(num), lab, fs)
        if cap:
            # r3 (CTO): the order size is what the shop cuts – black and one step bigger; the photo's size beside it
            # stays small and grey; an order size from the photo only (not typed) gets ≈ (owner-eye)
            cs = max(5, fs * 0.55 if room else 5)
            os_ = max(6, fs * 0.66 if room else 6)
            c.setFillGray(0)
            if k in d.typed:
                d.backed("drawCentredString", cx, cy - dy - fs * 0.95, cap, d.R, os_)
            else:
                d.approx_backed(cx, cy - dy - fs * 0.95, cap, d.R, os_)
            c.setFillGray(0.35)
            if meas and hpt > 3 * fs + os_:                     # the measured size, small, under the order size
                d.backed("drawCentredString", cx, cy - dy - fs * 0.95 - os_ * 1.1, meas, d.R, max(4.5, cs * 0.8))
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
    # ours (T-009d r3, owner's eye): the height chain stands left of the drawing, clear of the countertop / toe-kick
    # labels on the right (they ran through "Countertop" in English)
    xl = height_chain_x(w, X, S)
    c.line(xl, Y - ys[0] * S, xl, Y - ys[-1] * S)
    d.chains.append((xl, Y - ys[-1] * S, Y - ys[0] * S))
    for y in ys:
        c.line(xl - 3, Y - y * S, xl + 3, Y - y * S)
    c.setStrokeGray(0)
    if d.k:
        c.setFillGray(0.25)
        # r4 (CTO): the overall is the true length rounded once; the segments are rounded to the same step by largest
        # remainder, so the printed segments add up exactly to the printed overall (no drift either way); r6: a segment
        # on a front's label is exactly that label – only the unlabelled ones take the rounding (`width_marks`)
        segs, total, total_approx = width_marks(d, w, xs)
        # r5 (CTO): every segment's number is printed – one too narrow for its number (a filler) gets it outside the
        # chain, above it, with a short leader; staggered on free levels so outside numbers never overlap; small when
        # three levels are taken. Never merged into a neighbour (a merged number matches no single piece).
        taken: dict[int, list[tuple[float, float]]] = {0: []}
        narrow = []
        for a, b, txt, approx in segs:
            if txt is None:
                continue
            xm, wid = X + (a + b) / 2 * S, d.mark_width(txt, d.R, 5.5, approx)
            if (b - a) * S > max(16, wid + 2):
                d.mark("drawCentredString", xm, yy + 2, txt, d.R, 5.5, approx)
                taken[0].append((xm - wid / 2, xm + wid / 2))
            else:
                narrow.append((xm, txt, approx))
        # r6 (Vera 2/3): a level is free only clear of the outside numbers already there and of the drawing's own text
        # (caps, labels – small walls put levels 2–3 among them); 5.5 pt on levels 1–3, else 4.5 pt on levels 1–6, else
        # the first level above every outside number (never an overlap, however many fillers stand side by side)
        drawn = [r for _, r, _ in d.boxes]
        clear = lambda lv, x0, x1, fs: all(x1 + 1 < r[0] or x0 - 1 > r[2] or yy + 7.5 * lv + 0.5 > r[3]
                                           or yy + 2 + 7.5 * lv + fs < r[1] for r in drawn)
        free = lambda lv, x0, x1, fs: (all(x1 + 2 < u0 or x0 - 2 > u1 for u0, u1 in taken.setdefault(lv, []))
                                       and clear(lv, x0, x1, fs))
        for xm, txt, approx in narrow:
            for fs, lvs in ((5.5, (1, 2, 3)), (4.5, (1, 2, 3, 4, 5, 6))):
                wid = d.mark_width(txt, d.R, fs, approx)
                lv = next((v for v in lvs if free(v, xm - wid / 2, xm + wid / 2, fs)), None)
                if lv is not None:
                    break
            lv = lv or max(v for v in taken if taken[v] or v == 0) + 1
            ly = yy + 2 + 7.5 * lv
            taken.setdefault(lv, []).append((xm - wid / 2, xm + wid / 2))
            c.saveState(); c.setStrokeGray(0.45); c.setLineWidth(0.3)
            c.line(xm, yy + 0.8, xm, ly - 1)                    # the leader, from the segment up to its number
            c.restoreState()
            d.mark("drawCentredString", xm, ly, txt, d.R, fs, approx)
        d.mark("drawCentredString", X + (xs[0] + xs[-1]) / 2 * S, yy2 + 2, total, d.R, 6.5, total_approx)
        # heights: the height the fronts of that band show (their order size), else the band in whole mm – never
        # the 5 mm chain rounding beside a front labelled 633 (owner's eye r2 #7); r4: none for a row whose fronts
        # show different heights (each front's label carries its own)
        for a, b, txt, approx in height_marks(d, w):
            if (b - a) * S > 12 and txt is not None:
                d.mark_up(xl - 2.5, Y - (a + b) / 2 * S, txt, d.R, 5.5, approx)
        c.setFillGray(0)


CHAIN_PT = 8                 # the height chain: points left of the leftmost front
LEAD_PT = 18                 # points kept free left of each wall for the chain and its numbers (layout)


def height_chain_x(w, X: float, S: float) -> float:
    """x (points) of the height chain: left of the drawing (T-009d r3)."""
    return X + min(b[0] for b in w["boxes"].values()) * S - CHAIN_PT


def _on(w, lo: float, hi: float, axis: int, exact: bool) -> list[str]:
    """Fronts whose box spans exactly lo..hi (exact) or covers it (axis 0 = x, 1 = y)."""
    out = []
    for k, bb in w["boxes"].items():
        b0, b1 = round(bb[axis], 4), round(bb[axis + 2], 4)
        if (abs(b0 - lo) < 1e-6 and abs(b1 - hi) < 1e-6) if exact else (b0 <= lo + 1e-6 and b1 >= hi - 1e-6):
            out.append(k)
    return out


def largest_remainder(values: list[float], step: float, fixed: dict[int, int] | None = None) -> tuple[list[int], int]:
    """T-020 r4 (CTO): the overall = the true sum rounded once to `step`; each part rounded to the same step, then the
    difference given to the parts nearest their rounding boundary (largest remainder) – so the parts add up exactly to
    the overall and none is more than one step off its own rounding; r5 (Vera 2): a part never goes below 0.
    r6 (CTO, binding: chain = label): `fixed` – parts whose number is printed on a front's own label (index → steps)
    never change; the spare steps go only to the other parts (gaps, wall ends), widest remainder first. All parts fixed
    (or the free ones cannot take the steps without going below 0): the overall is the sum of the parts.
    → (parts in steps, overall in steps)."""
    near = lambda v: int(math.floor(SZ._exact(v / step) + 0.5))      # nearest step, halves up (as the size texts)
    fixed = fixed or {}
    parts = [fixed[i] if i in fixed else near(v) for i, v in enumerate(values)]
    free = [i for i in range(len(values)) if i not in fixed]
    if not free:
        return parts, sum(parts)
    total = near(sum(values))
    diff = total - sum(parts)
    if diff:
        sign = 1 if diff > 0 else -1
        order = sorted(free, key=lambda i: -sign * (values[i] / step - near(values[i])))
        left = abs(diff)
        while left:
            moved = False
            for i in order:
                if not left:
                    break
                if sign < 0 and parts[i] <= 0:
                    continue
                parts[i] += sign
                left -= 1
                moved = True
            if not moved:
                break
    return parts, sum(parts)


def width_marks(d, w, xs):
    """The width chain: ([(left, right, text, approx)], overall text, overall approx).
    T-020 r6 (CTO, binding: chain = label): a segment that one front's label prints – the fronts on it all span exactly
    that segment and their labels show one width (typed, or from the photo) – carries exactly that label's number; the
    other segments (gaps, wall ends, columns whose fronts show different widths) are the photo's and take the rounding
    (`largest_remainder`, 1/16" or 1 mm), so the chain adds up to the overall: the true sum rounded once, or – every
    segment labelled – the sum of the labels. r3/r4: on a wall with typed fronts, a size not typed is marked ≈, the
    overall too when any size comes from the photo."""
    wall_typed = any(k in d.typed for k in w["boxes"])
    steps = (lambda mm: SZ.inch_steps(mm)) if d.units == "in" else (lambda mm: int(math.floor(mm + 0.5)))
    vals, fixed, photo = [], {}, set()
    for i, (a, b) in enumerate(zip(xs, xs[1:])):
        cover = _on(w, a, b, 0, exact=False)
        on = cover if cover and _on(w, a, b, 0, exact=True) == cover and all(k in d.order for k in cover) else []
        shown = {steps(d.order[k][0]) for k in on}
        if len(shown) == 1:
            fixed[i] = shown.pop()
            typed = [k for k in on if k in d.typed]
            vals.append(d.order[typed[0]][0] if typed else (b - a) * d.k)
            if len(typed) < len(on):
                photo.add(i)
        else:
            vals.append((b - a) * d.k)
            photo.add(i)
    parts, total = largest_remainder(vals, d.step_mm, fixed)
    segs = [(a, b, d.steps_text(n), wall_typed and i in photo) for i, ((a, b), n) in enumerate(zip(zip(xs, xs[1:]), parts))]
    return segs, d.steps_text(total, total=True), wall_typed and bool(photo)


def height_marks(d, w) -> list[tuple[float, float, str | None, bool]]:
    """The height chain's numbers (mm version): (top, bottom, text, approx) per band between the chain's ticks. A band
    that is exactly fronts' height shows their order height (as written on them); any other band (a gap) its height in
    whole mm (`sizes.whole_mm`) or inches.
    T-020 r4 (owner-eye R3-4, CTO): a band whose fronts show different heights gets no number (None) – each front's
    label carries its own; a height from the photo on a wall with typed fronts is marked ≈."""
    ys = sorted(set(round(v, 4) for b in w["boxes"].values() for v in (b[1], b[3])))
    wall_typed = any(k in d.typed for k in w["boxes"])
    out = []
    for a, b in zip(ys, ys[1:]):
        span = [k for k in _on(w, a, b, 1, exact=True) if k in d.order]
        shown = {d.size(d.order[k][1]) for k in span}
        if len(shown) > 1:
            out.append((a, b, None, False))
        elif span:
            out.append((a, b, shown.pop(), wall_typed and not all(k in d.typed for k in span)))
        else:
            out.append((a, b, d.size((b - a) * d.k), wall_typed))
    return out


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
        whole = T["photo_row"].format(n=d.photo_no) if d.photo_no else T["kitchen"]   # FIX 4: one photo's counts
        nm = f"{T['wall']} {wall_name(T, i)}" if len(walls) > 1 else whole
        if not w["drawn"]:
            nm += " " + T["nd"]
        ct, (lo, hi) = w["counts"], w["units"]
        rows.append([nm, ct["door"], ct["drawer"], ct["panel"], ct["total"], f"{lo}" if lo == hi else f"{lo}–{hi}"])
    if len(walls) > 1:
        tot = [whole] + [sum(r[j] for r in rows) for j in range(1, 5)]
        lo = sum(w["units"][0] for w in walls); hi = sum(w["units"][1] for w in walls)
        tot.append(f"{lo}" if lo == hi else f"{lo}–{hi}"); rows.append(tot)
    hdr, cw = list(T["qty"]), [92, 40, 44, 40, 36, 48]
    if d.open:                                                   # elevation (b) §3.3: hinges ("–" on the customer copy)
        hdr += [T["qty_hinges"], T["qty_handles"]]; cw += [40, 40]
        hs, hl = [], []
        for i, w in enumerate(walls):
            k_mm = d.scales.get(i)
            hn = hd = 0
            for k, b in w["boxes"].items():
                f = d.fronts.get(k)
                if f is None or "opening" not in f:
                    continue
                hn += OP.hinge_count(f, *front_mm(d, b, k_mm))
                if f["opening"] != "fixed" and (OP.handle_of(f, front_kind(f), w["cat"][k], d.kitchen_handle) or {}).get("type") in HANDLE_COUNTED:
                    hd += 1
            hs.append(hn if d.scaled else "–"); hl.append(hd)
        if len(walls) > 1:
            hs.append(sum(hs) if d.scaled else "–"); hl.append(sum(hl))
        for r, a, b2 in zip(rows, hs, hl):
            r += [a, b2]
    return hdr, cw, rows


def qty_table(d: _Doc, A, pw, y0, warnings):
    """Zone "table": the counts table at the start side, warnings at the end side, bottom at y0. → the zone's top.
    T-045: when the room beside the table is narrower than WARN_MIN_W (a small page with the openings columns: on a
    420 pt wide page it was below zero and `wrap` failed), the warnings go under the table across the page instead."""
    c, lang = d.c, d.lang
    hdr, cw, rows = table_rows(d, A)
    rh, fs = 11, 7.5
    tw = sum(cw)
    wfs, wlh = 7.5, 9.5
    ww = pw - 2 * M - tw - 24                                   # warnings: what is left beside the table
    below = ww < WARN_MIN_W
    if below:
        ww = pw - 2 * M
    wlines = [ln for t in warnings for ln in d.wrap(t, d.R, wfs, ww)]
    th = rh * (len(rows) + 1) + 6                               # the table's own height
    h = th + wlh * len(wlines) if below else max(th, wlh * len(wlines) + 6)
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
            if below:                                           # under the last row, from the start side
                d.put("start", M, yh - rh * (len(rows) + 1) - i * wlh, ln, d.R, wfs)
            else:
                d.put("end", pw - M, yh - i * wlh, ln, d.R, wfs)
        c.setFillGray(0)
    return y0 + h


def header(d: _Doc, pw, ph, name, date_text, note, item=None):
    """Logo box at the start side, title / date / note at the end side. The note is wrapped to its room (any page size,
    L5); `item` (the measured front, e.g. "W1 = 600 mm") is its own short text call after the date, so a Latin id never
    reorders the Hebrew sentence (owner's eye F10, L6)."""
    c, T, lang = d.c, d.T, d.lang
    m = M
    lw = 120
    tw = pw - 2 * m - lw - 12                                   # the text column beside the logo
    lines = d.wrap(note, d.R, 8.5, tw)
    lh = max(40, 28 + 12 * len(lines))
    d.set_zone("header", m, ph - m - lh - 6, pw - m, ph - 8)
    c.setLineWidth(0.6); c.setDash(3, 2); c.setStrokeGray(0.5)
    lx = m if lang == "en" else pw - m - lw
    c.rect(lx, ph - m - 40, lw, 40); c.setDash(); c.setStrokeGray(0)
    c.setFillGray(0.5)
    d.text("drawCentredString", lx + lw / 2, ph - m - 20 - 4, d.s(T["logo"]), d.R, 10); c.setFillGray(0)
    title = T["title_mm"] if d.scaled else T["title"]
    line2 = f"{T['date']}: {date_text}   ·   {name}"
    xe = pw - m if lang == "en" else pw - m - lw - 12           # the reading start of the text column (right edge)
    d.text("drawRightString", xe, ph - m - 14, d.s(title), d.B, 15)
    if item:                                                    # en: "Date … · W1 = 600 mm"; he: item at the reading end
        # T-020: an inch size comes as (template, size): the size goes in after the bidi (never reordered, F3)
        item_v = d.with_size(*item) if isinstance(item, tuple) else d.s(item)
        item = item[0].format(size=item[1]) if isinstance(item, tuple) else item
        iw = pdfmetrics.stringWidth(item_v, d.R, 8.5)
        sep = pdfmetrics.stringWidth("   ·   ", d.R, 8.5)
        if lang == "en":
            d.text("drawRightString", xe - iw - sep, ph - m - 28, line2 + "   ·", d.R, 8.5)
            d.text("drawRightString", xe, ph - m - 28, item, d.R, 8.5)
        else:
            l2 = d.s(line2)
            d.text("drawRightString", xe, ph - m - 28, l2, d.R, 8.5)
            x2 = xe - pdfmetrics.stringWidth(l2, d.R, 8.5)
            d.text("drawCentredString", x2 - sep / 2, ph - m - 28, "·", d.R, 8.5)
            d.text("drawRightString", x2 - sep, ph - m - 28, item_v, d.R, 8.5)
    else:
        d.text("drawRightString", xe, ph - m - 28, d.s(line2), d.R, 8.5)
    for i, ln in enumerate(lines):
        d.text("drawRightString", xe, ph - m - 40 - 12 * i, d.s(ln), d.R, 8.5)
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
    marks = {m for w in walls for k in w["boxes"] for m in front_marks(d, d.fronts.get(k), w["cat"][k])}
    if d.open and any(w["base"] for w in walls):
        marks.add("fill_kick")
    order = ["fill_door", "fill_drawer", "fill_kick", "apex", "lift", "cup", "bar", "knob", "profile", "push", "guess"]
    leg = {**d.T["leg"], "cup": d.T["leg"]["cup_in"]} if d.units == "in" else d.T["leg"]      # T-020: "inches from the edge"
    rows = [("mark", m + ("_grip" if m == "fill_drawer" and "grip" in marks else ""), leg[m]) for m in order if m in marks]
    codes = [("code", c, names[c]) for c in CODES if c in used]
    note = [("note", "", d.T[CODE_NOTE])] if codes and d.T.get(CODE_NOTE) else []
    return rows + codes + note


def legend_size(d: _Doc, rows, avail_h):
    """→ (columns: list of [(row, lines, h)], width, height). Rows are measured in the real font; a second column
    is used when one column would be taller than the room."""
    tw = LEGEND_W - LEG_TEXT_U - 8
    items = []
    for r in rows:
        lines = d.wrap(r[2], d.R, LEG_FS, LEGEND_W - 16 if r[0] == "note" else tw)
        items.append((r, lines, max(12.0, LEG_LH * len(lines) + 2.5)))
    total = LEG_TITLE + sum(h for *_, h in items) + 6
    if total <= avail_h or len(items) < 2:
        return [items], LEGEND_W, total
    hs = [h for *_, h in items]                                  # the cut that makes the taller column lowest
    cut = min(range(1, len(items)), key=lambda i: max(sum(hs[:i]), sum(hs[i:])))
    cols = [items[:cut], items[cut:]]
    return cols, 2 * LEGEND_W, LEG_TITLE + max(sum(h for *_, h in col) for col in cols) + 6


def draw_symbol(d: _Doc, kind, payload, u, y):
    """The symbol of one legend row in a 16 × 10 box whose start-side bottom corner is (u, y)."""
    c = d.c
    if kind == "code":
        c.setFillGray(0.92); d.rect_u(u, y, 14, 10, stroke=0, fill=1); c.setFillGray(0)
        d.text("drawCentredString", d.X(u + 7), y + 2.5, payload, d.B, 7)
        return
    bx = min(d.X(u), d.X(u + 16))                                # page x of the box (16 x 10); the symbol never mirrors
    c.saveState(); c.setStrokeColorRGB(*INK); c.setFillColorRGB(*INK); c.setLineWidth(0.5)
    if payload.startswith("fill_"):
        c.setFillColorRGB(*FILL[payload[5:].replace("_grip", "")]); c.rect(bx, y, 16, 10, stroke=1, fill=1)
        if payload.endswith("_grip"):                              # the drawer's top line, as drawn on the fronts
            c.setLineWidth(0.8); c.line(bx + 2, y + 8, bx + 14, y + 8)
    elif payload in ("apex", "lift"):
        c.rect(bx, y, 16, 10, stroke=1, fill=0); c.setDash(2, 1.5)
        pts = [(bx + 16, y + 10), (bx, y + 5), (bx + 16, y)] if payload == "apex" else [(bx, y), (bx + 8, y + 10), (bx + 16, y)]
        pth = c.beginPath(); pth.moveTo(*pts[0])
        for pt in pts[1:]:
            pth.lineTo(*pt)
        c.drawPath(pth, stroke=1, fill=0)
    elif payload == "cup":
        c.setFillColorRGB(1, 1, 1); c.circle(bx + 8, y + 5, 2.6, stroke=1, fill=1)
        c.setFillColorRGB(*INK); c.circle(bx + 8, y + 5, 0.6, stroke=0, fill=1)
    elif payload == "bar":
        c.setLineWidth(2.2); c.setLineCap(1); c.line(bx + 3, y + 5, bx + 13, y + 5)
    elif payload == "knob":
        c.circle(bx + 8, y + 5, 2.2, stroke=0, fill=1)
    elif payload == "profile":
        c.setFillGray(0.62); c.rect(bx, y + 3.8, 16, 2.4, stroke=0, fill=1)
    elif payload == "push":
        d.text("drawCentredString", bx + 8, y + 2.5, d.s(d.T["push_mark"]), d.B, 7)
    elif payload == "guess":
        c.setFillColorRGB(*GUESS_INK); d.text("drawCentredString", bx + 8, y + 2, "?", d.B, 9)
    c.restoreState()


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
            if kind != "note":                                    # O3: the note line has no symbol, full width
                draw_symbol(d, kind, payload, cu + 8, y - 8)
            for i, ln in enumerate(lines):
                d.put("start", cu + (8 if kind == "note" else LEG_TEXT_U), y - 6 - i * LEG_LH, ln, d.R, LEG_FS)
            y -= h
    return lw


def page_drawing(d: _Doc, A, pw, ph, name, date_text, note, item=None):
    """L1 zones, top to bottom: header · drawing + legend column · table + warnings · note line · footer band. Each
    zone is measured first; the drawing's scale is chosen last, so the drawing shrinks instead of overlapping (L4)."""
    c, T = d.c, d.T
    walls = [w for w in A["walls"] if w["drawn"]]
    if not walls:
        raise ElevationError("NOTHING_DRAWN")
    head_bottom = header(d, pw, ph, name, date_text, note, item)
    footer(d, pw)
    note_top = notes(d, pw, [T["qnote"], T["unote"]], FOOT_Y + 14)
    warn = [T["skipped"]] if any(not w["drawn"] for w in A["walls"]) else []
    todo = unconfirmed(d, walls) if d.open and d.scaled else []
    if todo:                                                    # Q13: a warning, never a refusal
        key = "unconfirmed_one" if len(todo) == 1 else "unconfirmed_other"    # F9: real plurals
        warn.append(T[key].format(n=len(todo), list=", ".join(todo)))
    no_handle = handle_not_set(d, walls) if d.open and d.scaled else []
    if no_handle:                                               # D-159: listed under the table, never a refusal
        warn.append(T["handle_not_set"].format(list=", ".join(no_handle)))
    table_top = qty_table(d, A, pw, note_top + GAP, warn)
    y_lo, y_hi = table_top + GAP, head_bottom - 4
    lw = legend(d, pw, legend_rows(d, walls), y_hi, y_hi - y_lo)
    u_lo, u_hi = M, pw - M - (lw + 12 if lw else 0)             # the drawing's room, from the start side
    if lw:
        # owner's eye S1 (with and without openings): the drawing is centred on the page, if that keeps ≥ 90 % of its size:
        # either under the short legend across the page width (the drawing's top is the legend's bottom), or in a room
        # with the legend column's width kept free on both sides – whichever draws it larger. Zones never overlap.
        ext0 = [wall_extent(w) for w in walls]
        tw0 = sum(e[2] - e[0] for e in ext0) + 0.18 * (len(walls) - 1)
        th0 = max(e[3] - e[1] for e in ext0)
        leg_bottom = d.zones["legend"][1] - GAP
        lead0 = LEAD_PT * len(walls)                             # T-009d r3: the height chains left of the walls
        side_s = min((u_hi - u_lo - lead0) / tw0, (y_hi - y_lo - 30) / th0)
        wide_s = min((pw - 2 * M - lead0) / tw0, (leg_bottom - y_lo - 30) / th0)
        side0 = max(pdfmetrics.stringWidth(d.s(T[k]), d.R, 6.5) for k in ("ct", "pl")) + 4
        sym_s = min((pw - 2 * (M + lw + 12) - side0 - lead0) / tw0, side_s)
        if max(wide_s, sym_s) >= 0.9 * side_s:
            if wide_s >= sym_s:
                u_hi, y_hi = pw - M, leg_bottom
            else:
                u_lo = M + lw + 12
    d.set_zone("drawing", u_lo, y_lo, u_hi, y_hi)
    x_lo, x_hi = d.zones["drawing"][0], d.zones["drawing"][2]   # the drawing itself is never mirrored
    # wall heads: name, and the D-111 "no sizes" note, wrapped to the wall's room
    ext = [wall_extent(w) for w in walls]
    gap = 0.18
    totw = sum(e[2] - e[0] for e in ext) + gap * (len(walls) - 1)
    toth = max(e[3] - e[1] for e in ext)
    side = max(pdfmetrics.stringWidth(d.s(T[k]), d.R, 6.5) for k in ("ct", "pl")) + 4   # labels right of the counter
    lead = LEAD_PT * len(walls)                                 # T-009d r3: room for each wall's height chain
    S = min((x_hi - x_lo - side - lead) / totw, (y_hi - y_lo - 30) / toth)
    no_sc = {}
    for w, e in zip(walls, ext):
        wi = A["walls"].index(w)
        if d.scaled and d.scales.get(wi) is None:
            no_sc[wi] = d.wrap(T["no_scale"], d.R, 6.5, max((e[2] - e[0]) * S, 150))
    extra = max((len(v) for v in no_sc.values()), default=0)
    yl = y_hi - 11                                              # wall-name baseline
    top = yl - 9 - max(0, extra - 1) * 8
    S = min(S, (top - 18 - y_lo - 2) / toth)
    # the drawing itself centred in its room, the countertop / toe-kick labels at its end in the room left (S1)
    x = x_lo + min((x_hi - x_lo - totw * S - lead) / 2, x_hi - x_lo - side - totw * S - lead)
    for w, e in zip(walls, ext):                # walls stay in photo order (left → right) in both languages
        wi = A["walls"].index(w)
        d.k = d.scales.get(wi)
        x += LEAD_PT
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


def order_sizes(A, fronts: dict[str, dict], scales: dict[int, float], typed_id: str, units: str = "mm",
                measures: dict[str, tuple[float, float]] | None = None) -> dict[str, tuple[float, float, float, float]]:
    """Order size of every front on a scaled wall (CTO 2026-12-18, fixes owner's eye F5): the estimate snapped to the
    standard sizes by the same rule and data as the app's measure sheet (cloud/sizes.py = web/src/core/sizes.ts), and the
    size measured from the photo, both whole mm. → front id: (order w, order h, measured w, measured h).
    T-020 (CTO 12-18): `units` "in" (US) – no snapping (no US standard list yet): the order size is the measured estimate,
    kept unrounded (the sheet writes it to 1/16").
    T-020 r2 (owner-eye 6): `measures` – the quote's typed / measured sizes (front id → w, h mm): such a front orders
    exactly that size (never snapped; mm sheets write it whole), the photo's size stays as the small second size."""
    items = []
    for i, w in enumerate(A["walls"]):
        k = scales.get(i)
        if not w["drawn"] or not k:
            continue
        for fid, b in w["boxes"].items():
            f = fronts.get(fid, {})
            items.append({"key": fid, "id": fid, "photo": "p", "kind": front_kind(f) if f else w["cat"][fid],
                          "widthMm": (b[2] - b[0]) * k, "heightMm": (b[3] - b[1]) * k, "sizeLike": f.get("size_like"),
                          "typedW": fid == typed_id})
    if units == "in":
        out = {it["key"]: (it["widthMm"], it["heightMm"], it["widthMm"], it["heightMm"]) for it in items}
    else:
        snap = SZ.snap_sizes(items)
        out = {it["key"]: (round(snap[it["key"]]["w"]), round(snap[it["key"]]["h"]), round(it["widthMm"]), round(it["heightMm"]))
               for it in items}
    for fid, (mw, mh) in (measures or {}).items():
        if fid in out:
            ow, oh = (mw, mh) if units == "in" else (round(mw), round(mh))
            out[fid] = (ow, oh, out[fid][2], out[fid][3])
    return out


def render_pdf(A, fronts: list[dict], lang: str, *, title: str, date_text: str, font_path=None, bold_path=None,
               scale: dict | None = None, deadline: float | None = None, layout: dict | None = None,
               handle_default: dict | None = None, customer_openings: bool = False, pagesize=None, units: str = "mm",
               measures: dict[str, tuple[float, float]] | None = None, numbers: dict[str, int] | None = None,
               photo_no: int | None = None):
    """Draw an analysed elevation. → (pdf bytes, strings drawn in display order). `layout` (tests): filled with the
    page's zones and every text box (rule L5). `customer_openings` (one switch, ELEVATION_CUSTOMER_OPENINGS; D-160 tentative: on by default): the
    customer copy draws openings and handles only when on; the ordering sheet always does. `pagesize` (tests, L5):
    any page size, default A4 landscape. `units` (T-020): "mm" (as before) or "in" (US: inches, no snapping).
    `numbers` (T-042 P1b): the job's kitchen-wide numbers of this photo's fronts (front id → number); None = no kitchen."""
    if lang not in LANGS:
        raise ValueError(lang)
    if units not in ("mm", "in"):
        raise ValueError(units)
    reg, bold = fonts(lang, font_path, bold_path)
    T = TXT[lang]
    title = safe_title(title, lang, builtin_font=not font_path)
    scales, note, item = None, T["note"], None
    if scale is not None:
        width_mm = float(scale["width_mm"])
        scales, label = wall_scales(A, fronts, scale["front_id"], width_mm)
        if numbers and scale["front_id"] in numbers:          # T-042 P1b: the measured front by its kitchen number
            label = f"{LRM if lang == 'he' else ''}{numbers[scale['front_id']]} · {label}"
        if units == "in":                        # T-020: the typed width in inches, put in after the bidi
            note = T["note_in"]
            item = (T["measured_front_in"].replace("{front}", label), SZ.inches_text(width_mm))
        else:
            note = T["note_mm"].format(step=1, unit=T["unit"])      # r4: chains to 1 mm, adding up to the overall
            item = T["measured_front"].format(front=label, width=f"{width_mm:g}", unit=T["unit"])
    buf = io.BytesIO()
    pw, ph = pagesize or landscape(A4)
    c = canvas.Canvas(buf, pagesize=(pw, ph), invariant=1)
    c.setTitle(title); c.setAuthor(""); c.setCreator("Ruler")
    d = _Doc(c, lang, reg, bold, scales, deadline, pw, ph, units)
    d.fronts = {f["id"]: f for f in fronts if isinstance(f, dict) and "id" in f}
    d.open = OP.has_openings(fronts) and (d.scaled or customer_openings)
    d.kitchen_handle = handle_default
    d.numbers = dict(numbers or {})
    d.photo_no = photo_no
    if scales is not None:
        d.order = order_sizes(A, d.fronts, scales, scale["front_id"], units, measures)
        d.typed = {k for k in (measures or {}) if k in d.order}
        if d.typed and units == "mm":            # r2: the mm note says typed sizes win (no typed size: as before)
            note = T["note_mm_typed"].format(step=1, unit=T["unit"])
    page_drawing(d, A, pw, ph, title, date_text, note, item)
    d.check_time()
    if layout is not None:
        layout.update(zones=dict(d.zones), boxes=list(d.boxes), page=(pw, ph), chains=list(d.chains))
    c.showPage(); c.save()
    return buf.getvalue(), d.texts


def build_pdf(map_doc: dict, width: int, height: int, lang: str, *, title: str, date_text: str,
              font_path: str | None = None, bold_path: str | None = None, scale: dict | None = None,
              max_fronts: int | None = None, timeout_s: float | None = None, customer_openings: bool = False,
              pagesize=None, units: str = "mm", measures: dict[str, tuple[float, float]] | None = None,
              numbers: dict[str, int] | None = None, photo_no: int | None = None):
    """→ (pdf bytes, strings drawn in display order). No scale = customer copy, no mm (D-91). `pagesize`: the account
    country's paper (T-018, cloud/locale.py pdf_pagesize: Letter or A4, landscape); default A4 landscape. `units`: the
    quote's stamp (T-020 r2: "in" – inches, no snapping; default mm). `measures`: the quote's typed sizes per front id.
    `numbers` (T-042 P1b, D-211): the job's kitchen-wide front numbers for this photo (front id → number), or None.
    `photo_no` (P1b owner's eye FIX 4): the photo's number in a job of 2+ photos; the counts row is then "Photo N".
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
                      scale=scale, deadline=deadline, handle_default=map_doc.get("handle_default"),
                      customer_openings=customer_openings, pagesize=pagesize, units=units, measures=measures,
                      numbers=numbers, photo_no=photo_no)
