"""Elevation PDF (T-012): customer copy without mm (D-91), mm version only with the signed flag (D-113) and a scale
(D-111), and that version switched off unless ELEVATION_MM_ENABLED (tests switch it on). Synthetic kitchen only, $0.

Hebrew tests use the bundled Noto Sans Hebrew (D-121, server/fonts/NotoSansHebrew, docs/licences.md), or the font in
ELEVATION_FONT_PATH when set. Without any font the API refuses Hebrew with ELEVATION_FONT_MISSING (tested too).
"""
import os
import re
import sys
import unittest
import copy
import zlib
from base64 import a85decode

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.config import DEFAULT_FONT_BOLD_PATH, DEFAULT_FONT_PATH, ConfigError, Settings  # noqa: E402
from cloud.elevation import analyse_map  # noqa: E402
from cloud.elevation_pdf import (TXT, ElevationTimeout, FontMissing, ScaleInvalid, TooManyFronts,  # noqa: E402
                                 build_pdf, render_pdf, safe_title, visual)
from cloud.providers import FakeMapProvider  # noqa: E402
from reportlab.pdfbase.ttfonts import TTFontFile  # noqa: E402
from tests.test_cloud_api import ApiCase, synthetic_kitchen  # noqa: E402

FONT = os.environ.get("ELEVATION_FONT_PATH") or DEFAULT_FONT_PATH
MM = re.compile(r"\bmm\b|מ״מ|מ\"מ")


def kitchen_map():
    """The fake provider's map of the synthetic kitchen, with the four top fronts marked as wall cabinets."""
    img = synthetic_kitchen()
    m = FakeMapProvider().auto_map(img).map
    for f in m["fronts"]:
        top = m["lines"][f["sides"][0]][0][1]
        f["group"] = "U" if top < 600 else "B"
    for fid in ("F6", "F7"):                    # the two stacked fronts in the middle of the base row
        next(f for f in m["fronts"] if f["id"] == fid)["kind"] = "drawer"
    return m, img.shape[1], img.shape[0]


def pdf_strings(pdf: bytes) -> list[str]:
    """Text shown by the PDF's page streams (literal strings; enough for the built-in Helvetica).
    reportlab writes streams as ASCII85 + Flate."""
    out = []
    for raw in re.findall(rb"stream\r?\n(.*?)\s*endstream", pdf, re.S):
        raw = decode_stream(raw)
        for s in re.findall(rb"\(((?:\\.|[^\\)])*)\)\s*Tj", raw):
            s = re.sub(rb"\\([0-7]{1,3}|.)", lambda m: bytes([int(m[1], 8)]) if m[1][:1].isdigit() else m[1], s)
            out.append(s.decode("cp1252"))                  # Helvetica = WinAnsiEncoding
    return out


def decode_stream(raw: bytes) -> bytes:
    """One stream's content: reportlab writes ASCII85 + Flate; a stream that does not decode is returned as is."""
    try:
        return zlib.decompress(a85decode(re.sub(rb"\s", b"", raw).removesuffix(b"~>"), adobe=False))
    except (ValueError, zlib.error):
        return raw


def pdf_plain(pdf: bytes) -> str:
    """The whole PDF with each stream replaced by its decoded content, so a search sees metadata, objects and page
    operators, never chance letters inside the compressed bytes."""
    return re.sub(rb"(stream\r?\n)(.*?)(\s*endstream)", lambda m: m[1] + decode_stream(m[2]) + m[3], pdf,
                  flags=re.S).decode("latin-1")


EXPECTED_LABELS = ["W1", "W2", "W3", "W4", "B1", "B2", "B3", "B4"]


