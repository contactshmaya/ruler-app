"""T-020 (D-161): US quotes in inches. The engine's inch formatter gives the app's text (shared cases in
schema/rules.cases.json "units", also run by web/src/core/units.test.ts), and the ordering sheet of a US quote is in
inches – every front to 1/16", chains to 1/8", no snapping (CTO 12-18), still an estimate; mm sheets are unchanged.
Synthetic kitchen only, $0."""
import json
import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import sizes as SZ  # noqa: E402
from cloud.elevation import analyse_map  # noqa: E402
from cloud.elevation_pdf import order_sizes, render_pdf, visual, wall_scales  # noqa: E402
from cloud.locale import locale_for  # noqa: E402
from tests.test_elevation_pdf import FONT, MM, kitchen_map  # noqa: E402

CASES = json.loads((Path(__file__).resolve().parents[2] / "schema" / "rules.cases.json").read_text(encoding="utf-8"))["units"]
INCH = re.compile(r'^(\d+(\xa0\d+/\d+)?|\d+/\d+)"$')
PAIR = re.compile(r'^(\d+(\xa0\d+/\d+)?|\d+/\d+)" × (\d+(\xa0\d+/\d+)?|\d+/\d+)"$')


class TestInchText(unittest.TestCase):
    def test_shared_cases(self):
        for c in CASES["format"]:
            # the app writes ″ (U+2033); the PDF an ASCII " (its font has no U+2033)
            self.assertEqual(SZ.inches_text(c["mm"], c["step"]), c["text"].replace("″", '"'), c)
            self.assertEqual(SZ.inches_text(c["mm"], c["step"], "″"), c["text"], c)

    def test_every_sixteenth_reduced(self):
        for n in range(1, 16 * 100):
            t = SZ.inches_text(n / 16 * 25.4)
            self.assertTrue(INCH.match(t), t)
            self.assertIsNone(re.search(r"\b(2|4|6|8|10|12|14)/16\b|\b(2|4|6)/8\b|\b2/4\b", t), t)
            self.assertEqual(SZ.inch_steps(n / 16 * 25.4), n)

    def test_units_follow_the_country(self):
        self.assertEqual(locale_for("US")["units"], "in")
        self.assertEqual(locale_for("IL")["units"], "mm")


class TestInchSheet(unittest.TestCase):
    def setUp(self):
        self.m, self.w, self.h = kitchen_map()
        self.A = analyse_map(self.m, self.w, self.h)

    def render(self, lang="en", units="in", width=600.08):
        return render_pdf(self.A, self.m["fronts"], lang, title="Synthetic", date_text="12/18/2026",
                          font_path=FONT if lang == "he" else None, scale={"front_id": "F1", "width_mm": width}, units=units)

    def test_no_snapping_and_sizes_to_a_sixteenth(self):
        scales, _ = wall_scales(self.A, self.m["fronts"], "F1", 600.08)
        fr = {f["id"]: f for f in self.m["fronts"]}
        inch = order_sizes(self.A, fr, scales, "F1", "in")
        self.assertTrue(all(o[:2] == o[2:] for o in inch.values()))                   # order size = the measured estimate
        metric = order_sizes(self.A, fr, scales, "F1")
        self.assertTrue(any(o[:2] != o[2:] for o in metric.values()))                 # IL: snapping unchanged
        _, texts = self.render()
        caps = [t for t in texts if PAIR.match(t)]
        self.assertEqual(len(caps), 8)
        self.assertEqual(sorted(caps), sorted(f"{SZ.inches_text(o[0])} × {SZ.inches_text(o[1])}" for o in inch.values()))
        self.assertEqual(texts[texts.index("W1") + 1].split(" × ")[0], '23\xa05/8"')  # the typed width, as typed
        self.assertFalse([t for t in texts if t.startswith("measured ")])             # one size per front (no snap)
        self.assertFalse([t for t in texts if MM.search(t)], texts)
        self.assertIn('Measured front W1 = 23\xa05/8"', texts)
        self.assertTrue(any("estimates" in t for t in texts))

    def test_chains_to_an_eighth_heights_to_a_sixteenth(self):
        _, texts = self.render()
        nums = [t for t in texts if INCH.match(t)]
        self.assertTrue(nums)
        for t in nums:                                                               # chains: 1/8 at most
            m = re.search(r"/(\d+)", t)
            self.assertTrue(m is None or int(m[1]) in (2, 4, 8, 16), t)

    def test_hebrew_sheet_keeps_each_size_whole(self):
        _, texts = self.render("he")
        self.assertFalse([t for t in texts if MM.search(t)], texts)
        item = visual("חזית נמדדת W1: Z").replace("Z", '23\xa05/8"')                 # the size put in after the bidi
        self.assertIn(item, texts)
        self.assertTrue([t for t in texts if PAIR.match(t)])                          # sizes drawn as they are (LTR)

    def test_metric_sheet_unchanged(self):
        _, a = self.render(units="mm", width=600)
        _, b = render_pdf(self.A, self.m["fronts"], "en", title="Synthetic", date_text="12/18/2026",
                          scale={"front_id": "F1", "width_mm": 600})
        self.assertEqual(a, b)
        self.assertTrue(any(MM.search(t) for t in a))
        self.assertFalse([t for t in a if '"' in t])


if __name__ == "__main__":
    unittest.main()
