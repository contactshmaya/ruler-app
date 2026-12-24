"""T-091: the grain is stable per element (RULER-APP in our copy of Yuval's renderer, `render.RULER_GRAIN_PER_ELEMENT`).
Yuval's renderer seeded the grain from the photo + the WHOLE map (then + the element's index), so adding a plinth or
moving one door re-rolled the grain on every other front (web010: p95 4 levels on all fronts, mean ~0). Now each
element's grain comes from the photo + its own id + its own geometry. Synthetic kitchen only, $0.
"""
import copy
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.providers import YuvalRenderEngine  # noqa: E402
from engine.qa import assert_no_bleed  # noqa: E402
from engine.quads import quads  # noqa: E402
from tests.test_cloud_api import synthetic_kitchen  # noqa: E402
from tests.test_yuval_render import H, W, inner, synthetic_map  # noqa: E402

COLOR = "#3B536B"
PLINTH = (100, 532, 700, 575)                                   # under B1-B3 (base run bottom y 530)


def with_plinth(m):
    m = copy.deepcopy(m)
    x0, y0, x1, y1 = PLINTH
    m["lines"].update({"KT": [[0, y0], [W, y0]], "KB": [[0, y1], [W, y1]],
                       "KL": [[x0, 0], [x0, H]], "KR": [[x1, 0], [x1, H]]})
    m["fronts"].append({"id": "K1", "type": "plinth", "kind": "plinth", "sides": ["KT", "KR", "KB", "KL"]})
    return m


def door_moved(m):
    """U3's right side 6 px further right (the line it shares with the glass U4 is copied for U3 only)."""
    m = copy.deepcopy(m)
    (ax, ay), (bx, by) = m["lines"]["V3"]
    m["lines"]["V3b"] = [[ax + 6, ay], [bx + 6, by]]
    u3 = next(f for f in m["fronts"] if f["id"] == "U3")
    u3["sides"] = [u3["sides"][0], "V3b", u3["sides"][2], u3["sides"][3]]
    return m


class TestGrainStablePerElement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.img = synthetic_kitchen(W, H)
        cls.base = synthetic_map()
        eng = YuvalRenderEngine()
        cls.out0, cls.mask0, _ = eng.render(cls.img, cls.base, COLOR)
        cls.out_pl, cls.mask_pl, _ = eng.render(cls.img, with_plinth(cls.base), COLOR)
        cls.out_mv, cls.mask_mv, _ = eng.render(cls.img, door_moved(cls.base), COLOR)
        cls.q = quads(cls.base)

    def test_zero_bleed(self):
        for out, mask in ((self.out0, self.mask0), (self.out_pl, self.mask_pl), (self.out_mv, self.mask_mv)):
            assert_no_bleed(self.img, out, mask)

    def _same(self, out, ids):
        for fid in ids:
            m = inner(self.q[fid], self.img.shape)
            changed = int(np.any(out[m] != self.out0[m], axis=1).sum())
            self.assertEqual(changed, 0, f"{fid}: {changed} px changed")

    def test_adding_a_plinth_leaves_every_front(self):
        self.assertTrue(np.any(self.out_pl != self.out0))                 # the plinth itself is painted
        self._same(self.out_pl, ("U1", "U2", "U3", "B1", "B2", "B3"))

    def test_moving_one_door_leaves_the_other_run(self):
        self._same(self.out_mv, ("B1", "B2", "B3"))


if __name__ == "__main__":
    unittest.main()
