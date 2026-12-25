"""T-093: one part's change must not move the other fronts (RULER-APP in our copies of Yuval's renderer:
`photo_base.RULER_PB_GRAIN_PER_FRONT`, `render.RULER_FLATTEN_OWN`). Yuval's photo_base measured the grain strength over
all fronts together and fitted one grain gain after the JPEG over all of them, so moving one door re-grained every
front (synthetic: up to 14 levels). Synthetic kitchen only, $0.
"""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.providers import YUVAL_AGENT, YuvalRenderEngine  # noqa: E402
from engine.qa import assert_no_bleed  # noqa: E402
from engine.quads import quads  # noqa: E402
from tests import test_render_t091 as T091  # noqa: E402
from tests.test_yuval_render import inner, synthetic_map  # noqa: E402

if YUVAL_AGENT not in sys.path:
    sys.path.insert(0, YUVAL_AGENT)
import photo_base as PB  # noqa: E402

OTHERS = ("U1", "U2", "B1", "B2", "B3")


class TestOtherFrontsStay(unittest.TestCase):
    """full app renders: moving U3 or adding a plinth leaves every other front within 1 level"""
    @classmethod
    def setUpClass(cls):
        cls.img = T091.TestGrainStablePerElement.noisy()
        cls.base = synthetic_map()
        eng = YuvalRenderEngine()
        cls.out0, cls.mask0, _ = eng.render(cls.img, cls.base, T091.COLOR)
        cls.out_mv, cls.mask_mv, _ = eng.render(cls.img, T091.door_moved(cls.base), T091.COLOR)
        cls.out_pl, cls.mask_pl, _ = eng.render(cls.img, T091.with_plinth(cls.base), T091.COLOR)
        cls.q = quads(cls.base)

    def _within_one(self, out):
        for fid in OTHERS:
            m = inner(self.q[fid], self.img.shape)
            d = np.abs(out[m].astype(int) - self.out0[m].astype(int)).max(axis=1)
            self.assertEqual(int((d > 1).sum()), 0, f"{fid}: {int((d > 1).sum())} px moved > 1 level (max {d.max()})")

    def test_moving_a_door_leaves_the_others(self):
        self._within_one(self.out_mv)

    def test_adding_a_plinth_leaves_the_fronts(self):
        self._within_one(self.out_pl)

    def test_zero_bleed(self):
        for out, mask in ((self.out0, self.mask0), (self.out_mv, self.mask_mv), (self.out_pl, self.mask_pl)):
            assert_no_bleed(self.img, out, mask)


class TestGrainFitPerFront(unittest.TestCase):
    """photo_base.grain_fit in process: front 1's grain gain does not depend on front 2's size"""
    @staticmethod
    def case(w2):
        rng = np.random.default_rng(3)
        H, W = 200, 400
        before = np.full((H, W, 3), 128, np.float32)
        before[:, :200] += rng.normal(0, 3.0, (H, 200, 1))
        before[:, 200:] += rng.normal(0, 1.0, (H, 200, 1))
        before = np.clip(before, 0, 255).astype(np.uint8)
        base = np.full((H, W, 3), 90, np.uint8)
        lbl = np.zeros((H, W), np.int32)
        lbl[10:190, 10:190] = 1
        lbl[10:190, 210:210 + w2] = 2
        w = lbl > 0
        glayer = rng.normal(0, 0.004, (H, W)).astype(np.float32)       # linear light, as photo_base makes it
        return base, before, glayer, w, lbl

    def fitted(self, w2):
        base, before, glayer, w, lbl = self.case(w2)
        out, _ = PB.grain_fit(base, before, glayer, w, lambda x: x, dict(PB.V3), lbl)
        return out[20:180, 20:180]

    def test_front1_unchanged_by_front2(self):
        self.assertTrue(np.array_equal(self.fitted(180), self.fitted(40)))

    def test_switch_off_is_yuvals(self):
        old = PB.RULER_PB_GRAIN_PER_FRONT
        PB.RULER_PB_GRAIN_PER_FRONT = False
        try:
            self.assertFalse(np.array_equal(self.fitted(180), self.fitted(40)))    # one gain for both: front 1 moves
        finally:
            PB.RULER_PB_GRAIN_PER_FRONT = old


if __name__ == "__main__":
    unittest.main()
