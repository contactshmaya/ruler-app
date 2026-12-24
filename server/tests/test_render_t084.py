"""T-084 (RULER-APP changes in our copy of Yuval's renderer) – synthetic kitchen only, $0.

1. A front kept as photographed (a cluttered panel, `render._keep_original`) never takes a painted front's own pixels:
   where its quad overlaps a door's quad (a map line a few px off, h09 P2 over D1), the door is painted
   (`render.RULER_KEEP_YIELDS`).
2. D-185 + D-242: the app's default handle mode removes the old handles and paints the front whole, with no routed pull
   drawn (`export_web.WEB_DEFAULT_HANDLES` = "none"; Yuval's was "integrated").
Each class renders once or twice (the engine is slow, ~15–60 s a render).
"""
import os
import sys
import unittest

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.providers import YuvalRenderEngine, _run_child  # noqa: E402
from engine.qa import assert_no_bleed, exterior_bleed_pct  # noqa: E402
from engine.quads import quads  # noqa: E402
from tests.test_yuval_render import H, W, inner, synthetic_map  # noqa: E402
from tests.test_cloud_api import synthetic_kitchen  # noqa: E402

COLOR = "#3B536B"


def _poly_mask(shape, q):
    m = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(m, [np.round(np.asarray(q)).astype(np.int32)], 1)
    return m.astype(bool)


class _Handles(YuvalRenderEngine):
    """The same engine, asking for one handle mode explicitly (the app passes None = the default)."""
    def __init__(self, mode):
        super().__init__()
        self.mode = mode

    def _one(self, tmp, map_name, color_hex, W_, deadline):
        return _run_child(self.target, (tmp, color_hex, self.style, W_, self.quality, self.grow, self.margin,
                                        map_name, self.mode), deadline, self.child_extra_env())


# ---- 1. kept panel over a door corner ----------------------------------------------------------------------------
# B1 = (100, 340)-(300, 530) on the 900 x 600 synthetic kitchen. P = a panel left of it, drawn 30 px into B1's lower
# left corner (x 100-130, y 470-530), with things hanging on it (two red boxes, 20 x 20) - a cluttered panel, so the
# engine leaves it as photographed (render.cluttered_panels).
P_BOX = (40, 470, 130, 590)
OVERLAP = (100, 470, 130, 530)


def kept_panel_case():
    img = synthetic_kitchen(W, H)
    x0, y0, x1, y1 = P_BOX
    img[y0:y1, x0:100] = (228, 230, 232)                         # the panel's face in the doors' material
    img[490:510, 50:70] = (40, 40, 200)                          # things on it (not traced as occluders)
    img[540:560, 55:75] = (40, 160, 40)
    m = synthetic_map()
    m["lines"].update({"PT": [[0, y0], [W, y0]], "PB": [[0, y1], [W, y1]],
                       "PL": [[x0, 0], [x0, H]], "PR": [[x1, 0], [x1, H]]})
    m["fronts"].append({"id": "P", "kind": "panel", "group": "B", "sides": ["PT", "PR", "PB", "PL"]})
    return img, m


class TestKeptPanelYieldsToDoor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.img, cls.map = kept_panel_case()
        cls.out, cls.mask, cls.info = YuvalRenderEngine().render(cls.img, cls.map, COLOR)
        cls.diff = np.any(cls.out != cls.img, axis=2)

    def test_zero_bleed(self):
        assert_no_bleed(self.img, self.out, self.mask)
        self.assertEqual(exterior_bleed_pct(self.img, self.out, self.mask), 0.0)

    def test_panel_is_kept_as_photographed(self):               # precondition: the engine does keep the panel
        x0, y0, x1, y1 = P_BOX
        own = np.zeros(self.img.shape[:2], bool)
        own[y0 + 6:y1 - 6, x0 + 6:100 - 6] = True                # the panel's part beside the door
        self.assertLess(self.diff[own].mean(), 0.05)
        self.assertTrue(np.array_equal(self.out[490:510, 50:70], self.img[490:510, 50:70]))   # the things stay

    def test_door_corner_under_the_panel_is_painted(self):
        x0, y0, x1, y1 = OVERLAP
        ov = np.zeros(self.img.shape[:2], bool)
        ov[y0 + 4:y1 - 4, x0 + 4:x1 - 4] = True
        self.assertGreater(self.diff[ov].mean(), 0.9)
        door = inner(quads(self.map)["B1"], self.img.shape) & ~ov
        mean_door = self.out[door].reshape(-1, 3).astype(float).mean(0)
        mean_ov = self.out[ov].reshape(-1, 3).astype(float).mean(0)
        self.assertLess(np.abs(mean_door - mean_ov).max(), 12.0)  # the door's own paint, not the photo's white

    def test_rest_of_the_door_painted(self):
        q = quads(self.map)
        self.assertGreater(self.diff[inner(q["B1"], self.img.shape)].mean(), 0.9)


