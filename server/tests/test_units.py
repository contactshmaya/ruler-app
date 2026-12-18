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

    def chain_texts(self, width):
        """The width chains of every scaled wall worked out here, independently of the drawing: segment → exact mm."""
        scales, _ = wall_scales(self.A, self.m["fronts"], "F1", width)
        out = {}
        for i, w in enumerate(self.A["walls"]):
            k = scales.get(i)
            if not k or not w["drawn"]:
                continue
            xs = sorted(set(round(v, 4) for b in w["boxes"].values() for v in (b[0], b[2])))
            out.update({(i, a, b): (b - a) * k for a, b in zip(xs, xs[1:])})
            out[(i, xs[0], xs[-1])] = (xs[-1] - xs[0]) * k                              # the overall chain
        return out

    def test_chains_to_a_sixteenth(self):
        """r2 (CTO C, Vera 3): every dimension chain is written to 1/16" – also where 1/8" would print another number."""
        chains = self.chain_texts(601.66)
        _, texts = self.render(width=601.66)
        want = {SZ.inches_text(mm) for mm in chains.values()}
        self.assertEqual(want - set(texts), set())                                   # every chain is drawn, to 1/16"
        odd = {SZ.inches_text(mm) for mm in chains.values() if SZ.inch_steps(mm) % 2}
        self.assertGreaterEqual(odd, {'15\xa011/16"', '23\xa07/16"', '23\xa011/16"'})  # odd sixteenths: 1/8 cannot say them
        eighths = {SZ.inches_text(mm, 8) for mm in chains.values()} - want
        self.assertTrue(eighths)                                                       # 1/8" would differ here …
        self.assertNotIn('23\xa01/2"', texts)                                          # … the 23 7/16" chain at 1/8"
        self.assertEqual(SZ.inches_text(595.79, 8), '23\xa01/2"')
        for t in [t for t in texts if INCH.match(t)]:                                  # no coarser rounding anywhere
            m = re.search(r"/(\d+)", t)
            self.assertTrue(m is None or int(m[1]) in (2, 4, 8, 16), t)

    def test_chain_numbers_directly(self):
        from cloud.elevation_pdf import _Doc
        d = _Doc(None, "en", "Helvetica", "Helvetica-Bold", {0: 1.0}, units="in")
        d.k = 1.0
        self.assertEqual(d.chain(601.66), '23\xa011/16"')                           # 1/8 would be 23 5/8"
        self.assertEqual(d.chain_total(2394.67), '94\xa01/4"')
        self.assertEqual(d.chain(200.94), '7\xa015/16"')
        self.assertIsNone(d.chain(0.5))                                                # under 1/32": nothing

    def test_typed_sizes_same_numbers_in_both_languages(self):
        """r2 (owner-eye 6): F1 typed 30" high orders 23 5/8" × 30"; the band heights and chains are the same on the
        English and the Hebrew sheet. r3: the height beside F1 is its typed 30" (as its label), see below."""
        ms = {"F1": (600.08, 762.0)}
        kw = dict(title="Synthetic", date_text="12/18/2026", scale={"front_id": "F1", "width_mm": 600.08}, units="in", measures=ms)
        _, en = render_pdf(self.A, self.m["fronts"], "en", **kw)
        _, he = render_pdf(self.A, self.m["fronts"], "he", font_path=FONT, **kw)
        self.assertIn('23\xa05/8" × 30"', en)
        self.assertIn('23\xa05/8" × 30"', he)
        self.assertEqual(sorted(t for t in en if INCH.match(t)), sorted(t for t in he if INCH.match(t)))

    def test_dimensions_match_the_labels(self):
        """r3 (owner-eye medium, Vera 4): the chain and height numbers next to a typed front are its typed size, as on its
        label; without typed sizes the sheet is as before; the overall chain is the sum of the numbers shown."""
        kw = dict(title="Synthetic", date_text="12/18/2026", scale={"front_id": "F1", "width_mm": 600.08}, units="in")
        _, plain = render_pdf(self.A, self.m["fronts"], "en", **kw)
        _, typed = render_pdf(self.A, self.m["fronts"], "en", measures={"F1": (615.95, 762.0)}, **kw)
        self.assertIn('24\xa01/4" × 30"', typed)                                      # the label: typed 24 1/4" × 30"
        nums = [t for t in typed if INCH.match(t)]
        self.assertIn('24\xa01/4"', nums)                                              # its width chain segment
        self.assertIn('30"', nums)                                                      # its height band
        self.assertNotIn('30"', [t for t in plain if INCH.match(t)])
        segs = self.chain_texts(600.08)
        photo_total = SZ.inches_text(max(segs.values()))
        f1 = min(segs.values(), key=lambda v: abs(v - 600.08))                          # F1's segment (the photo's)
        typed_total = SZ.inches_text(max(segs.values()) - f1 + 615.95)                   # the sum of the numbers shown
        self.assertIn(photo_total, plain)
        self.assertIn(typed_total, typed)
        self.assertNotIn(photo_total, typed)

    def test_order_sizes_black_and_photo_only_marked(self):
        """r3 (CTO, owner-eye low): an order size from the photo only carries ≈ (kept right after it in the texts); a
        typed one does not; the photo's size beside a typed front stays the small second line."""
        kw = dict(title="Synthetic", date_text="12/18/2026", scale={"front_id": "F1", "width_mm": 600.08}, units="in",
                  measures={"F1": (600.08, 762.0)})
        _, t = render_pdf(self.A, self.m["fronts"], "en", **kw)
        caps = [i for i, x in enumerate(t) if PAIR.match(x)]
        typed = t.index('23\xa05/8" × 30"')
        self.assertNotEqual(t[typed + 1], "≈")
        self.assertTrue(all(t[i + 1] == "≈" for i in caps if i != typed))
        self.assertEqual(sum(1 for i in caps if i != typed), 7)
        self.assertTrue(any(x.startswith("from photo ") for x in t))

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