class TestBuildPdf(unittest.TestCase):
    def setUp(self):
        self.m, self.w, self.h = kitchen_map()

    def build(self, lang="en", title="Synthetic", **kw):
        return build_pdf(self.m, self.w, self.h, lang, title=title, date_text="14.12.2026", **kw)

    def test_customer_copy_has_no_mm(self):
        pdf, texts = self.build()
        self.assertTrue(pdf.startswith(b"%PDF"))
        shown = pdf_strings(pdf)
        self.assertIn("Kitchen elevation", shown)
        self.assertEqual(sorted(shown), sorted(texts))             # the log is what the page shows
        self.assertFalse([t for t in shown if MM.search(t)], shown)
        self.assertFalse([t for t in shown if "×" in t])            # no W×H size captions
        for raw in re.findall(rb"stream\r?\n(.*?)\s*endstream", pdf, re.S):   # every stream decodes, so the
            self.assertNotEqual(decode_stream(raw), raw)                      # search below reads plain text only
        self.assertNotRegex(pdf_plain(pdf), r"\bmm\b")            # not in metadata or page operators either

    def test_numbering(self):
        _, texts = self.build()
        labels = [t for t in texts if re.fullmatch(r"[BWTPG]\d+", t)]
        self.assertEqual(sorted(labels), sorted(EXPECTED_LABELS))
        from cloud.elevation import elevation_json
        e = elevation_json(self.m, self.w, self.h)
        boxes = {f["label"]: f["box"] for wall in e["walls"] for f in wall["fronts"]}
        for cat, n in (("W", 4), ("B", 4)):                         # each kind numbered 1..n left to right
            xs = [(boxes[f"{cat}{i}"][0], boxes[f"{cat}{i}"][1]) for i in range(1, n + 1)]
            self.assertEqual(xs, sorted(xs), cat)
        self.assertLess(boxes["B2"][1], boxes["B3"][1])             # stacked drawers: top one first

    def test_mm_version_sizes_follow_the_scale(self):
        pdf, texts = self.build(scale={"front_id": "F1", "width_mm": 600})
        shown = pdf_strings(pdf)
        self.assertIn("Kitchen elevation – with sizes", shown)
        self.assertTrue(any(MM.search(t) for t in shown))
        caps = [t for t in texts if re.fullmatch(r"\d+×\d+", t)]
        self.assertEqual(len(caps), 8)
        # SPEC CHANGE (CTO 2026-12-18, owner's eye F5): was "every size rounded to 5 mm". Now each front shows its order
        # size – the estimate snapped to the standard sizes by the measure sheet's rule (cloud/sizes.py) – and the
        # size measured from the photo beside it when it differs; the dimension chains keep the 5 mm rounding.
        from cloud.elevation_pdf import order_sizes, wall_scales
        A = analyse_map(self.m, self.w, self.h)
        scales, _ = wall_scales(A, self.m["fronts"], "F1", 600)
        order = order_sizes(A, {f["id"]: f for f in self.m["fronts"]}, scales, "F1")
        self.assertEqual(sorted(caps), sorted(f"{o[0]}×{o[1]}" for o in order.values()))
        self.assertEqual(texts[texts.index("W1") + 1].split("×")[0], "600")     # F1 = W1, the measured front: exact
        measured = [t for t in texts if t.startswith("from photo ")]   # T-020 r5: one label for photo sizes (was "measured")
        self.assertTrue(measured)                                    # the photo size beside a snapped one
        for o in order.values():
            if o[:2] != o[2:]:
                self.assertIn(f"from photo {o[2]}×{o[3]}", texts)
        self.assertFalse([t for t in texts if "rounded to 5 mm –" in t])

    def test_bad_scale(self):
        with self.assertRaises(ScaleInvalid):
            self.build(scale={"front_id": "nope", "width_mm": 600})
        for bad in (0, 1e-9, 99, 3001):                              # 100–3000 mm only
            with self.assertRaises(ScaleInvalid):
                self.build(scale={"front_id": "F1", "width_mm": bad})
        self.build(scale={"front_id": "F1", "width_mm": 100})
        self.build(scale={"front_id": "F1", "width_mm": 3000})

    def test_sizes_in_the_title_are_dropped(self):
        pdf, texts = self.build(title="Kitchen 3200 mm Cohen 2.4m 60 cm 1,5 meters")
        self.assertIn("Date: 14.12.2026   ·   Kitchen Cohen", texts)
        raw = pdf.decode("latin-1")
        self.assertIn("/Title (Kitchen Cohen)", raw)                # PDF metadata too
        meta = re.search(r"/Title \((.*?)\)", raw)[1]
        self.assertFalse(re.search(r"\d\s*(mm|cm|m)\b", meta + " " + " ".join(pdf_strings(pdf))))
        self.assertEqual(safe_title("מטבח 320 ס״מ 2 מטר", "he", False), "מטבח")

    def test_imperial_and_dimension_patterns_in_the_title_are_dropped(self):
        for raw in ("Cohen 10 ft", "Cohen 10ft 6 in", "Cohen 12 feet", "Cohen 1 foot", "Cohen 24 inches",
                    "Cohen 24 inch", "Cohen 5'6\"", "Cohen 5′ 6″", "Cohen 3200x600", "Cohen 3200 × 600 mm",
                    "Cohen 320X60X58", "Cohen 2.4*0.6", "Cohen 3200×600×580", "Cohen 24\"", "Cohen 3,5 m"):
            self.assertEqual(safe_title(raw, "en", True), "Cohen", raw)
        self.assertEqual(safe_title("כהן 320 ס״מ 3200×600 10 אינץ׳", "he", False), "כהן")
        self.assertEqual(safe_title("Kitchen 2", "en", True), "Kitchen 2")          # a bare number stays
        self.assertEqual(safe_title("Cohen 4 Main St", "en", True), "Cohen 4 Main St")
        pdf, texts = self.build(title="Cohen 3200x600 10 ft 5'6\"")
        self.assertIn("Date: 14.12.2026   ·   Cohen", texts)
        meta = re.search(r"/Title \((.*?)\)", pdf.decode("latin-1"))[1]
        self.assertEqual(meta, "Cohen")

    def test_hebrew_title_in_english_pdf_is_neutral(self):
        _, texts = self.build(title="מטבח כהן")
        self.assertIn("Date: 14.12.2026   ·   Kitchen", texts)
        self.assertEqual(safe_title("Küche Ø", "en", True), "Küche Ø")       # cp1252 shows fine in Helvetica
        self.assertEqual(safe_title("Kitchen ★", "en", True), "Kitchen")     # Helvetica can't show it
        self.assertEqual(safe_title("", "en", True), "Kitchen")

    def test_front_cap_and_time_cap(self):
        with self.assertRaises(TooManyFronts):
            self.build(max_fronts=7)
        self.build(max_fronts=8)
        with self.assertRaises(ElevationTimeout):
            self.build(timeout_s=0.0)


    def test_hebrew_needs_a_font(self):
        with self.assertRaises(FontMissing):
            self.build("he")

    def test_hebrew_right_to_left(self):
        pdf, texts = self.build("he", font_path=FONT)
        self.assertIn(b"/FontFile2", pdf)                          # the font is embedded
        self.assertIn("שרטוט חזיתות"[::-1], texts)                 # drawn in display order (right to left)
        self.assertIn(visual("תאריך: 14.12.2026   ·   Synthetic"), texts)
        self.assertEqual(visual("תאריך: 14.12.2026"), "14.12.2026 :ךיראת")
        self.assertFalse([t for t in texts if MM.search(t)], texts)
        self.assertEqual(sorted(t for t in texts if re.fullmatch(r"[BWTPG]\d+", t)), sorted(EXPECTED_LABELS))

    def test_hebrew_mm_version(self):
        _, texts = self.build("he", font_path=FONT, scale={"front_id": "F1", "width_mm": 600})
        self.assertTrue(any("מ״מ" in t for t in texts))


def two_walls(m, w, h, link=None):
    """The synthetic kitchen's analysis with its wall copied as a second wall (fronts G1…); `link` = (front on the
    second wall, front it is the "same size as") – the D-111 case of a wall without its own measured front."""
    A = analyse_map(m, w, h)
    w0 = A["walls"][0]
    w1 = copy.deepcopy(w0)
    ren = {k: "G" + k[1:] for k in w0["boxes"]}
    for key in ("boxes", "cat", "label"):
        w1[key] = {ren[k]: v for k, v in w0[key].items()}
    for k in w1["boxes"]:                                    # the copy is drawn at 1.5× (a different scale)
        w1["boxes"][k] = [v * 1.5 for v in w1["boxes"][k]]
    w1["holes"] = []
    w1["base"] = None
    A["walls"].append(w1)
    fronts = copy.deepcopy(m["fronts"]) + [{"id": ren[f["id"]], "sides": f["sides"]} for f in m["fronts"]]
    if link:
        next(f for f in fronts if f["id"] == link[0])["size_like"] = link[1]
    return A, fronts


class TestScalePerWall(unittest.TestCase):
    """D-111: mm only on walls whose scale comes from the typed width (that wall, or a front linked by "same size as")."""

    def setUp(self):
        self.m, self.w, self.h = kitchen_map()

    def caps(self, texts):
        return [t for t in texts if re.fullmatch(r"\d+×\d+", t)]

    def render(self, A, fronts, scale):
        return render_pdf(A, fronts, "en", title="t", date_text="1", scale=scale)

    def test_other_wall_without_link_gets_no_mm(self):
        A, fronts = two_walls(self.m, self.w, self.h)
        pdf, texts = self.render(A, fronts, {"front_id": "F1", "width_mm": 600})
        self.assertEqual(len(self.caps(texts)), 8)                  # wall A only
        i_b = len(texts) - 1 - texts[::-1].index("Wall B")       # the wall's label (the first is a table row)
        self.assertTrue(texts[i_b + 1].startswith("No sizes on this wall"))
        self.assertFalse(self.caps(texts[i_b:]))                    # nothing in mm after wall B's label …
        self.assertFalse([t for t in texts[i_b:] if MM.search(t)])  # … not even the total width
        self.assertIn(texts[i_b + 1], pdf_strings(pdf))

    def test_linked_wall_gets_its_own_scale(self):
        A, fronts = two_walls(self.m, self.w, self.h, link=("G1", "F1"))
        _, texts = self.render(A, fronts, {"front_id": "F1", "width_mm": 600})
        caps = self.caps(texts)
        self.assertEqual(len(caps), 16)
        self.assertFalse([t for t in texts if t.startswith("No sizes on this wall")])
        g1 = texts[texts.index("W1", len(texts) - 1 - texts[::-1].index("Wall B")) + 1]
        self.assertEqual(g1.split("×")[0], "600")                  # scaled from G1 itself, not by wall A's 1.5× off scale
        self.assertEqual(caps[:8], caps[8:])

    def test_link_the_other_way_and_in_a_chain(self):
        A, fronts = two_walls(self.m, self.w, self.h)
        next(f for f in fronts if f["id"] == "F1")["size_like"] = "F2"
        next(f for f in fronts if f["id"] == "G2")["size_like"] = "F2"
        _, texts = self.render(A, fronts, {"front_id": "F1", "width_mm": 600})
        self.assertEqual(len(self.caps(texts)), 16)

    def test_measured_front_must_be_on_a_drawn_wall(self):
        A, fronts = two_walls(self.m, self.w, self.h, link=("G1", "F1"))
        A["walls"][0]["drawn"] = False
        with self.assertRaises(ScaleInvalid):
            self.render(A, fronts, {"front_id": "F1", "width_mm": 600})


