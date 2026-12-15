"""Elevation PDF (T-012): customer copy without mm (D-91), mm version only with the signed flag (D-113) and a scale
(D-111). Synthetic kitchen only, $0.

Hebrew tests need a Hebrew TTF with an embeddable licence in ELEVATION_FONT_PATH (none is in the repo or on the dev
PC yet – docs/licences.md); without it they are skipped, and the API refuses Hebrew with ELEVATION_FONT_MISSING.
"""
import os
import re
import sys
import unittest
import zlib
from base64 import a85decode

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.elevation_pdf import FontMissing, ScaleInvalid, build_pdf, visual  # noqa: E402
from cloud.providers import FakeMapProvider  # noqa: E402
from tests.test_cloud_api import ApiCase, synthetic_kitchen  # noqa: E402

FONT = os.environ.get("ELEVATION_FONT_PATH") or None
NO_FONT = "ELEVATION_FONT_PATH not set: no Hebrew font with an embeddable licence on this PC yet (docs/licences.md)"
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
        try:
            raw = zlib.decompress(a85decode(re.sub(rb"\s", b"", raw).removesuffix(b"~>"), adobe=False))
        except (ValueError, zlib.error):
            pass
        for s in re.findall(rb"\(((?:\\.|[^\\)])*)\)\s*Tj", raw):
            s = re.sub(rb"\\([0-7]{1,3}|.)", lambda m: bytes([int(m[1], 8)]) if m[1][:1].isdigit() else m[1], s)
            out.append(s.decode("cp1252"))                  # Helvetica = WinAnsiEncoding
    return out


EXPECTED_LABELS = ["W1", "W2", "W3", "W4", "B1", "B2", "B3", "B4"]


class TestBuildPdf(unittest.TestCase):
    def setUp(self):
        self.m, self.w, self.h = kitchen_map()

    def build(self, lang="en", **kw):
        return build_pdf(self.m, self.w, self.h, lang, title="Synthetic", date_text="14.12.2026", **kw)

    def test_customer_copy_has_no_mm(self):
        pdf, texts = self.build()
        self.assertTrue(pdf.startswith(b"%PDF"))
        shown = pdf_strings(pdf)
        self.assertIn("Kitchen elevation", shown)
        self.assertEqual(sorted(shown), sorted(texts))             # the log is what the page shows
        self.assertFalse([t for t in shown if MM.search(t)], shown)
        self.assertFalse([t for t in shown if "×" in t])            # no W×H size captions
        self.assertNotRegex(pdf.decode("latin-1"), r"\bmm\b")      # not in the raw file either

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
        with self.assertRaises(ScaleInvalid):
            self.build(scale={"front_id": "F1", "width_mm": 0})

    def test_hebrew_needs_a_font(self):
        with self.assertRaises(FontMissing):
            self.build("he")

    @unittest.skipUnless(FONT, NO_FONT)
    def test_hebrew_right_to_left(self):
        pdf, texts = self.build("he", font_path=FONT)
        self.assertIn(b"/FontFile2", pdf)                          # the font is embedded
        self.assertIn("שרטוט חזיתות"[::-1], texts)                 # drawn in display order (right to left)
        self.assertIn(visual("תאריך: 14.12.2026   ·   Synthetic"), texts)
        self.assertEqual(visual("תאריך: 14.12.2026"), "14.12.2026 :ךיראת")
        self.assertFalse([t for t in texts if MM.search(t)], texts)
        self.assertEqual(sorted(t for t in texts if re.fullmatch(r"[BWTPG]\d+", t)), sorted(EXPECTED_LABELS))

    @unittest.skipUnless(FONT, NO_FONT)
    def test_hebrew_mm_version(self):
        _, texts = self.build("he", font_path=FONT, scale={"front_id": "F1", "width_mm": 600})
        self.assertTrue(any("מ״מ" in t for t in texts))


class TestElevationPdfApi(ApiCase):
    def setUp(self):
        self.make(elevation_font_path=FONT)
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
        if FONT:
            self.skipTest("ELEVATION_FONT_PATH is set: the refusal is tested without it")
        r = self.a.post(self.url + "/pdf", json={"lang": "he"})
        self.assertEqual((r.status_code, r.json()["reason"]), (503, "ELEVATION_FONT_MISSING"))
        r = self.a.post(self.url + "/pdf", headers={"Accept-Language": "he"})   # default = caller's language
        self.assertEqual(r.json()["reason"], "ELEVATION_FONT_MISSING")

    @unittest.skipUnless(FONT, NO_FONT)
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
