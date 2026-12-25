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
import real_look as RL  # noqa: E402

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


class TestAddGrainPerFront(unittest.TestCase):
    """real_look.add_grain (the v8 path) in process: front 1's grain does not depend on front 2's size"""
    @staticmethod
    def grained(w2):
        rng = np.random.default_rng(5)
        H, W = 300, 600
        ref = np.clip(128 + rng.normal(0, 3.0, (H, W, 1)).repeat(3, 2), 0, 255).astype(np.uint8)
        out = ref.copy()
        lbl = np.zeros((H, W), np.int32)
        lbl[60:240, 60:240] = 1
        lbl[60:240, 260:260 + w2] = 2
        m = lbl > 0
        out[m] = 90                                                   # the new fronts: flat, no grain yet
        res, _ = RL.add_grain(out, ref, m, dict(RL.R10), 11, None, lbl)
        return res[70:230, 70:230]

    def test_front1_unchanged_by_front2(self):
        self.assertTrue(np.array_equal(self.grained(300), self.grained(60)))

    def test_switch_off_is_yuvals(self):
        old = RL.RULER_LOOK_GRAIN_PER_FRONT
        RL.RULER_LOOK_GRAIN_PER_FRONT = False
        try:
            self.assertFalse(np.array_equal(self.grained(300), self.grained(60)))   # one ring, one amplitude
        finally:
            RL.RULER_LOOK_GRAIN_PER_FRONT = old


class TestGrainFloor(unittest.TestCase):
    """photo_base: a front whose photo is almost noise-free, beside grainy ones, still gets >= ~half the page grain"""
    @staticmethod
    def front1_grain():
        rng = np.random.default_rng(9)
        H, W = 300, 600
        before = np.clip(128 + rng.normal(0, 6.0, (H, W, 1)).repeat(3, 2), 0, 255).astype(np.float32)
        before[100:200, 100:200] = 128 + rng.normal(0, 0.3, (100, 100, 1))    # the lit, calm front
        before = np.clip(before, 0, 255).astype(np.uint8)
        lbl = np.zeros((H, W), np.int32)
        lbl[100:200, 100:200] = 1
        lbl[50:250, 300:550] = 2
        w = lbl > 0
        base = np.full((H, W, 3), 90, np.uint8)
        glayer = rng.normal(0, 0.004, (H, W)).astype(np.float32)
        out, _ = PB.grain_fit(base, before, glayer, w, lambda x: x, dict(PB.V3), lbl)
        g = out[110:190, 110:190, 1].astype(np.float32)
        return float((g - g.mean()).std())

    def test_floor_half_the_page(self):
        self.assertGreater(self.front1_grain(), 0.35 * 6.0)            # ~x0.5 of the page (measured 0.42)

    def test_without_floor_glassy(self):
        old = PB.PB_GRAIN_FLOOR
        PB.PB_GRAIN_FLOOR = 0.0
        try:
            self.assertLess(self.front1_grain(), 0.2 * 6.0)              # its own photo: glassy (0.12)
        finally:
            PB.PB_GRAIN_FLOOR = old


class TestGrainCap(unittest.TestCase):
    """photo_base: a front whose old door was very noisy, beside calm ones, gets at most ~1.5x the page grain; a faint
    grain layer is not blown up past PB_GAIN_CAP"""
    @staticmethod
    def run_fit(f1_sigma=4.0, f1_layer=0.004):
        rng = np.random.default_rng(13)
        H, W = 300, 600
        before = np.clip(128 + rng.normal(0, 4.0, (H, W, 1)).repeat(3, 2), 0, 255).astype(np.float32)
        before[100:200, 100:200] = 128 + rng.normal(0, f1_sigma, (100, 100, 1))
        before = np.clip(before, 0, 255).astype(np.uint8)
        lbl = np.zeros((H, W), np.int32)
        lbl[100:200, 100:200] = 1
        lbl[50:250, 300:550] = 2
        w = lbl > 0
        base = np.full((H, W, 3), 90, np.uint8)
        glayer = rng.normal(0, 0.004, (H, W)).astype(np.float32)
        glayer[100:200, 100:200] *= f1_layer / 0.004
        out, _ = PB.grain_fit(base, before, glayer, w, lambda x: x, dict(PB.V3), lbl)
        g = out[110:190, 110:190, 1].astype(np.float32)
        return float((g - g.mean()).std())

    def _off(self, name, value):
        old = getattr(PB, name)
        setattr(PB, name, value)
        try:
            return self.run_fit(*self.args)
        finally:
            setattr(PB, name, old)

    def test_noisy_front_capped(self):
        self.args = (20.0, 0.004)                                      # the old door: 5x the page's noise
        self.assertLess(self.run_fit(*self.args), 1.7 * 4.0)
        old = PB.PB_GAIN_CAP
        PB.PB_GAIN_CAP = 8.0                                           # Yuval's gain limit: the strength cap alone
        try:
            self.assertLess(self.run_fit(*self.args), 1.7 * 4.0)
            self.assertGreater(self._off("PB_GRAIN_CAP", 99.0), 2.5 * 4.0)   # without it: its own 20 (14.9)
        finally:
            PB.PB_GAIN_CAP = old

    def test_faint_layer_gain_capped(self):
        self.args = (4.0, 0.0003)                                      # a grain layer the fit would need x13 on
        self.assertLess(self.run_fit(*self.args), 0.5)                    # 0.23
        self.assertGreater(self._off("PB_GAIN_CAP", 8.0), 0.8)          # Yuval's limit 8: x4.6 (1.06)


if __name__ == "__main__":
    unittest.main()
