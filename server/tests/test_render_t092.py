"""T-092: a plinth's top line a few px up into the door above (own_075418 N2) must not take the door's lit bottom rows
into its light (RULER-APP `render.RULER_PLINTH_TOP_BAND`). Yuval's: the door rows inside the plinth outline were
sampled and blurred into the plinth's top rows, a 2-3 px light band under the joint. Synthetic kitchen only, $0.
"""
import copy
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.providers import YUVAL_AGENT, YuvalRenderEngine  # noqa: E402
from engine.qa import assert_no_bleed  # noqa: E402
from tests import test_render_t091 as T091  # noqa: E402
from tests.test_yuval_render import H, W, synthetic_map  # noqa: E402

if YUVAL_AGENT not in sys.path:
    sys.path.insert(0, YUVAL_AGENT)
import render as R  # noqa: E402

COLOR = "#3B536B"
DOOR_BOTTOM = 530                                               # the synthetic base run's bottom line
X0, X1, Y1 = 100, 700, 575


def photo():
    """the synthetic kitchen with a dark plinth under the base run (the door above stays light)"""
    img = T091.TestGrainStablePerElement.noisy().copy()
    img[DOOR_BOTTOM:Y1, X0:X1] = np.clip(np.random.default_rng(1).normal(45, 3, (Y1 - DOOR_BOTTOM, X1 - X0, 3)), 0, 255)
    return img


def plinth_map(top, mode="black"):
    m = copy.deepcopy(synthetic_map())
    m["lines"].update({"KT": [[0, top], [W, top]], "KB": [[0, Y1], [W, Y1]],
                       "KL": [[X0, 0], [X0, H]], "KR": [[X1, 0], [X1, H]]})
    m["fronts"].append({"id": "K1", "type": "plinth", "kind": "plinth", "plinth": mode, "sides": ["KT", "KR", "KB", "KL"]})
    return m


def plinth_E(img, m):
    R._CACHE.clear()
    prep = R._prepared(img, T091._spec(m), "slab")
    xr = (prep["base"] if "base" in prep else prep).get("xrecs") or []
    x = next(r for r in xr if r["id"] == "K1")
    x0, y0, _, _ = x["win"]
    return x["E"], x0, y0


def top_ratio(img, m):
    """the plinth's light just under the door (3 rows) / its light further down"""
    E, x0, y0 = plinth_E(img, m)
    cols = slice(X0 + 20 - x0, X1 - 20 - x0)
    top = float(np.mean(E[DOOR_BOTTOM - y0:DOOR_BOTTOM + 3 - y0, cols]))
    low = float(np.mean(E[DOOR_BOTTOM + 15 - y0:DOOR_BOTTOM + 35 - y0, cols]))
    return top / low


class TestPlinthTopBand(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.img = photo()

    def test_top_into_the_door_gives_no_light_band(self):
        # the plinth's top line 3 px up into the light door: its top rows stay as dark as the plinth below
        self.assertLess(top_ratio(self.img, plinth_map(DOOR_BOTTOM - 3)), 1.15)

    def test_switch_off_is_yuvals(self):
        old = R.RULER_PLINTH_TOP_BAND
        R.RULER_PLINTH_TOP_BAND = False
        try:
            self.assertGreater(top_ratio(self.img, plinth_map(DOOR_BOTTOM - 3)), 1.3)
        finally:
            R.RULER_PLINTH_TOP_BAND = old
            R._CACHE.clear()

    def test_top_on_the_door_unchanged(self):
        # a plinth whose top meets the door has no bright rows: the switch changes nothing
        m = plinth_map(DOOR_BOTTOM)
        on, _, _ = plinth_E(self.img, m)
        old = R.RULER_PLINTH_TOP_BAND
        R.RULER_PLINTH_TOP_BAND = False
        try:
            off, _, _ = plinth_E(self.img, m)
        finally:
            R.RULER_PLINTH_TOP_BAND = old
            R._CACHE.clear()
        self.assertTrue(np.array_equal(on, off))

    def test_full_render_paints_the_plinth_no_bleed(self):
        out, mask, _ = YuvalRenderEngine().render(self.img, plinth_map(DOOR_BOTTOM - 3), COLOR)
        assert_no_bleed(self.img, out, mask)
        rows = out[DOOR_BOTTOM + 10:Y1 - 10, X0 + 20:X1 - 20].astype(int)
        self.assertLess(float(rows.mean()), 40.0)                        # painted black (#202020 in its light)

if __name__ == "__main__":
    unittest.main()