LONG_CODES = {
    "en": [["B", "Base cabinets standing on the floor under the countertop, with doors and drawers"],
           ["W", "Wall cabinets hung above the countertop"],
           ["T", "Tall cabinets from the floor to the ceiling (pantry, oven tower, fridge housing)"],
           ["P", "Panels and integrated appliance fronts"],
           ["G", "Glass doors kept as they are – Supercalifragilisticexpialidociousglassdoorframeword"]],
    "he": [["B", "ארונות תחתונים שעומדים על הרצפה מתחת לשיש, עם דלתות ומגירות"],
           ["W", "ארונות עליונים שתלויים מעל השיש"],
           ["T", "ארונות גבוהים מהרצפה עד התקרה (מזווה, עמוד תנור, בית למקרר)"],
           ["P", "פנלים וחזיתות אינטגרליות של מכשירים"],
           ["G", "דלתות זכוכית שנשארות כמו שהן – מילהארוכהמאודשלאנכנסתבשורהאחתבכללבמקרא"]],
}


class TestLayout(unittest.TestCase):
    """Elevation (c) and layout rules L1–L7: zones that never meet, every text inside its zone, the footer band holds
    the page number only, the legend is a measured box of its own – also with a long legend, in he and en."""

    def setUp(self):
        self.m, self.w, self.h = kitchen_map()
        self.A = analyse_map(self.m, self.w, self.h)

    def render(self, lang, A=None, fronts=None, scale=None, customer_openings=False, pagesize=None):
        lay = {}
        _, texts = render_pdf(A or self.A, fronts or self.m["fronts"], lang, title="Synthetic", date_text="18.12.2026",
                              font_path=FONT if lang == "he" else None, scale=scale, layout=lay,
                              customer_openings=customer_openings, pagesize=pagesize)
        return texts, lay

    def check(self, lay, what):
        zones, boxes = lay["zones"], lay["boxes"]
        pw, ph = lay["page"]
        self.assertEqual(set(zones) - {"legend"}, {"header", "drawing", "table", "note", "footer"}, what)
        names = sorted(zones)
        for i, a in enumerate(names):                                 # L1: zones never meet
            za = zones[a]
            self.assertTrue(0 <= za[0] < za[2] <= pw and 0 <= za[1] < za[3] <= ph, (what, a, za))
            for b in names[i + 1:]:
                zb = zones[b]
                meet = min(za[2], zb[2]) > max(za[0], zb[0]) and min(za[3], zb[3]) > max(za[1], zb[1])
                self.assertFalse(meet, (what, a, za, b, zb))
        for zone, (x0, y0, x1, y1), s in boxes:                      # L5: every text box stays in its zone
            zx0, zy0, zx1, zy1 = zones[zone]
            self.assertTrue(x0 >= zx0 - 0.5 and x1 <= zx1 + 0.5 and y0 >= zy0 - 0.5 and y1 <= zy1 + 0.5,
                            (what, zone, s, (x0, y0, x1, y1), zones[zone]))
        foot = [b for b in boxes if b[0] == "footer"]                # L2: the page number, alone
        self.assertEqual(len(foot), 1, foot)
        self.assertGreaterEqual(foot[0][1][1], 18 - 2.1, what)       # L3: baseline ≥ 18 pt from the paper edge
        return foot[0]

    def test_height_chain_numbers_clear_of_countertop(self):
        """T-009d r3 (owner's eye r2 #7, #8): the mm version writes the height on the height chain – the height the
        fronts show (633, never the 5 mm 635) – and the chain stands left of the drawing, clear of the "Countertop" /
        toe-kick labels on the right; the customer copy keeps it empty. Every text stays in its zone (L5)."""
        Hl = lambda y: [[0, y], [1800, y]]                                # noqa: E731
        Vl = lambda x: [[x, 0], [x, 1200]]                                # noqa: E731
        m = {"lines": {"T": Hl(520), "B": Hl(900), "X0": Vl(360), "X1": Vl(720), "X2": Vl(1080), "X3": Vl(1440)},
             "fronts": [{"id": f"F{i}", "type": "front", "kind": "door", "sides": ["T", f"X{i + 1}", "B", f"X{i}"]}
                        for i in range(3)], "row_override": "B"}
        A = analyse_map(m, 1800, 1200)
        for lang in ("en", "he"):
            for scale in ({"front_id": "F1", "width_mm": 600}, None):
                texts, lay = self.render(lang, A=A, fronts=m["fronts"], scale=scale)
                what = (lang, bool(scale))
                self.check(lay, what)
                self.assertEqual(len(lay["chains"]), 1, what)
                x, y0, y1 = lay["chains"][0]
                fronts = [b for b in lay["boxes"] if b[2] in ("B1", "B2", "B3")]
                self.assertLess(x, min(b[1][0] for b in fronts), what)           # left of every front
                ct = [b for b in lay["boxes"] if b[2] == visual(TXT[lang]["ct"]) or b[2] == TXT[lang]["ct"]]
                self.assertEqual(len(ct), 1, what)
                self.assertGreater(ct[0][1][0], x, what)                        # the label never meets the chain
                up = [b for b in lay["boxes"] if b[1][2] <= x + 0.01 and y0 - 1 <= b[1][1] and b[1][3] <= y1 + 1]
                if scale:
                    self.assertEqual([b[2] for b in up], ["633"], what)          # the fronts' height, not 635
                    self.assertNotIn("635", texts, what)
                    for o in lay["boxes"]:                                      # the number meets no other text
                        if o is up[0]:
                            continue
                        a, b = up[0][1], o[1]
                        self.assertFalse(min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1]), (what, o))
                else:
                    self.assertEqual(up, [], what)                              # customer copy: empty chain (D-91)

    def test_zones_and_footer_en_he(self):
        for lang in ("en", "he"):
            for scale in (None, {"front_id": "F1", "width_mm": 600}):
                texts, lay = self.render(lang, scale=scale)
                _, box, s = self.check(lay, (lang, bool(scale)))
                if lang == "en":
                    self.assertEqual(s, "Page 1 of 1")
                    self.assertAlmostEqual(box[2], lay["page"][0] - 28, 3)     # end side = right
                else:
                    self.assertEqual(s, visual("עמוד 1 מתוך 1"))
                    self.assertAlmostEqual(box[0], 28, 3)                       # end side = left in Hebrew
                legend = [b[2] for b in lay["boxes"] if b[0] == "legend"]
                self.assertTrue(legend, lang)
                self.assertNotIn(s, legend)

    def test_legend_column_at_the_end_side(self):
        for lang, end_right in (("en", True), ("he", False)):
            _, lay = self.render(lang)
            lg, dr = lay["zones"]["legend"], lay["zones"]["drawing"]
            self.assertEqual(lg[0] > dr[2], end_right, lang)
            texts = [b[2] for b in lay["boxes"] if b[0] == "legend"]
            word = {"en": "Wall", "he": visual("עליון")}[lang]
            self.assertIn(word, texts)                              # row codes: boxed letter + one word (B2)
            self.assertIn("W", texts)
            self.assertNotIn("T", texts)                            # only the codes used on the page

    def test_long_legend_wraps_and_never_meets_the_footer(self):
        for lang in ("en", "he"):
            old = TXT[lang]["codes"]
            TXT[lang]["codes"] = LONG_CODES[lang]
            try:
                for scale in (None, {"front_id": "F1", "width_mm": 600}):
                    texts, lay = self.render(lang, scale=scale)
                    self.check(lay, ("long", lang, bool(scale)))
                    leg = [b for b in lay["boxes"] if b[0] == "legend"]
                    self.assertGreater(len(leg), 2 * 3, lang)       # wrapped into several lines
                    foot = next(b for b in lay["boxes"] if b[0] == "footer")
                    self.assertGreater(min(b[1][1] for b in leg), foot[1][3])
            finally:
                TXT[lang]["codes"] = old

    def test_very_long_legend_takes_a_second_column(self):
        lang = "en"
        old = TXT[lang]["codes"]
        TXT[lang]["codes"] = [[c, (w + " ") * 12] for c, w in LONG_CODES[lang]]
        try:
            _, lay = self.render(lang)
            self.check(lay, "two columns")
            lg = lay["zones"]["legend"]
            self.assertAlmostEqual(lg[2] - lg[0], 300, 3)
        finally:
            TXT[lang]["codes"] = old

    def test_two_walls_with_the_no_sizes_note(self):
        A, fronts = two_walls(self.m, self.w, self.h)
        for lang in ("en", "he"):
            _, lay = self.render(lang, A=A, fronts=fronts, scale={"front_id": "F1", "width_mm": 600})
            self.check(lay, ("two walls", lang))

    def test_text_layer_keeps_the_page_number_apart(self):
        """L7: the page number is its own text call, never on one string with the legend."""
        for lang in ("en", "he"):
            texts, _ = self.render(lang)
            page = [t for t in texts if ("Page" in t) or (visual("עמוד") in t)]
            self.assertEqual(len(page), 1, lang)
            self.assertFalse(any(w in page[0] for _, w in TXT[lang]["codes"]))


