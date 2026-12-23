"""T-045: the openings ordering sheet on every paper, mm and inch, he and en.

The cause of the old crash (T-044 hand-off): with the openings columns the counts table is 380 pt wide, so on a page
420 pt wide the warnings column beside it came out below zero (420 − 2·28 − 380 − 24 = −40 pt) and `_Doc.wrap` failed
with `ValueError: max() iterable argument is empty`. Now a warnings column narrower than WARN_MIN_W goes under the
table across the page, and `wrap` refuses a width ≤ 0 by name instead of failing inside `max`.

Every real paper – A3 (1190×842 pt), A4 and US Letter, landscape and portrait – keeps all the layout rules of
TestLayout.check (zones never meet, every text inside its zone, the footer band), in mm and in inch.
The 420×297 pt page (A3's millimetres read as points, an A6-sized test page; the app only prints A4 or Letter,
cloud/locale.py) renders now with the warnings inside the table zone and on the page; see the card for what still
does not fit on a page that small. Synthetic kitchen only, $0.
"""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from reportlab.lib.pagesizes import A3, A4, LETTER, landscape, portrait  # noqa: E402

from cloud import elevation_pdf as EP  # noqa: E402
from cloud.elevation import analyse_map  # noqa: E402
from cloud.elevation_pdf import TXT, render_pdf, visual  # noqa: E402
import tests.test_elevation_pdf as TE  # noqa: E402
from tests.test_elevation_pdf import FONT, MM, kitchen_map, opened_map  # noqa: E402

SCALE = {"front_id": "F1", "width_mm": 600}
PAPERS = {"A3": landscape(A3), "A4": landscape(A4), "Letter": landscape(LETTER),
          "A3 portrait": portrait(A3), "A4 portrait": portrait(A4), "Letter portrait": portrait(LETTER)}


def render(build, lang, units, pagesize, scale=SCALE, customer_openings=False):
    m, w, h = build()
    A = analyse_map(copy.deepcopy(m), w, h)
    lay = {}
    _, texts = render_pdf(A, m["fronts"], lang, title="Synthetic", date_text="23.12.2026",
                          font_path=FONT if lang == "he" else None, scale=scale, layout=lay,
                          customer_openings=customer_openings, pagesize=pagesize, units=units)
    return texts, lay


def warning(lang):
    s = TXT[lang]["unconfirmed_one"].format(n=1, list="W4")
    return visual(s) if lang == "he" else s


def warning_lines(lay, lang):
    """The table zone's text lines that are pieces of the not-confirmed warning (every word of the line in it)."""
    words = set(warning(lang).split())
    return [b for b in lay["boxes"] if b[0] == "table" and b[2].split() and set(b[2].split()) <= words
            and not b[2].strip().isdigit()]