# ---- 2. default handle mode: old handle removed, no routed pull --------------------------------------------------
# A dark bar handle photographed on B1 (vertical, near its right side) and on U2 (horizontal, near its bottom).
BARS = {"B1": (270, 400, 278, 470), "U2": (290, 225, 360, 232)}


def handle_case():
    img = synthetic_kitchen(W, H)
    for x0, y0, x1, y1 in BARS.values():
        img[y0:y1, x0:x1] = (70, 70, 72)
    return img, synthetic_map()


def edge_band_drop(out, q, shape):
    """The darkest 6 px band along a front's sides (from 4 px to 30 px inside), as its mean luma below the front's
    centre luma. A routed pull is such a band; a clean front has none."""
    luma = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY).astype(float)
    m = _poly_mask(shape, q).astype(np.uint8)
    dt = cv2.distanceTransform(m, cv2.DIST_L2, 3)
    centre = float(np.median(luma[dt > 40]))
    q = np.asarray(q)
    x0, y0 = q.min(0)
    x1, y1 = q.max(0)
    worst = 0.0
    for d0 in range(4, 25, 2):
        for side in ("l", "r", "t", "b"):
            band = (dt > 0)
            yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
            if side == "l":
                band &= (xx >= x0 + d0) & (xx < x0 + d0 + 6)
            elif side == "r":
                band &= (xx <= x1 - d0) & (xx > x1 - d0 - 6)
            elif side == "t":
                band &= (yy >= y0 + d0) & (yy < y0 + d0 + 6)
            else:
                band &= (yy <= y1 - d0) & (yy > y1 - d0 - 6)
            band &= dt > 3
            if band.sum() > 50:
                worst = max(worst, centre - float(luma[band].mean()))
    return worst


class TestDefaultHandleMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.img, cls.map = handle_case()
        cls.out, cls.mask, cls.info = YuvalRenderEngine().render(cls.img, cls.map, COLOR)
        cls.q = quads(cls.map)

    def test_default_is_none(self):
        self.assertEqual(self.info["handles"], "none")
        assert_no_bleed(self.img, self.out, self.mask)

    def test_old_handle_pixels_painted_like_the_front(self):
        luma = cv2.cvtColor(self.out, cv2.COLOR_BGR2GRAY).astype(float)
        for fid, (x0, y0, x1, y1) in BARS.items():
            face = inner(self.q[fid], self.img.shape)
            bar = np.zeros(self.img.shape[:2], bool)
            bar[y0:y1, x0:x1] = True
            self.assertTrue(np.any(self.out[bar] != self.img[bar], axis=1).all(), fid)
            self.assertLess(abs(float(luma[bar].mean()) - float(np.median(luma[face & ~bar]))), 8.0, fid)

    def test_no_routed_pull(self):
        for fid in ("B1", "U1", "U2", "U3"):
            self.assertLess(edge_band_drop(self.out, self.q[fid], self.img.shape), 6.0, fid)


class TestIntegratedDrawsAPull(unittest.TestCase):
    """Control: Yuval's default ("integrated") draws the routed pull the check above looks for."""
    @classmethod
    def setUpClass(cls):
        cls.img, cls.map = handle_case()
        cls.out, cls.mask, cls.info = _Handles("integrated").render(cls.img, cls.map, COLOR)
        cls.q = quads(cls.map)

    def test_integrated_has_a_band(self):
        self.assertEqual(self.info["handles"], "integrated")
        drops = [edge_band_drop(self.out, self.q[fid], self.img.shape) for fid in ("B1", "U1", "U2", "U3")]
        self.assertGreaterEqual(max(drops), 6.0, drops)


if __name__ == "__main__":
    unittest.main()
