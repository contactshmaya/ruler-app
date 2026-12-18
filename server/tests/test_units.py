"""T-020 (D-161): US quotes in inches. The engine's inch formatter gives the app's text (shared cases in
schema/rules.cases.json "units", also run by web/src/core/units.test.ts), and the ordering sheet of a US quote is in
inches – every front and every chain to 1/16" (r2), no snapping (CTO 12-18), still an estimate. Chains on both sheets:
the overall is the true length rounded once, the segments add up to it, every segment printed (r4, r5).
Synthetic kitchen only, $0."""
import json
import math
import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import sizes as SZ  # noqa: E402
from cloud.elevation import analyse_map  # noqa: E402
from cloud.elevation_pdf import _Doc, height_marks, largest_remainder, order_sizes, render_pdf, visual, wall_scales, width_marks  # noqa: E402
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
        d = _Doc(None, "en", "Helvetica", "Helvetica-Bold", {0: 1.0}, units="in")
        self.assertEqual(d.steps_text(SZ.inch_steps(601.66)), '23\xa011/16"')      # 1/8 would be 23 5/8"
        self.assertEqual(d.steps_text(SZ.inch_steps(2394.67), total=True), '94\xa01/4"')
        self.assertEqual(d.steps_text(SZ.inch_steps(200.94)), '7\xa015/16"')
        self.assertIsNone(d.steps_text(0))                                             # nothing to cut: no number
        m = _Doc(None, "en", "Helvetica", "Helvetica-Bold", {0: 1.0}, units="mm")
        self.assertEqual((m.steps_text(603), m.steps_text(1803, total=True)), ("603", "1803 mm"))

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

    def sheet_chain(self, units, width, measures=None):
        """The kitchen's wall 0 chain as the sheet draws it (the same functions), plus the true segment values."""
        scales, _ = wall_scales(self.A, self.m["fronts"], "F1", width)
        fr = {f["id"]: f for f in self.m["fronts"]}
        d = _Doc(None, "en", "Helvetica", "Helvetica-Bold", scales, units=units)
        d.k = scales[0]
        d.order = order_sizes(self.A, fr, scales, "F1", units, measures)
        d.typed = {k for k in (measures or {}) if k in d.order}
        w = self.A["walls"][0]
        xs = sorted(set(round(v, 4) for b in w["boxes"].values() for v in (b[0], b[2])))
        return d, w, xs, [(b - a) * d.k for a, b in zip(xs, xs[1:])]

    def test_chain_adds_up_and_the_overall_does_not_drift(self):
        """r4 (CTO, Vera 1): the printed segments add up exactly to the printed overall; the overall is the true length
        rounded once (1/16" or 1 mm); no segment is more than one step off its own rounding. Both units, and Vera's
        case (a typed width that made the old overall 94 11/16" against segments of 94 5/8")."""
        for units, width, ms in (("in", 600.08, None), ("in", 600.08, {"F1": (615.95, 762.0)}), ("mm", 600, None),
                                 ("mm", 601.3, {"F1": (603.0, 700.0)}), ("in", 601.66, None)):
            d, w, xs, true = self.sheet_chain(units, width, ms)
            segs, total, _ = width_marks(d, w, xs)
            step = d.step_mm
            near = lambda v: int(math.floor(SZ._exact(v / step) + 0.5))
            parsed = [self.steps(t, units) for _, _, t, _ in segs]
            self.assertEqual(sum(parsed), self.steps(total, units), (units, ms, segs, total))       # adds up as printed
            self.assertEqual(self.steps(total, units), near(sum(true)), (units, ms))                # the true length
            for n, v in zip(parsed, true):
                self.assertLessEqual(abs(n - near(v)), 1)                                          # one step at most
            _, texts = render_pdf(self.A, self.m["fronts"], "en", title="S", date_text="d",
                                  scale={"front_id": "F1", "width_mm": width}, units=units, measures=ms)
            self.assertIn(total, texts)
            for _, _, t, _ in segs:
                self.assertIn(t, texts)
        # the old way would not have added up here: segments each rounded on their own
        d, w, xs, true = self.sheet_chain("mm", 600, None)
        self.assertNotEqual(sum(5 * round(v / 5) for v in true), round(sum(true)))

    @staticmethod
    def steps(text, units):
        """A printed chain number back in steps (1/16" or mm)."""
        t = text.replace('"', "")
        if units == "mm":
            return int(re.sub(r"\D", "", t))                                         # "2495 mm" (or its Hebrew)
        whole, _, frac = t.partition("\xa0")
        if "/" in whole:
            whole, frac = "0", whole
        n = int(whole) * 16
        if frac:
            a, b = frac.split("/")
            n += int(a) * 16 // int(b)
        return n

    def test_largest_remainder(self):
        import random
        rnd = random.Random(7)
        for step in (1.0, SZ.MM_PER_IN / 16):
            for _ in range(300):
                vals = [rnd.uniform(50, 1200) for _ in range(rnd.randint(1, 8))]
                parts, total = largest_remainder(vals, step)
                near = lambda v: int(math.floor(SZ._exact(v / step) + 0.5))
                self.assertEqual(sum(parts), total)
                self.assertEqual(total, near(sum(vals)))
                self.assertTrue(all(abs(p - near(v)) <= 1 for p, v in zip(parts, vals)))
        parts, total = largest_remainder([600.4, 600.4, 600.4, 600.4], 1.0, fixed={0: 600})   # 2401.6 → 2402
        self.assertEqual((parts, total), ([600, 601, 601, 600], 2402))                   # r6: a labelled part never moves
        parts, total = largest_remainder([600.4, 600.4], 1.0, fixed={0: 600, 1: 600})   # r6: all labelled
        self.assertEqual((parts, total), ([600, 600], 1200))                             # the overall = the labels' sum

    def test_narrow_fillers_are_printed_and_add_up(self):
        """r5 (CTO, Vera 1): no segment number is hidden – two 30 px fillers between doors are too narrow for their
        numbers, so they are printed outside the chain with a leader; every segment's number is on the sheet, the
        printed segments add up to the printed overall, and no number overlaps another."""
        H = lambda y: [[0, y], [1800, y]]
        V = lambda x: [[x, 0], [x, 1200]]
        xs = [100, 480, 510, 890, 1270, 1300, 1680]
        m = {"lines": {"T0": H(100), "T1": H(800), **{f"X{i}": V(x) for i, x in enumerate(xs)}},
             "fronts": [{"id": f"F{i}", "type": "front", "kind": "panel" if i in (1, 4) else "door",
                         "sides": ["T0", f"X{i + 1}", "T1", f"X{i}"]} for i in range(6)]}
        A = analyse_map(m, 1800, 1200)
        for units in ("in", "mm"):
            for lang in ("en", "he"):
                lay = {}
                _, texts = render_pdf(A, m["fronts"], lang, title="S", date_text="d", units=units, layout=lay,
                                      font_path=FONT if lang == "he" else None, scale={"front_id": "F0", "width_mm": 600})
                scales, _ = wall_scales(A, m["fronts"], "F0", 600)
                d = _Doc(None, lang, "Helvetica", "Helvetica-Bold", scales, units=units)
                d.k, d.order, d.typed = scales[0], order_sizes(A, {f["id"]: f for f in m["fronts"]}, scales, "F0", units), set()
                w = A["walls"][0]
                cx = sorted(set(round(v, 4) for b in w["boxes"].values() for v in (b[0], b[2])))
                segs, total, _ = width_marks(d, w, cx)
                self.assertEqual(len(segs), 6)
                narrow = [t for a, b, t, _ in segs if b - a < 0.05]
                self.assertEqual(len(narrow), 2, segs)
                chain = [b for b in lay["boxes"] if b[2] in {t for *_, t, _ in segs}]
                for _, _, t, _ in segs:                                              # every number printed
                    self.assertIn(t, texts, (units, lang))
                self.assertIn(total, texts)
                self.assertEqual(sum(self.steps(t, units) for *_, t, _ in segs), self.steps(total, units))
                # the numbers on the chain and the outside ones never overlap
                for i, (_, r1, t1) in enumerate(chain):
                    for _, r2, t2 in chain[i + 1:]:
                        self.assertFalse(r1[0] < r2[2] and r2[0] < r1[2] and r1[1] < r2[3] and r2[1] < r1[3], (t1, t2, units, lang))

    def test_many_fillers_side_by_side_never_overlap(self):
        """r6 (Vera 2/3): five narrow fillers side by side on a small wall – every outside number is printed, none
        overlaps another number or the drawing's own text (a 4th level or more, small type)."""
        H = lambda y: [[0, y], [1800, y]]
        V = lambda x: [[x, 0], [x, 1200]]
        xs = [100, 480, 510, 540, 570, 600, 630, 1010]
        m = {"lines": {"T0": H(100), "T1": H(800), **{f"X{i}": V(x) for i, x in enumerate(xs)}},
             "fronts": [{"id": f"F{i}", "type": "front", "kind": "panel" if 1 <= i <= 5 else "door",
                         "sides": ["T0", f"X{i + 1}", "T1", f"X{i}"]} for i in range(7)]}
        A = analyse_map(m, 1800, 1200)
        for units in ("in", "mm"):
            for lang in ("en", "he"):
                for size in (None, (420, 298)):                                   # A4, and A6 (a small wall)
                    lay = {}
                    _, texts = render_pdf(A, m["fronts"], lang, title="S", date_text="d", units=units, layout=lay,
                                          font_path=FONT if lang == "he" else None, pagesize=size,
                                          scale={"front_id": "F0", "width_mm": 600})
                    # each filler's outside number (47 mm = 1 7/8") against every text on the page (the caps of narrow
                    # fronts may touch each other – a known older issue, not the chain's)
                    rects = [(r, s in ("47", '1\xa07/8"')) for _, r, s in lay["boxes"]]
                    self.assertEqual(sum(n for _, n in rects), 5)
                    for i, (r1, n1) in enumerate(rects):
                        for r2, n2 in rects[i + 1:]:
                            if not (n1 or n2):
                                continue
                            hit = r1[0] < r2[2] - 0.3 and r2[0] < r1[2] - 0.3 and r1[1] < r2[3] - 0.3 and r2[1] < r1[3] - 0.3
                            self.assertFalse(hit, (units, lang, size, lay["boxes"][i], r2))

    def test_no_part_below_zero(self):
        """r5 (Vera 2): a tiny photo segment next to typed ones never goes to -1; the step goes to the next in line."""
        # labelled 600 + 600, two tiny photo pieces of 0.1: true 1199.4 → 1199, but the pieces are already 0 – before r5
        # one went to -1; r6 (chain = label): the labels never move either, so the overall is what the chain adds up to
        parts, total = largest_remainder([599.6, 599.6, 0.1, 0.1], 1.0, {0: 600, 1: 600})
        self.assertEqual((parts, total), ([600, 600, 0, 0], 1200))
        # a tiny piece that rounds to 1 can still give its step
        parts, total = largest_remainder([599.6, 599.6, 0.6, 0.2], 1.0, {0: 600, 1: 600})   # 600+600+1+0 vs 1200.0
        self.assertEqual((parts, total), ([600, 600, 0, 0], 1200))
        for step in (1.0, SZ.MM_PER_IN / 16):                                           # never negative, always adds up
            for tiny in (0.0, 0.1, 0.3, 0.49):
                parts, total = largest_remainder([599.6 * step, 599.6 * step, tiny * step, tiny * step], step, {0: 600, 1: 600})
                self.assertEqual(sum(parts), total)
                self.assertTrue(all(p >= 0 for p in parts), parts)

    def fake(self, boxes, typed=None, order=None, units="in"):
        d = _Doc(None, "en", "Helvetica", "Helvetica-Bold", {0: 1000.0}, units=units)
        d.k = 1000.0
        d.order = {k: (order or {}).get(k, ((b[2] - b[0]) * 1000, (b[3] - b[1]) * 1000, (b[2] - b[0]) * 1000, (b[3] - b[1]) * 1000))
                   for k, b in boxes.items()}
        d.typed = set(typed or ())
        w = {"boxes": boxes}
        xs = sorted(set(round(v, 4) for b in boxes.values() for v in (b[0], b[2])))
        return d, w, xs

    def test_typed_segment_only_when_one_front_on_exactly_it(self):
        """r4 (Vera 2–3): a chain segment shows a typed width only when exactly one front covers it and spans exactly it;
        otherwise it stays the photo's and is marked ≈."""
        typed = {"A": (520.0, 1000.0, 500.0, 1000.0)}
        d, w, xs = self.fake({"A": [0, 0, .5, 1], "B": [.5, 0, 1, 1]}, {"A"}, typed)
        segs, total, approx = width_marks(d, w, xs)
        self.assertEqual([(t, ap) for *_, t, ap in segs], [(SZ.inches_text(520), False), (SZ.inches_text(500), True)])
        self.assertTrue(approx)                                                       # the overall mixes photo and typed
        # a typed front spanning two segments
        d, w, xs = self.fake({"A": [0, 0, 1, .5], "B": [0, .5, .5, 1], "C": [.5, .5, 1, 1]}, {"A"}, {"A": (1040.0, 500.0, 1000.0, 500.0)})
        segs, _, _ = width_marks(d, w, xs)
        self.assertEqual([(t, ap) for *_, t, ap in segs], [(SZ.inches_text(500), True)] * 2)
        # two fronts on one segment (a wall door above a base door), one of them typed
        d, w, xs = self.fake({"A": [0, 0, .5, .5], "B": [0, .5, .5, 1]}, {"A"}, {"A": (520.0, 500.0, 500.0, 500.0)})
        segs, _, _ = width_marks(d, w, xs)
        self.assertEqual([(t, ap) for *_, t, ap in segs], [(SZ.inches_text(500), True)])
        # no typed front on the wall: as before, no ≈
        d, w, xs = self.fake({"A": [0, 0, .5, 1], "B": [.5, 0, 1, 1]})
        self.assertEqual([ap for *_, ap in width_marks(d, w, xs)[0]], [False, False])

    def test_chain_equals_label_with_free_segments(self):
        """r6 (CTO, binding: chain = label) (a): a segment printed on a front's own label carries exactly the label's
        number; the gaps take the rounding, so the segments add up to the overall = the true sum rounded once. Both units."""
        # two fronts whose labels (snapped / typed order widths) differ from the photo, a gap between them, a wall end
        boxes = {"A": [0, 0, .4537, 1], "B": [.4837, 0, .9411, 1]}
        xs_true = [0, .4537, .4837, .9411, 1.0]
        for units in ("mm", "in"):
            for typed in ((), ("A",)):
                order = {"A": (450.0, 1000.0, 453.7, 1000.0), "B": (460.0, 1000.0, 457.4, 1000.0)}
                d, w, _ = self.fake(boxes, typed, order, units)
                segs, total, approx = width_marks(d, w, xs_true)
                step = d.step_mm
                near = lambda v: int(math.floor(SZ._exact(v / step) + 0.5))
                n = [self.steps(t, units) for _, _, t, _ in segs]
                self.assertEqual(segs[0][2], d.size(450.0) if units == "in" else "450")       # = A's label
                self.assertEqual(segs[2][2], d.size(460.0) if units == "in" else "460")       # = B's label
                true = [450.0 if typed else 453.7, 30.0, 457.4, 58.9]
                self.assertEqual(self.steps(total, units), near(sum(true)), (units, typed))   # the true sum, once
                self.assertEqual(sum(n), self.steps(total, units), (units, typed, segs, total))  # adds up
                self.assertEqual(approx, bool(typed))                                         # ≈ only with typed sizes

    def test_chain_equals_label_all_labelled(self):
        """r6 (CTO, binding: chain = label) (b): every segment is on a front's label – the overall is the sum of the labels,
        ≈ kept when a size is from the photo. The IL case from the owner's shot: a 30 px filler between 600 mm doors,
        label 47 (the chain said 48 before r6) – the chain now says 47 and the overall 2494 mm (labels' sum)."""
        H = lambda y: [[0, y], [1800, y]]
        V = lambda x: [[x, 0], [x, 1200]]
        xs = [100, 480, 510, 890, 1270, 1300, 1680]
        m = {"lines": {"T0": H(100), "T1": H(800), **{f"X{i}": V(x) for i, x in enumerate(xs)}},
             "fronts": [{"id": f"F{i}", "type": "front", "kind": "panel" if i in (1, 4) else "door",
                         "sides": ["T0", f"X{i + 1}", "T1", f"X{i}"]} for i in range(6)]}
        A = analyse_map(m, 1800, 1200)
        fr = {f["id"]: f for f in m["fronts"]}
        scales, _ = wall_scales(A, m["fronts"], "F0", 600)
        w = A["walls"][0]
        cx = sorted(set(round(v, 4) for b in w["boxes"].values() for v in (b[0], b[2])))
        for units in ("mm", "in"):
            for ms in (None, {"F0": (600.0, 1105.0)}):
                d = _Doc(None, "en", "Helvetica", "Helvetica-Bold", scales, units=units)
                d.k, d.order, d.typed = scales[0], order_sizes(A, fr, scales, "F0", units, ms), set(ms or ())
                segs, total, approx = width_marks(d, w, cx)
                labels = [d.size(d.order[f"F{i}"][0]) for i in range(6)]
                if units == "mm":
                    labels = [t.replace('"', "") for t in labels]
                self.assertEqual([t for *_, t, _ in segs], labels, (units, ms))                  # chain = label
                self.assertEqual(self.steps(total, units), sum(self.steps(t, units) for t in labels))
                self.assertEqual(approx, bool(ms))                                               # ≈: photo sizes beside a typed one
                if units == "mm":
                    self.assertEqual([t for *_, t, _ in segs][1], "47")                          # the owner's filler: 47, not 48
                    self.assertEqual(total, "2494 mm")                                           # the labels' sum (true 2494.7)
                _, texts = render_pdf(A, m["fronts"], "en", title="S", date_text="d", units=units, measures=ms,
                                      scale={"front_id": "F0", "width_mm": 600})
                self.assertIn(total, texts)

    def test_row_with_different_heights_gets_no_height(self):
        """r4 (owner-eye R3-4, CTO): a row whose fronts show different heights gets no single height number; a row that
        agrees keeps it; the gap between rows keeps its height."""
        boxes = {"A": [0, 0, .5, .4], "B": [.5, 0, 1, .4], "C": [0, .6, 1, 1]}
        d, w, _ = self.fake(boxes, {"A"}, {"A": (500.0, 762.0, 500.0, 400.0)})
        marks = height_marks(d, w)
        self.assertEqual(marks[0][2], None)                                           # 30" typed vs photo 15 3/4"
        self.assertEqual(marks[1][2], SZ.inches_text(200))                            # the gap
        self.assertEqual(marks[2][2], SZ.inches_text(400))                            # C alone
        d, w, _ = self.fake(boxes)
        self.assertEqual(height_marks(d, w)[0][2:], (SZ.inches_text(400), False))     # all agree: as before
        _, texts = render_pdf(self.A, self.m["fronts"], "en", title="S", date_text="d", units="in",
                              scale={"front_id": "F1", "width_mm": 600.08}, measures={"F1": (600.08, 762.0)})
        self.assertNotIn('30"', [t for t in texts if INCH.match(t)])                 # the kitchen's wall row: no 30" claim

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
