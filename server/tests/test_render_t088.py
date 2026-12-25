"""T-088 (D-243): a recoloured plinth takes the FRONT colour by default (RULER-APP in our copy of Yuval's renderer,
`render.RULER_PLINTH_DEFAULT` = "front"; Yuval's default was "auto": white / silver / black by the paint's lightness),
shaded from its own old light (T-084 F2, `RULER_PLINTH_OWN_SHADE`) and, since r2 (owner's eye F1), kept darker than
the fronts where the photo's kick is darker (`RULER_PLINTH_SHADE`). The map's `"plinth": "keep"` still keeps the
photographed plinth; "auto" (written by the plinth engine) is front colour too; "black" etc. stay. Synthetic kitchen only, $0.
"""
import os
import sys
import unittest

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.providers import YuvalRenderEngine  # noqa: E402
from engine.qa import assert_no_bleed, exterior_bleed_pct  # noqa: E402
from engine.quads import quads  # noqa: E402
from tests.test_render_t084 import PAINT, PLINTH, _Y, plinth_case  # noqa: E402
from tests.test_yuval_render import inner  # noqa: E402


def _lab(bgr):
    """mean CIE L*a*b* (OpenCV float scale: L 0-100) of sRGB BGR uint8 pixels"""
    px = np.asarray(bgr, np.float32).reshape(-1, 1, 3) / 255.0
    return cv2.cvtColor(px, cv2.COLOR_BGR2LAB).reshape(-1, 3).mean(0)


def _hue_deg(lab):
    return float(np.degrees(np.arctan2(lab[2], lab[1])))


def shaded_plinth_case(mode=None):
    """The T-084 dark wood plinth, lit brighter at its right end (its own light: 0.7 -> 1.0 left to right)."""
    img, m = plinth_case()
    x0, y0, x1, y1 = PLINTH
    ramp = np.linspace(0.7, 1.0, x1 - x0, dtype=np.float32)[None, :, None]
    img[y0:y1, x0:x1] = np.clip(img[y0:y1, x0:x1].astype(np.float32) * ramp, 0, 255).astype(np.uint8)
    if mode is not None:
        next(f for f in m["fronts"] if f["id"] == "K1")["plinth"] = mode
    return img, m


def _band(a, img_shape=None):
    x0, y0, x1, y1 = PLINTH
    return a[y0 + 6:y1 - 6, x0 + 10:x1 - 10]


