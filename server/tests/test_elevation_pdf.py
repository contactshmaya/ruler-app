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
        self.assertTrue(all(int(v) % 5 == 0 for c in caps for v in c.split("×")))   # rounded to 5 mm
        self.assertEqual(texts[texts.index("W1") + 1].split("×")[0], "600")     # F1 = W1, the measured front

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

    def render(self, lang, A=None, fronts=None, scale=None):
        lay = {}
        _, texts = render_pdf(A or self.A, fronts or self.m["fronts"], lang, title="Synthetic", date_text="18.12.2026",
                              font_path=FONT if lang == "he" else None, scale=scale, layout=lay)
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
        self.assertFalse(Settings.from_env({}).elevation_mm_enabled)
        self.assertTrue(Settings.from_env({"ELEVATION_MM_ENABLED": "on"}).elevation_mm_enabled)
        with self.assertRaises(ConfigError):
            Settings.from_env({"ELEVATION_MM_ENABLED": "yes"})
        with self.assertRaises(ConfigError) as e:
            Settings(env="production", auth_mode="supabase", supabase_url="https://x.test", supabase_jwt_secret="s",
                     data_mode="supabase", spend_mode="supabase", storage_mode="supabase", supabase_secret_key="k",
                     elevation_mm_enabled=True).validate()
        self.assertIn("ELEVATION_MM_ENABLED", str(e.exception))

    def test_font_path_must_exist(self):
        with self.assertRaises(ConfigError) as e:
            Settings.from_env({"ELEVATION_FONT_PATH": os.path.join(os.path.dirname(__file__), "no-such-font.ttf")})
        self.assertIn("ELEVATION_FONT_PATH", str(e.exception))
        self.assertNotIn("no-such-font", str(e.exception))         # names the variable, never its value

    def test_bundled_font_is_the_default(self):
        s = Settings.from_env({})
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
        s = Settings.from_env({"ELEVATION_FONT_PATH": DEFAULT_FONT_BOLD_PATH})
        self.assertEqual((s.elevation_font_path, s.elevation_font_bold_path), (DEFAULT_FONT_BOLD_PATH, None))
        s = Settings.from_env({"ELEVATION_FONT_PATH": DEFAULT_FONT_BOLD_PATH, "ELEVATION_FONT_BOLD_PATH": DEFAULT_FONT_PATH})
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