class TestElevationSettings(unittest.TestCase):
    def test_mm_switch(self):
        self.assertFalse(Settings.from_env({"RULER_ENV": "test"}).elevation_mm_enabled)
        self.assertTrue(Settings.from_env({"RULER_ENV": "test", "ELEVATION_MM_ENABLED": "on"}).elevation_mm_enabled)
        with self.assertRaises(ConfigError):
            Settings.from_env({"RULER_ENV": "test", "ELEVATION_MM_ENABLED": "yes"})
        with self.assertRaises(ConfigError) as e:
            Settings(env="production", auth_mode="supabase", supabase_url="https://x.test", supabase_jwt_secret="s",
                     data_mode="supabase", spend_mode="supabase", storage_mode="supabase", supabase_secret_key="k",
                     elevation_mm_enabled=True).validate()
        self.assertIn("ELEVATION_MM_ENABLED", str(e.exception))

    def test_font_path_must_exist(self):
        with self.assertRaises(ConfigError) as e:
            Settings.from_env({"RULER_ENV": "test", "ELEVATION_FONT_PATH": os.path.join(os.path.dirname(__file__), "no-such-font.ttf")})
        self.assertIn("ELEVATION_FONT_PATH", str(e.exception))
        self.assertNotIn("no-such-font", str(e.exception))         # names the variable, never its value

    def test_bundled_font_is_the_default(self):
        s = Settings.from_env({"RULER_ENV": "test"})
        self.assertEqual((s.elevation_font_path, s.elevation_font_bold_path), (DEFAULT_FONT_PATH, DEFAULT_FONT_BOLD_PATH))
        self.assertEqual((Settings().elevation_font_path, Settings().elevation_font_bold_path),
                         (DEFAULT_FONT_PATH, DEFAULT_FONT_BOLD_PATH))
        for path in (DEFAULT_FONT_PATH, DEFAULT_FONT_BOLD_PATH):
            with open(path, "rb") as f:
                self.assertEqual(f.read(4), b"\x00\x01\x00\x00", path)     # a TrueType file
            cmap = TTFontFile(path).charToGlyph
            self.assertTrue(all(c in cmap for c in range(0x5D0, 0x5EB)), path)  # every Hebrew letter א–ת
            self.assertTrue(all(c in cmap for c in range(0x20, 0x7F)), path)    # and ASCII (English PDF, numbers)
        self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(DEFAULT_FONT_PATH), "OFL.txt")))  # OFL: ship the licence

    def test_font_can_be_overridden(self):
        s = Settings.from_env({"RULER_ENV": "test", "ELEVATION_FONT_PATH": DEFAULT_FONT_BOLD_PATH})
        self.assertEqual((s.elevation_font_path, s.elevation_font_bold_path), (DEFAULT_FONT_BOLD_PATH, None))
        s = Settings.from_env({"RULER_ENV": "test", "ELEVATION_FONT_PATH": DEFAULT_FONT_BOLD_PATH, "ELEVATION_FONT_BOLD_PATH": DEFAULT_FONT_PATH})
        self.assertEqual((s.elevation_font_path, s.elevation_font_bold_path), (DEFAULT_FONT_BOLD_PATH, DEFAULT_FONT_PATH))