class TestOrderingSheetEveryPaper(unittest.TestCase):
    check = TE.TestLayout.check                                 # the layout rules L1–L5 of test_elevation_pdf

    def test_ordering_sheet_a3_a4_letter_mm_and_inch(self):
        for paper, size in PAPERS.items():
            for lang in ("en", "he"):
                for units in ("mm", "in"):
                    what = (paper, lang, units)
                    with self.subTest(what=what):
                        texts, lay = render(opened_map, lang, units, size)
                        self.check(lay, what)
                        self.assertEqual(lay["page"], size)
                        joined = " ".join(texts)
                        # the not-confirmed warning is there, whole, on one line or more inside the table zone
                        warn = " ".join(b[2] for b in warning_lines(lay, lang))
                        for word in warning(lang).split():
                            self.assertIn(word, warn.split(), what)
                        if units == "in":
                            self.assertFalse([t for t in texts if MM.search(t)], what)
                            self.assertIn('"', joined, what)
                        else:
                            self.assertTrue([t for t in texts if MM.search(t)], what)

    def test_customer_copy_with_openings_every_paper(self):
        for paper, size in PAPERS.items():
            for lang in ("en", "he"):
                with self.subTest(paper=paper, lang=lang):
                    texts, lay = render(opened_map, lang, "mm", size, scale=None, customer_openings=True)
                    self.check(lay, (paper, lang))
                    self.assertFalse([t for t in texts if MM.search(t)], (paper, lang))

    def test_kitchen_without_openings_every_paper(self):
        for paper, size in PAPERS.items():
            for lang in ("en", "he"):
                for units in ("mm", "in"):
                    with self.subTest(paper=paper, lang=lang, units=units):
                        _, lay = render(kitchen_map, lang, units, size)
                        self.check(lay, (paper, lang, units))

    def test_small_page_ordering_sheet_renders_with_warnings_under_the_table(self):
        """The old crash: 420×297 pt, openings ordering sheet, he and en, mm and inch, sheet and customer copy."""
        size = (420, 297)
        for lang in ("en", "he"):
            for units in ("mm", "in"):
                for scale, cust in ((SCALE, False), (SCALE, True), (None, True)):
                    what = (lang, units, bool(scale), cust)
                    with self.subTest(what=what):
                        texts, lay = render(opened_map, lang, units, size, scale=scale, customer_openings=cust)
                        pw, ph = lay["page"]
                        for zone, (x0, y0, x1, y1), s in lay["boxes"]:     # every text on the paper
                            self.assertTrue(0 <= x0 and x1 <= pw and 0 <= y0 and y1 <= ph, (what, zone, s))
                        if not scale:
                            continue
                        zx0, zy0, zx1, zy1 = lay["zones"]["table"]
                        lines = warning_lines(lay, lang)
                        self.assertTrue(lines, what)
                        rows = [b for b in lay["boxes"] if b[0] == "table" and b not in lines]
                        lowest_row = min(b[1][1] for b in rows)
                        for _, (x0, y0, x1, y1), s in lines:                 # inside the zone, under the last row
                            self.assertTrue(zx0 - 0.5 <= x0 and x1 <= zx1 + 0.5 and zy0 - 0.5 <= y0 and y1 <= zy1 + 0.5,
                                            (what, s, (x0, y0, x1, y1), (zx0, zy0, zx1, zy1)))
                            self.assertLess(y1, lowest_row + 0.5, (what, s))
                        # read from the start side: en lines start at the margin, he lines end at it
                        if lang == "en":
                            self.assertAlmostEqual(min(b[1][0] for b in lines), EP.M, places=3)
                        else:
                            self.assertAlmostEqual(max(b[1][2] for b in lines), pw - EP.M, places=3)

    def test_wide_room_keeps_the_warnings_beside_the_table(self):
        """A4: the warnings stay at the end side, level with the table header (the layout before T-045)."""
        _, lay = render(opened_map, "en", "mm", landscape(A4))
        table = [b for b in lay["boxes"] if b[0] == "table"]
        lines = [b for b in table if "W4" in b[2] or "confirmed" in b[2]]
        self.assertTrue(lines)
        self.assertAlmostEqual(max(b[1][2] for b in lines), landscape(A4)[0] - EP.M, places=3)
        header_top = max(b[1][3] for b in table if b not in lines)
        self.assertGreater(max(b[1][3] for b in lines), header_top - 3)

    def test_wrap_refuses_a_width_without_room(self):
        d = EP._Doc.__new__(EP._Doc)
        for width in (0, -40):
            with self.assertRaisesRegex(ValueError, "no room"):
                EP._Doc.wrap(d, "a few words", "Helvetica", 7.5, width)
        self.assertEqual(EP._Doc.wrap(d, "abc", "Helvetica", 7.5, 1), ["a", "b", "c"])



class TestAppPaper(unittest.TestCase):
    """T-045 (Vera): the app prints only A4 or US Letter (landscape) – for every supported country, every language's
    home country and any unknown country – so the 420×297 pt test page can never reach a user."""

    def test_pdf_pagesize_is_a4_or_letter_only(self):
        from cloud.locale import COUNTRIES, ROWS, country_of_lang, pdf_pagesize
        allowed = {landscape(A4), landscape(LETTER)}
        asked = list(COUNTRIES) + [country_of_lang(x) for x in ("he", "en", "fr", "", None)] + ["XX", "", "il", "us"]
        for c in asked:
            with self.subTest(country=c):
                size = pdf_pagesize(c)
                self.assertIn(tuple(size), allowed)
                self.assertNotEqual(tuple(size), (420, 297))
        self.assertTrue({r["paper"] for r in ROWS.values()} <= {"a4", "letter"}, ROWS)
        self.assertEqual({tuple(pdf_pagesize(c)) for c in COUNTRIES}, allowed)    # both papers really in use

    def test_the_pdf_route_takes_its_paper_from_the_locale(self):
        """The only place the engine picks a page for a user's PDF is `pdf_pagesize` (no other pagesize= in cloud/)."""
        import re
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cloud")
        calls = []
        for name in os.listdir(root):
            if name.endswith(".py") and name != "elevation_pdf.py":
                with open(os.path.join(root, name), encoding="utf-8") as fh:
                    calls += [(name, m) for m in re.findall(r"pagesize=([^,)]+)", fh.read())]
        self.assertTrue(calls)
        for name, arg in calls:
            self.assertTrue(arg.strip().startswith("pdf_pagesize("), (name, arg))


if __name__ == "__main__":
    unittest.main()
