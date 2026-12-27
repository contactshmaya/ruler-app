"""T-132 B (points 4 + 5) and T-131 part 1: side panels and "paint, don't quote" fronts reach the renderer.

- A side panel (map type "panel", drawn in the editor or a hand map) is painted with the front colour: `engine_map`
  hands it to Yuval's engine as type "front", kind "panel" (the engine paints only type "front"; the agent's end panels
  were painted that way already). Before: type "panel" stayed the photo (render.py rows / geom front filters).
- D-288 still holds: a plinth never covers a panel - the overlap is drawn as the panel, as if the plinth started at the
  panel's bottom line (render.RULER_PLINTH_UNDER_PANELS, photo_base.plinth_under_fronts).
- A front out of the quote as "paint_only" ("can't be measured in this photo") is painted, still unpriced; plain
  quote false ("not our work", old maps) and 'not_replaced' stay unpainted. Before: `engine_map` dropped every
  quote-false front, so paint_only painted nothing on the real render path.
Bleed stays 0.00 %. Synthetic kitchen only, $0.
"""
import copy
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.providers import YuvalRenderEngine, engine_map, paints  # noqa: E402
from engine.qa import assert_no_bleed, exterior_bleed_pct  # noqa: E402
from engine.quads import quads  # noqa: E402
from tests import test_render_t091 as t091  # noqa: E402  (module import: its test classes do not run twice)
from tests.test_render_t129_plinth_recessed import OVER, PLINTH, TOUCH, box, with_plinth  # noqa: E402
from tests.test_yuval_render import H, W, inner, synthetic_map  # noqa: E402

COLOR = "#3B536B"


def by_id(m, fid):
    return next(f for f in m["fronts"] if f["id"] == fid)


def panel_map(rect=PLINTH):
    """B1 a side panel (type "panel") over a plinth; B4 out of the quote as paint-only."""
    m = with_plinth(synthetic_map(), rect=rect)
    by_id(m, "B1").update(type="panel", kind="panel")
    by_id(m, "B4")["not_quoted"] = "paint_only"
    return m


class TestEngineMap(unittest.TestCase):
    def test_panel_goes_in_as_a_kind_panel_front(self):
        em = {f["id"]: f for f in engine_map(panel_map())["fronts"]}
        self.assertEqual((em["B1"]["type"], em["B1"]["kind"]), ("front", "panel"))

    def test_paint_only_front_reaches_the_engine(self):
        em = {f["id"]: f for f in engine_map(panel_map())["fronts"]}
        self.assertIn("B4", em)
        self.assertNotIn("quote", em["B4"])               # the engine copy only; the saved map keeps its marks
        self.assertNotIn("not_quoted", em["B4"])

    def test_saved_map_is_not_changed(self):
        m = panel_map()
        before = copy.deepcopy(m)
        engine_map(m)
        self.assertEqual(m, before)

    def test_not_our_work_stays_out(self):
        m = synthetic_map()                                # B4 plain quote false (old maps)
        self.assertNotIn("B4", [f["id"] for f in engine_map(m)["fronts"]])
        by_id(m, "B4")["not_quoted"] = "not_replaced"
        self.assertNotIn("B4", [f["id"] for f in engine_map(m)["fronts"]])
        p = panel_map()
        by_id(p, "B1")["quote"] = False                    # a panel that is not our work: not painted
        self.assertNotIn("B1", [f["id"] for f in engine_map(p)["fronts"]])

    def test_glass_paint_only_still_left_to_the_glass_flag(self):
        m = synthetic_map()
        by_id(m, "U4").update(quote=False, not_quoted="paint_only")
        self.assertNotIn("U4", [f["id"] for f in engine_map(m)["fronts"]])

    def test_engine_map_agrees_with_paints(self):
        m = panel_map()
        by_id(m, "B2").update(quote=False)
        by_id(m, "B3").update(quote=False, not_quoted="not_replaced")
        sent = {f["id"] for f in engine_map(m)["fronts"] if f.get("type", "front") == "front"}
        want = {f["id"] for f in m["fronts"] if paints(f)}
        self.assertEqual(sent, want)


class TestRenderPanelsAndPaintOnly(unittest.TestCase):
    """One render with the plinth over the panel (PLINTH) and one with the plinth starting at the panel's bottom line
    (TOUCH): the panel and the paint-only front are painted, the overlap is drawn as the panel, bleed 0.00 %."""
    @classmethod
    def setUpClass(cls):
        cls.img = t091.TestGrainStablePerElement.noisy()
        eng = YuvalRenderEngine()
        cls.map = panel_map()
        cls.out, cls.mask, cls.info = eng.render(cls.img, cls.map, COLOR)
        cls.out0, cls.mask0, _ = eng.render(cls.img, panel_map(rect=TOUCH), COLOR)

    def test_zero_bleed(self):
        for out, mask in ((self.out, self.mask), (self.out0, self.mask0)):
            assert_no_bleed(self.img, out, mask)
            self.assertEqual(exterior_bleed_pct(self.img, out, mask), 0.0)

    def test_panel_is_painted(self):
        q = quads(self.map)
        m = inner(q["B1"], self.img.shape)
        diff = np.any(self.out != self.img, axis=2)
        self.assertTrue(self.mask[m].all())
        self.assertGreater(float(diff[m].mean()), 0.9)

    def test_paint_only_front_is_painted(self):
        q = quads(self.map)
        m = inner(q["B4"], self.img.shape)
        diff = np.any(self.out != self.img, axis=2)
        self.assertTrue(self.mask[m].all())
        self.assertGreater(float(diff[m].mean()), 0.9)

    def test_plinth_never_covers_the_panel(self):
        """B1's overlap with the plinth (away from its sides) is the panel's own render: pixel for pixel (within 1
        level) the render where the plinth starts at the panel's bottom line - no plinth paint, shade or line on it."""
        over = box(*OVER) & box(100, 0, 300, H)
        self.assertTrue(self.mask[over].all())
        d = np.abs(self.out.astype(int) - self.out0.astype(int)).max(2)
        self.assertEqual(int((d[over] > 1).sum()), 0, f"overlap px off the panel's own render: max {int(d[over].max())}")

    def test_plinth_still_painted_below(self):
        below = box(106, 540, 494, 570)
        self.assertTrue(self.mask[below].all())
        self.assertTrue(np.all(np.any(self.out[below] != self.img[below], axis=1)))


if __name__ == "__main__":
    unittest.main()