class TestElevationPdfApi(ApiCase):
    def setUp(self):
        self.make(elevation_font_path=FONT, elevation_mm_enabled=True)
        ph = self.photo()
        m, _, _ = kitchen_map()
        r = self.a.put(f"/api/v1/photos/{ph['photo_id']}/map", json={"map": m})
        self.assertEqual(r.status_code, 200, r.content)
        self.url = f"/api/v1/photos/{ph['photo_id']}/elevation"

    def test_customer_pdf_without_mm(self):
        r = self.a.post(self.url + "/pdf", json={"lang": "en"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.headers["content-type"], "application/pdf")
        self.assertEqual(r.headers["cache-control"], "private, no-store")
        shown = pdf_strings(r.content)
        self.assertFalse([t for t in shown if MM.search(t)], shown)
        self.assertEqual(sorted(t for t in shown if re.fullmatch(r"[BWTPG]\d+", t)), sorted(EXPECTED_LABELS))

    def test_customer_pdf_takes_no_scale(self):
        r = self.a.post(self.url + "/pdf", json={"lang": "en", "scale": {"front_id": "F1", "width_mm": 600}})
        self.assertEqual((r.status_code, r.json()["reason"]), (422, "REQUEST_INVALID"))

    def test_mm_refused_without_signed_flag(self):
        for body in ({"lang": "en", "scale": {"front_id": "F1", "width_mm": 600}},
                     {"lang": "en", "final_quote_signed": False, "scale": {"front_id": "F1", "width_mm": 600}}):
            r = self.a.post(self.url + "/pdf-mm", json=body)
            self.assertEqual((r.status_code, r.json()["reason"]), (403, "ELEVATION_MM_LOCKED"))
            self.assertNotEqual(r.headers["content-type"], "application/pdf")

    def test_mm_off_by_default(self):
        self.make(elevation_font_path=FONT)                      # ELEVATION_MM_ENABLED not set
        ph = self.photo()
        m, _, _ = kitchen_map()
        self.a.put(f"/api/v1/photos/{ph['photo_id']}/map", json={"map": m})
        r = self.a.post(f"/api/v1/photos/{ph['photo_id']}/elevation/pdf-mm",
                        json={"lang": "en", "final_quote_signed": True, "scale": {"front_id": "F1", "width_mm": 600}})
        self.assertEqual((r.status_code, r.json()["reason"]), (501, "ELEVATION_MM_OFF"))
        self.assertEqual(self.a.post(f"/api/v1/photos/{ph['photo_id']}/elevation/pdf", json={"lang": "en"}).status_code, 200)

    def test_width_out_of_range_refused(self):
        for bad in (50, 3500):
            r = self.a.post(self.url + "/pdf-mm", json={"lang": "en", "final_quote_signed": True,
                                                         "scale": {"front_id": "F1", "width_mm": bad}})
            self.assertEqual((r.status_code, r.json()["reason"]), (422, "REQUEST_INVALID"), bad)

    def test_too_many_fronts(self):
        self.make(elevation_font_path=FONT, elevation_max_fronts=7)
        ph = self.photo()
        m, _, _ = kitchen_map()
        self.a.put(f"/api/v1/photos/{ph['photo_id']}/map", json={"map": m})
        r = self.a.post(f"/api/v1/photos/{ph['photo_id']}/elevation/pdf", json={"lang": "en"})
        self.assertEqual((r.status_code, r.json()["reason"], r.json()["params"]), (422, "ELEVATION_TOO_MANY", {"max": 7}))

    def test_mm_refused_without_scale(self):
        r = self.a.post(self.url + "/pdf-mm", json={"lang": "en", "final_quote_signed": True})
        self.assertEqual((r.status_code, r.json()["reason"]), (422, "ELEVATION_SCALE_REQUIRED"))
        r = self.a.post(self.url + "/pdf-mm", json={"lang": "en", "final_quote_signed": True,
                                                     "scale": {"front_id": "nope", "width_mm": 600}})
        self.assertEqual((r.status_code, r.json()["reason"]), (422, "ELEVATION_SCALE_INVALID"))

    def test_mm_pdf_when_signed_with_scale(self):
        r = self.a.post(self.url + "/pdf-mm", json={"lang": "en", "final_quote_signed": True,
                                                     "scale": {"front_id": "F1", "width_mm": 600}})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn("elevation-mm-en.pdf", r.headers["content-disposition"])
        self.assertTrue(any(MM.search(t) for t in pdf_strings(r.content)))

    def test_us_sheet_in_inches(self):
        """T-020: a quote stamped in inches gets its ordering sheet in inches (1/16"), no mm anywhere, still an estimate."""
        r = self.a.post(self.url + "/pdf-mm", json={"lang": "en", "final_quote_signed": True, "country": "US", "units": "in",
                                                     "scale": {"front_id": "F1", "width_mm": 600.08}})
        self.assertEqual(r.status_code, 200, r.content)
        shown = pdf_strings(r.content)
        self.assertFalse([t for t in shown if MM.search(t)], shown)
        # the embedded font's subset codes: the no-break space and × do not decode as themselves here
        self.assertTrue(any(re.fullmatch(r'Measured front W1 = 23\s5/8"', t) for t in shown), shown)
        self.assertTrue(any(re.match(r'23\s5/8" \S 29\s3/4"$', t) for t in shown), shown)
        self.assertTrue(any("are estimates" in t for t in shown))

    def test_units_from_the_quote_stamp_not_the_country(self):
        """T-020 r2 (Vera 1–2): the sheet's units are the quote's stamp. A US account's quote without a stamp (made before
        T-020) gets the metric sheet with its snapping; an 'in' stamp gets inches whatever the account's country."""
        ask = {"lang": "en", "final_quote_signed": True, "scale": {"front_id": "F1", "width_mm": 600}}
        old_us = pdf_strings(self.a.post(self.url + "/pdf-mm", json={**ask, "country": "US"}).content)
        self.assertTrue(any(MM.search(t) for t in old_us))
        self.assertFalse([t for t in old_us if '"' in t])
        il = pdf_strings(self.a.post(self.url + "/pdf-mm", json={**ask, "country": "IL"}).content)
        body = lambda ts: " ".join(t for t in ts if "Date" not in t)               # the date and the paper follow the country
        self.assertEqual(body(old_us), body(il))                                       # the same metric sheet
        stamped = pdf_strings(self.a.post(self.url + "/pdf-mm", json={**ask, "country": "IL", "units": "in"}).content)
        self.assertFalse([t for t in stamped if MM.search(t)], stamped)
        self.assertTrue(any(re.fullmatch(r'Measured front W1 = 23\s5/8"', t) for t in stamped), stamped)
        r = self.a.post(self.url + "/pdf-mm", json={**ask, "units": "cm"})
        self.assertEqual(r.status_code, 422)

    def test_typed_sizes_are_the_order_sizes(self):
        """T-020 r2 (owner-eye 6): a front the quote has typed sizes for orders exactly those, not the photo's; the
        photo's size stays small beside it ("from photo")."""
        ask = {"lang": "en", "final_quote_signed": True, "scale": {"front_id": "F1", "width_mm": 600.08}, "units": "in",
               "measures": {"F1": {"w_mm": 762, "h_mm": 755.65}}}
        shown = pdf_strings(self.a.post(self.url + "/pdf-mm", json=ask).content)
        self.assertTrue(any(re.match(r'30" \S 29\s3/4"$', t) for t in shown), shown)   # typed 30" × 29 3/4"
        self.assertTrue(any(re.match(r'from photo 23\s5/8" \S 29\s3/4"$', t) for t in shown), shown)
        self.assertTrue(any("typed on the measuring sheet" in t for t in shown))
        mm = pdf_strings(self.a.post(self.url + "/pdf-mm", json={**ask, "units": "mm",
                                                                  "measures": {"F1": {"w_mm": 612.4, "h_mm": 700}}}).content)
        self.assertTrue(any(re.fullmatch(r"612\S700", t) for t in mm), mm)            # typed mm: whole, not snapped
        self.assertTrue(any("typed on the measuring sheet" in t for t in mm))
        r = self.a.post(self.url + "/pdf-mm", json={**ask, "measures": {"F1": {"w_mm": 5, "h_mm": 700}}})
        self.assertEqual(r.status_code, 422)

    def test_hebrew_without_font_is_refused(self):
        self.make(elevation_font_path=None, elevation_font_bold_path=None)
        ph = self.photo()
        m, _, _ = kitchen_map()
        self.a.put(f"/api/v1/photos/{ph['photo_id']}/map", json={"map": m})
        self.url = f"/api/v1/photos/{ph['photo_id']}/elevation"
        r = self.a.post(self.url + "/pdf", json={"lang": "he"})
        self.assertEqual((r.status_code, r.json()["reason"]), (503, "ELEVATION_FONT_MISSING"))
        r = self.a.post(self.url + "/pdf", headers={"Accept-Language": "he"})   # default = caller's language
        self.assertEqual(r.json()["reason"], "ELEVATION_FONT_MISSING")

    def test_hebrew_pdf(self):
        r = self.a.post(self.url + "/pdf", json={"lang": "he"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn(b"/FontFile2", r.content)

    def test_other_user_gets_404(self):
        for path, body in (("/pdf", {}), ("/pdf-mm", {"final_quote_signed": True,
                                                       "scale": {"front_id": "F1", "width_mm": 600}}),
                           ("/pdf-mm", {})):
            r = self.b.post(self.url + path, json=body)
            self.assertEqual((r.status_code, r.json()["reason"]), (404, "NOT_FOUND"), path)


if __name__ == "__main__":
    unittest.main()


def opened_map(handles=True):
    """kitchen_map with openings as the editor writes them (elevation (b)): wall pairs open outwards, drawers, base
    doors on the ends; W4 still a guess; one door with 3 typed cups; handles set by the carpenter (none is guessed)."""
    m, w, h = kitchen_map()
    o = {"F1": "hinge_left", "F2": "hinge_right", "F3": "hinge_left", "F4": "hinge_right",
         "F5": "hinge_left", "F6": "drawer", "F7": "drawer", "F8": "hinge_right"}
    for f in m["fronts"]:
        f["opening"], f["opening_src"] = o[f["id"]], "set"
    by = {f["id"]: f for f in m["fronts"]}
    by["F4"]["opening_src"] = "guess"
    by["F5"].update(hinges=3, hinge_cups=[{"edge": "top", "mm": 90}, {"edge": "bottom", "mm": 400}, {"edge": "bottom", "mm": 95}])
    if handles:
        by["F1"]["handle"] = {"type": "knob", "place": "bottom"}
        by["F2"]["handle"] = {"type": "profile"}
        by["F3"]["handle"] = {"type": "push"}
        for fid in ("F4", "F5", "F6", "F7", "F8"):
            by[fid]["handle"] = {"type": "bar"}
    return m, w, h


def tx(lang, s):
    return visual(s) if lang == "he" else s


class TestOpenings(TestLayout):
    """Elevation (b) on the PDF: symbols, fills, legend rows for what is used, counts, the not-confirmed warning
    (ordering sheet only, never a refusal, Q13) – he and en, inside the layout zones of (c)."""

    def setUp(self):
        self.m, self.w, self.h = opened_map()
        self.A = analyse_map(self.m, self.w, self.h)

    def leg(self, lang, key):
        return tx(lang, TXT[lang]["leg"][key])

    def test_map_is_valid_for_the_engine_schema(self):
        from cloud.mapdoc import validate_map
        validate_map(copy.deepcopy(self.m))

    def test_customer_copy_switch_on_by_default_and_off(self):
        """D-160 (tentative): the one switch is on by default; off keeps openings and handles off the customer copy."""
        from cloud.config import Settings
        self.assertTrue(Settings().elevation_customer_openings)
        self.assertTrue(Settings.from_env({"RULER_ENV": "test", "ELEVATION_CUSTOMER_OPENINGS": "on"}).elevation_customer_openings)
        self.assertFalse(Settings.from_env({"RULER_ENV": "test", "ELEVATION_CUSTOMER_OPENINGS": "off"}).elevation_customer_openings)
        for lang in ("en", "he"):
            texts, lay = self.render(lang)
            self.check(lay, lang)
            legend = [b[2] for b in lay["boxes"] if b[0] == "legend"]
            for k in TXT[lang]["leg"]:
                self.assertNotIn(self.leg(lang, k), legend, (lang, k))
            self.assertNotIn(tx(lang, TXT[lang]["qty_hinges"]), texts)
            self.assertNotIn(tx(lang, TXT[lang]["push_mark"]), texts)

    def test_customer_copy_switch_on(self):
        for lang in ("en", "he"):
            texts, lay = self.render(lang, customer_openings=True)
            self.check(lay, lang)
            for k in ("fill_door", "fill_drawer", "fill_kick", "apex", "bar", "knob", "profile", "push"):
                self.assertIn(self.leg(lang, k), texts, (lang, k))
            for k in ("cup", "guess", "lift"):                          # sizes / working marks: ordering sheet only
                self.assertNotIn(self.leg(lang, k), texts, (lang, k))
            self.assertNotIn("?", texts)
            self.assertFalse([t for t in texts if MM.search(t)], lang)  # D-91: still no mm anywhere
            self.assertNotIn("90", texts)                               # no cup distance
            self.assertIn("–", texts)                                   # hinges column: "–"
            self.assertIn(tx(lang, TXT[lang]["qty_hinges"]), texts)

    def test_ordering_sheet(self):
        for lang in ("en", "he"):
            texts, lay = self.render(lang, scale={"front_id": "F1", "width_mm": 600})
            self.check(lay, lang)
            self.assertIn(self.leg(lang, "cup"), texts)
            self.assertIn(self.leg(lang, "guess"), texts)
            self.assertIn("?", texts)                                   # W4 is still a guess
            self.assertIn(tx(lang, TXT[lang]["unconfirmed_one"].format(n=1, list="W4")), texts)   # F9: real singular
            for mm in ("90", "400", "95", "100"):                       # typed cups, and the 100 mm defaults
                self.assertIn(mm, texts, (lang, mm))
            # counts: 6 doors (2 hinges each, F5 has 3) → 13 hinges; handles = 5 bars + 1 knob (not profile / push)
            table = [b[2] for b in lay["boxes"] if b[0] == "table"]
            self.assertIn("13", table)
            self.assertIn("6", table)
            # F3: the measured size keeps width × height order in Hebrew too (the wide drawer B2: width first, larger)
            word = tx(lang, "from photo" if lang == "en" else "מהתמונה")   # T-020 r5: was "measured" / «מדוד»
            meas = [re.fullmatch(r"(\d+)×(\d+)", t.replace(word, "").strip()) for t in texts if word in t]
            self.assertTrue(any(m_ and int(m_[1]) > 2 * int(m_[2]) for m_ in meas), (lang, meas))
            # F10: the measured front is its own text call, never inside the Hebrew sentence
            item = tx(lang, TXT[lang]["measured_front"].format(front="W1", width="600", unit=TXT[lang]["unit"]))
            self.assertIn(item, texts)
            self.assertFalse([t for t in texts if "W1" in t and t != item and t != "W1"], lang)

    def test_plural_warning(self):
        m, w, h = opened_map()
        for f in m["fronts"]:
            if f["id"] in ("F1", "F5"):
                f["opening_src"] = "guess"
        A = analyse_map(m, w, h)
        for lang in ("en", "he"):
            texts, _ = self.render(lang, A=A, fronts=m["fronts"], scale={"front_id": "F1", "width_mm": 600})
            joined = " ".join(texts)
            if lang == "en":
                self.assertIn("3 fronts not confirmed: ", joined)
            else:
                self.assertIn(visual("חזיתות לא אושרו"), joined)
                self.assertNotIn(visual("חזית אחת"), joined)
            self.assertNotIn("front(s)", joined)

    def test_no_openings_no_new_rows(self):
        m, w, h = kitchen_map()
        A = analyse_map(m, w, h)
        for lang in ("en", "he"):
            for scale in (None, {"front_id": "F1", "width_mm": 600}):
                texts, lay = self.render(lang, A=A, fronts=m["fronts"], scale=scale, customer_openings=True)
                self.check(lay, lang)
                legend = [b[2] for b in lay["boxes"] if b[0] == "legend"]
                for k in TXT[lang]["leg"]:
                    self.assertNotIn(self.leg(lang, k), legend)
                self.assertNotIn(tx(lang, TXT[lang]["qty_hinges"]), texts)

    def test_no_guessed_handle(self):
        """Owner 2026-12-18: no handle is guessed – without the carpenter's (or a kitchen-wide) handle none is drawn."""
        m, w, h = opened_map(handles=False)
        A = analyse_map(m, w, h)
        for lang in ("en", "he"):
            texts, lay = self.render(lang, A=A, fronts=m["fronts"], scale={"front_id": "F1", "width_mm": 600})
            for k in ("bar", "knob", "profile", "push"):
                self.assertNotIn(self.leg(lang, k), texts, (lang, k))
            self.assertIn("0", [b[2] for b in lay["boxes"] if b[0] == "table"])
            # D-159: the ordering sheet lists the fronts without a handle (a warning, the PDF is still made)
            line = [t for t in texts if t.startswith(tx(lang, TXT[lang]["handle_not_set"].split(":")[0])) or
                    t.endswith(tx(lang, TXT[lang]["handle_not_set"].split(":")[0]))]
            self.assertEqual(len(line), 1, (lang, texts))
            self.assertIn("W1", line[0])
            # the customer copy shows no warnings
            texts, _ = self.render(lang, A=A, fronts=m["fronts"], customer_openings=True)
            self.assertFalse([t for t in texts if tx(lang, TXT[lang]["handle_not_set"].split(":")[0]) in t], lang)

    def test_measured_front_has_its_label_in_hebrew_too(self):
        """Owner's eye F12: «חזית נמדדת W1: 600 מ״מ» like the English "Measured front …"; no «(בשורת התאריך)»."""
        self.assertIn("חזית נמדדת", TXT["he"]["measured_front"])
        self.assertNotIn("בשורת התאריך", TXT["he"]["note_mm"])
        item = TXT["he"]["measured_front"].format(front="W1", width="600", unit=TXT["he"]["unit"])
        self.assertEqual(item, "חזית נמדדת W1: 600 מ״מ")
        texts, _ = self.render("he", scale={"front_id": "F1", "width_mm": 600})
        self.assertIn(visual(item), texts)

    def test_no_openings_drawing_is_centred(self):
        """Owner's eye S1: without openings the drawing is centred across the page (zones still apart: check)."""
        m, w, h = kitchen_map()
        A = analyse_map(m, w, h)
        for lang in ("en", "he"):
            texts, lay = self.render(lang, A=A, fronts=m["fronts"], customer_openings=True)
            self.check(lay, lang)
            x0, y0, x1, y1 = lay["zones"]["drawing"]
            pw = lay["page"][0]
            self.assertAlmostEqual((x0 + x1) / 2, pw / 2, delta=1, msg=lang)
        for lang in ("en", "he"):                                   # with openings too (round 3), both copies
            for scale in (None, {"front_id": "F1", "width_mm": 600}):
                texts, lay = self.render(lang, scale=scale, customer_openings=True)
                self.check(lay, (lang, bool(scale)))
                x0, _, x1, _ = lay["zones"]["drawing"]
                self.assertAlmostEqual((x0 + x1) / 2, lay["page"][0] / 2, delta=1, msg=(lang, bool(scale)))

    def test_drawer_line_is_in_the_legend(self):
        """Owner's eye F18: the drawer's top line is drawn in the legend's drawer swatch; lists start with the wall row."""
        import cloud.elevation_pdf as EP
        self.assertEqual(sorted(["B2", "W10", "B1", "W2", "T1"], key=EP.label_order), ["W2", "W10", "T1", "B1", "B2"])
        seen, orig = [], EP.draw_symbol
        EP.draw_symbol = lambda d, kind, payload, u, y: (seen.append(payload), orig(d, kind, payload, u, y))
        try:
            self.render("en", scale={"front_id": "F1", "width_mm": 600})
        finally:
            EP.draw_symbol = orig
        self.assertIn("fill_drawer_grip", seen)                    # opened_map has drawers that open as drawers
        self.assertNotIn("fill_drawer", seen)

    def test_long_legend_he_en(self):
        for lang in ("en", "he"):
            long_leg = {k: (v + " ") * 6 for k, v in TXT[lang]["leg"].items()}
            orig = TXT[lang]["leg"]
            TXT[lang]["leg"] = long_leg
            try:
                for scale in (None, {"front_id": "F1", "width_mm": 600}):
                    texts, lay = self.render(lang, scale=scale, customer_openings=True)
                    self.check(lay, (lang, "long", bool(scale)))
                    self.assertIn("legend", lay["zones"])
            finally:
                TXT[lang]["leg"] = orig

    def test_page_sizes(self):
        """Design L5 on other papers: US Letter and portrait, he and en, customer and ordering sheet, long legend."""
        from reportlab.lib.pagesizes import A4, landscape, letter, portrait
        for size in (landscape(letter), portrait(letter), portrait(A4)):
            for lang in ("en", "he"):
                for scale in (None, {"front_id": "F1", "width_mm": 600}):
                    texts, lay = self.render(lang, scale=scale, customer_openings=True, pagesize=size)
                    self.check(lay, (size, lang, bool(scale)))
                    self.assertEqual(lay["page"], size)
            orig = TXT["he"]["leg"]
            TXT["he"]["leg"] = {k: (v + " ") * 6 for k, v in orig.items()}
            try:
                _, lay = self.render("he", scale={"front_id": "F1", "width_mm": 600}, pagesize=size)
                self.check(lay, (size, "he long"))
            finally:
                TXT["he"]["leg"] = orig

    def test_lift_up_and_fixed_and_kitchen_handle(self):
        m, w, h = opened_map(handles=False)
        by = {f["id"]: f for f in m["fronts"]}
        by["F1"]["opening"] = "lift_up"; by["F1"].pop("hinges", None)
        by["F8"]["opening"] = "fixed"
        m["handle_default"] = {"type": "knob"}
        A = analyse_map(m, w, h)
        for lang in ("en", "he"):
            lay = {}
            _, texts = render_pdf(A, m["fronts"], lang, title="Synthetic", date_text="18.12.2026",
                                  font_path=FONT if lang == "he" else None, layout=lay, handle_default=m["handle_default"],
                                  scale={"front_id": "F2", "width_mm": 600})
            self.check(lay, lang)
            self.assertIn(self.leg(lang, "lift"), texts)
            self.assertIn(self.leg(lang, "knob"), texts)
            self.assertNotIn(self.leg(lang, "bar"), texts)              # the kitchen's knob, nothing guessed
            self.assertIn(tx(lang, TXT[lang]["fixed"]), texts)

    def test_build_pdf_reads_handle_default_and_switch(self):
        m, w, h = opened_map(handles=False)
        m["handle_default"] = {"type": "push"}
        _, off = build_pdf(m, w, h, "en", title="Synthetic", date_text="18.12.2026")
        self.assertNotIn(TXT["en"]["leg"]["push"], off)
        _, on = build_pdf(m, w, h, "en", title="Synthetic", date_text="18.12.2026", customer_openings=True)
        self.assertIn(TXT["en"]["leg"]["push"], on)
        self.assertNotIn(TXT["en"]["leg"]["bar"], on)


class TestSharedRules(unittest.TestCase):
    """cloud/sizes.py and cloud/openings.py against schema/rules.cases.json – the web tests run the same cases on
    web/src/core/{sizes,openings}.ts, so the two copies of each rule give the same answers (Q14: no guess here)."""

    @classmethod
    def setUpClass(cls):
        import json
        from pathlib import Path
        cls.C = json.loads((Path(__file__).resolve().parents[2] / "schema" / "rules.cases.json").read_text(encoding="utf-8"))

    def test_snap(self):
        from cloud import sizes as SZ
        self.assertEqual(SZ.RULES["status"], "provisional")
        for c in self.C["snap"]:
            self.assertEqual(SZ.snap_mm(c["raw"], c["axis"]), (c["mm"], c["std"]), c)
        got = SZ.snap_sizes(self.C["snap_sizes"]["fronts"])
        for k, e in self.C["snap_sizes"]["expect"].items():
            self.assertEqual((got[k]["w"], got[k]["h"]), (e["w"], e["h"]), k)

    def test_codes(self):
        """F17 / F19 / F20: the engine's front codes against the shared cases (core/quoteFlow.ts frontCodes runs them too)."""
        from cloud.elevation import classify, infer_groups, infer_rows, number
        for c in self.C["codes"]:
            fmeta = {k: dict(v) for k, v in c["fronts"].items()}
            walls = [{"boxes": {k: list(b) for k, b in w["boxes"].items()}, "drawn": True} for w in c["walls"]]
            if c["infer"]:
                allb = {k: b for w in walls for k, b in w["boxes"].items()}
                # T-009d: the row read with no floor cue is marked guessed (all its fronts), the same in TS
                _, guessed = infer_rows(allb, fmeta, c.get("row_override"))
                self.assertIsInstance(c["guessed"], bool, c["$comment"])
                self.assertEqual(bool(guessed), c["guessed"], c["$comment"])
                if c["guessed"]:
                    self.assertEqual(guessed, {k for k, f in fmeta.items() if f.get("kind") != "plinth"}, c["$comment"])
                fmeta = infer_groups(allb, fmeta, c.get("row_override"))
            for w in walls:
                classify(w, fmeta)
            number(walls, fmeta)
            got = {k: v for w in walls for k, v in w["label"].items()}
            self.assertEqual(got, c["expect"], c["$comment"])

    def test_map_without_row_groups_names_the_wall_row_w(self):
        """F19 (CTO): the synthetic map has no row groups – the engine infers them: upper row W, no T, legend matches."""
        from cloud.elevation import analyse_map
        m, w, h = kitchen_map()
        m["fronts"] = [{k: v for k, v in f.items() if k != "group"} for f in m["fronts"]]   # as the fake engine saves it
        A = analyse_map(m, w, h)
        cats = {c for wall in A["walls"] for c in wall["cat"].values()}
        labels = sorted(v for wall in A["walls"] for v in wall["label"].values())
        self.assertNotIn("T", cats)
        self.assertEqual([x for x in labels if x.startswith("W")], ["W1", "W2", "W3", "W4"])
        pdf, texts = build_pdf(m, w, h, "en", title="t", date_text="1")
        names = dict(TXT["en"]["codes"])
        self.assertIn(names["W"], texts)                                # "Wall"
        self.assertNotIn(names["T"], texts)                             # no "Tall"
        _, he = build_pdf(m, w, h, "he", title="t", date_text="1", font_path=FONT)
        self.assertIn(visual(TXT["he"]["codes_note"]), he, "O3 / F22: one short legend line, never split, no letters in it")
        self.assertFalse(re.search("[A-Z]", TXT["he"]["codes_note"]))  # the code rows above it pair each letter with its word
        self.assertEqual(TXT["en"]["codes_note"], "")                    # one swap: English has no such line

    def test_pdf_follows_row_override(self):
        """T-009d (CTO): one plain row with no floor cue is guessed W; the map's row_override B makes the drawing,
        the PDF codes and its legend base. The schema takes W / B only."""
        from cloud.elevation import analyse_map, infer_rows
        from cloud.mapdoc import MapInvalid, validate_map
        H = lambda y: [[0, y], [1800, y]]                                 # noqa: E731
        V = lambda x: [[x, 0], [x, 1200]]                                 # noqa: E731
        m = {"lines": {"T": H(500), "B": H(1000), "X0": V(300), "X1": V(700), "X2": V(1100), "X3": V(1500)},
             "fronts": [{"id": f"F{i}", "type": "front", "kind": "door", "sides": ["T", f"X{i + 1}", "B", f"X{i}"]}
                        for i in range(3)]}
        boxes = {f"F{i}": [300 + 400 * i, 500, 700 + 400 * i, 1000] for i in range(3)}
        self.assertEqual(infer_rows(boxes, {k: {"kind": "door"} for k in boxes})[1], set(boxes))   # guessed
        names = dict(TXT["en"]["codes"])
        for over, code, word, other in ((None, "W", names["W"], names["B"]), ("B", "B", names["B"], names["W"]),
                                        ("W", "W", names["W"], names["B"])):
            d = copy.deepcopy(m)
            if over:
                d["row_override"] = over
                validate_map(copy.deepcopy(d))
            labels = sorted(v for w in analyse_map(d, 1800, 1200)["walls"] for v in w["label"].values())
            self.assertEqual(labels, [f"{code}1", f"{code}2", f"{code}3"], over)
            _, texts = build_pdf(d, 1800, 1200, "en", title="t", date_text="1")
            self.assertIn(word, texts, over)                              # the legend follows the override
            self.assertNotIn(other, texts, over)
            self.assertIn(f"{code}1", texts, over)                        # and the codes on the drawing
        # r2 (Vera): a bad value is dropped with a warning and the map is kept (the row shows its guess again)
        for bad in ("T", "b", 1, None):
            d = {**copy.deepcopy(m), "row_override": bad}
            with self.assertLogs("ruler.engine.mapdoc", level="WARNING"):
                out = validate_map(d)
            self.assertNotIn("row_override", out)
            self.assertEqual(out["fronts"], m["fronts"])
            labels = sorted(v for w in analyse_map({**copy.deepcopy(m), "row_override": bad}, 1800, 1200)["walls"]
                            for v in w["label"].values())
            self.assertEqual(labels, ["W1", "W2", "W3"])                  # the engine ignores it when drawing too
        with self.assertRaises(MapInvalid):                               # the rest of the map is still checked
            validate_map({**copy.deepcopy(m), "row_override": "T", "fronts": "x"})

    def test_backsplash_is_never_an_oven(self):
        """Owner's eye T-009c: the synthetic kitchen's gap between the wall row and the worktop is the backsplash. Even
        with every front marked base (no wall row to tell them apart) it is not named "oven"; a gap inside a run is."""
        from cloud.elevation import analyse_map
        m, w, h = kitchen_map()
        for f in m["fronts"]:
            f["group"] = "B"
        names = [x["name"] for wall in analyse_map(m, w, h)["walls"] for x in wall["holes"]]
        self.assertNotIn("oven", names)

    def test_dates(self):
        """F16: the PDF's date line in the app's format (web/src/core/dates.ts runs the same cases)."""
        from datetime import date
        from cloud.dates import format_day
        for c in self.C["dates"]:
            for lang in ("en", "he"):
                self.assertEqual(format_day(date.fromisoformat(c["iso"]), lang), c[lang], (c, lang))

    def test_hinges_cups_handles(self):
        from cloud import openings as OP
        from cloud.mapdoc import front_kind
        self.assertEqual(OP.RULES["status"], "provisional")
        for c in self.C["hinges"]:
            self.assertEqual(OP.default_hinges(c["edge_mm"]), c["n"], c)
        for c in self.C["cups"]:
            self.assertEqual([list(x) for x in OP.cups(c["front"], c["w"], c["h"])], c["cups"], c)
        for c in self.C["handles"]:
            self.assertEqual(OP.handle_of(c["front"], front_kind(c["front"]), c["row"], c["kitchen"]), c["handle"], c)
        self.assertEqual(OP.hinge_count({"opening": "hinge_left", "hinges": 3.0}, None, None), 3)   # 3.0 = 3, as Zod
        self.assertFalse(OP.has_openings([{"id": "A"}]))
