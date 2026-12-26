"""T-113 b (owner's Formex demo: light wedges at the plinth's ends under the angled side runs; a graphite plinth that
read lighter than the fronts): a recoloured plinth is never lighter than the fronts above it, and in doubt it sits in
shade (`render.RULER_PLINTH_NEVER_LIGHTER`). The fronts above an angled run face sideways ("facing": "side"); T-088 r2
skipped them and the plinth fell back to the fronts' own level, with its photo light ramp on top. A real light plinth
must not turn black. Synthetic kitchen only, $0. Tests 1 and 2 fail with the switch off (T-088 r3)."""
import os
import sys
import unittest

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.providers import YuvalRenderEngine  # noqa: E402
from engine.qa import assert_no_bleed, exterior_bleed_pct  # noqa: E402
from engine.quads import quads  # noqa: E402
from tests.test_render_t084 import PLINTH, plinth_case  # noqa: E402
from tests.test_yuval_render import inner  # noqa: E402

GRAPHITE = "#5C5F66"


def _L(bgr):
    px = np.asarray(bgr, np.float32).reshape(-1, 1, 3) / 255.0
    return cv2.cvtColor(px, cv2.COLOR_BGR2LAB).reshape(-1, 3)[:, 0]


def side_case(light_end=True, light_plinth=False):
    """The T-084 kitchen with the base fronts B1-B3 facing sideways (an angled run). The plinth under them is dark wood,
    lit strongly at its right end (0.7 -> 2.4 of its own light), or a light plinth (light_plinth)."""
    img, m = plinth_case()
    for f in m["fronts"]:
        if f["id"] in ("B1", "B2", "B3"):
            f["facing"] = "side"
    x0, y0, x1, y1 = PLINTH
    if light_plinth:
        img[y0:y1, x0:x1] = (205, 210, 212)
    elif light_end:
        ramp = np.linspace(0.7, 2.4, x1 - x0, dtype=np.float32)[None, :, None]
        img[y0:y1, x0:x1] = np.clip(img[y0:y1, x0:x1].astype(np.float32) * ramp, 0, 255).astype(np.uint8)
    return img, m


class _Base(unittest.TestCase):
    case = {}

    @classmethod
    def setUpClass(cls):
        cls.img, cls.map = side_case(**cls.case)
        cls.out, cls.mask, cls.info = YuvalRenderEngine().render(cls.img, cls.map, GRAPHITE)
        q = quads(cls.map)
        cls.front_L = float(np.median(np.concatenate([_L(cls.out[inner(q[f], cls.img.shape)]) for f in ("B1", "B2", "B3")])))
        x0, y0, x1, y1 = PLINTH
        band = cls.out[y0 + 6:y1 - 6, x0 + 10:x1 - 10]
        cls.col_L = np.array([np.median(_L(band[:, i])) for i in range(band.shape[1])])


class TestPlinthUnderSideFronts(_Base):
    case = {"light_end": True}

    def test_1_plinth_never_lighter_than_the_fronts(self):
        self.assertLessEqual(float(self.col_L.max()), self.front_L + 1.0, (self.col_L.max(), self.front_L))

    def test_2_plinth_in_shade_on_average(self):
        self.assertLess(float(np.median(self.col_L)), self.front_L - 3.0, (np.median(self.col_L), self.front_L))

    def test_zero_bleed(self):
        assert_no_bleed(self.img, self.out, self.mask)
        self.assertEqual(exterior_bleed_pct(self.img, self.out, self.mask), 0.0)


class TestLightPlinthNotBlack(_Base):
    case = {"light_end": False, "light_plinth": True}

    def test_3_light_plinth_stays_light(self):
        med = float(np.median(self.col_L))
        self.assertGreater(med, 0.6 * self.front_L, (med, self.front_L))
        self.assertLessEqual(float(self.col_L.max()), self.front_L + 1.0)


if __name__ == "__main__":
    unittest.main()