class TestPlinthTakesTheFrontColour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.img, cls.map = shaded_plinth_case()
        cls.out, cls.mask, cls.info = YuvalRenderEngine().render(cls.img, cls.map, PAINT)
        cls.q = quads(cls.map)
        cls.fronts = np.concatenate([cls.out[inner(cls.q[f], cls.img.shape)] for f in ("B1", "B2", "B3")])

    def test_zero_bleed(self):
        assert_no_bleed(self.img, self.out, self.mask)
        self.assertEqual(exterior_bleed_pct(self.img, self.out, self.mask), 0.0)

    def test_plinth_hue_and_chroma_of_the_front_paint(self):
        pl = _band(self.out).reshape(-1, 3)
        self.assertGreater(np.any(pl != _band(self.img).reshape(-1, 3), axis=1).mean(), 0.9)
        lp, lf = _lab(pl), _lab(self.fronts)
        cp, cf = float(np.hypot(lp[1], lp[2])), float(np.hypot(lf[1], lf[2]))
        self.assertGreater(cp, 8.0, (lp, lf))                     # a colour, not Yuval's black (C* ~0)
        self.assertLess(abs(_hue_deg(lp) - _hue_deg(lf)), 10.0, (lp, lf))
        self.assertGreater(cp / cf, 0.5, (lp, lf))
        self.assertLess(cp / cf, 1.5, (lp, lf))

    def test_plinth_stays_darker_than_the_fronts(self):
        """T-088 r2 (owner's eye F1 on f3c2018): CHANGED INTENT, not a relaxation. The r1 pin (plinth light 0.6-1.6 x
        the fronts') locked in a kick as bright as the doors (0.88-1.14 in the renders, 0.06-0.32 in the photos), a
        glowing strip. Where the photo's plinth is darker than the fronts (here 0.07 x, in shade and of a darker
        material), the painted plinth stays clearly darker than the painted fronts (< 0.8 x, same paint), never black
        (> 0.3 x), and its own left-to-right light ramp follows the photo (brighter right end)."""
        pl = _band(self.out)
        ph = _band(self.img)
        fr_ph = np.concatenate([self.img[inner(self.q[f], self.img.shape)] for f in ("B1", "B2", "B3")])
        self.assertLess(_Y(ph.reshape(-1, 3)) / _Y(fr_ph), 0.3)                  # precondition: the photo's kick is dark
        r = _Y(pl.reshape(-1, 3)) / _Y(self.fronts)
        self.assertLess(r, 0.8, r)
        self.assertGreater(r, 0.3, r)
        w = pl.shape[1]
        left, right = _Y(pl[:, :w // 5].reshape(-1, 3)), _Y(pl[:, -w // 5:].reshape(-1, 3))
        self.assertGreater(right / left, 1.2, (left, right))


class TestPlinthKeepAndAuto(unittest.TestCase):
    def test_keep_leaves_the_photo(self):
        img, m = shaded_plinth_case("keep")
        out, mask, _ = YuvalRenderEngine().render(img, m, PAINT)
        assert_no_bleed(img, out, mask)
        self.assertTrue(np.array_equal(_band(out), _band(img)))

    def test_engine_auto_takes_the_front_colour_too(self):
        """the plinth engine writes "plinth": "auto" on every plinth it adds: that is no carpenter's choice either"""
        img, m = shaded_plinth_case("auto")
        out, mask, _ = YuvalRenderEngine().render(img, m, PAINT)
        assert_no_bleed(img, out, mask)
        lp = _lab(_band(out).reshape(-1, 3))
        self.assertGreater(float(np.hypot(lp[1], lp[2])), 8.0, lp)

    def test_fixed_black_stays(self):
        img, m = shaded_plinth_case("black")
        out, mask, _ = YuvalRenderEngine().render(img, m, PAINT)
        assert_no_bleed(img, out, mask)
        lp = _lab(_band(out).reshape(-1, 3))
        self.assertLess(float(np.hypot(lp[1], lp[2])), 4.0, lp)  # neutral black, not the blue paint


class TestBlackKickNeverCrushed(unittest.TestCase):
    """T-088 r3b (owner's eye r3, N1): a guard, no look change. Under the r3 shade rule (cap 0.5, floor 0.35) a black
    kick in deep shade must still read as black, never crushed: L* >= 3 (r3 on the real kitchens: 3.4-4.6; Yuval's
    crush ~1). The darkest case the rule allows: a kick much darker in the photo than the T-084 one (here ~0.02 x the
    fronts, below any real kitchen seen), so the shade floor (0.35) applies, and a light ramp 0.6 -> 1.0."""

    @classmethod
    def setUpClass(cls):
        img, m = plinth_case()
        x0, y0, x1, y1 = PLINTH
        ramp = np.linspace(0.6, 1.0, x1 - x0, dtype=np.float32)[None, :, None]
        img[y0:y1, x0:x1] = np.clip(np.full((y1 - y0, x1 - x0, 3), (14, 22, 30), np.float32) * ramp, 0, 255).astype(np.uint8)
        next(f for f in m["fronts"] if f["id"] == "K1")["plinth"] = "black"
        cls.img = img
        cls.out, cls.mask, _ = YuvalRenderEngine().render(img, m, PAINT)

    def test_zero_bleed(self):
        assert_no_bleed(self.img, self.out, self.mask)

    def test_precondition_deep_shade(self):
        x0, y0, x1, y1 = PLINTH
        fr = self.img[352:518, 112:288].reshape(-1, 3)
        self.assertLess(_Y(_band(self.img).reshape(-1, 3)) / _Y(fr), 0.03)

    def test_black_kick_at_least_L3_everywhere(self):
        pl = _band(self.out)
        self.assertTrue(np.any(pl != _band(self.img), axis=2).mean() > 0.9)       # it was recoloured
        w = pl.shape[1]
        for part in (pl, pl[:, :w // 5]):                                           # the whole kick and its darkest end
            lab = _lab(part.reshape(-1, 3))
            self.assertGreaterEqual(float(lab[0]), 3.0, lab)
            self.assertLess(float(np.hypot(lab[1], lab[2])), 4.0, lab)             # still a neutral black


if __name__ == "__main__":
    unittest.main()
