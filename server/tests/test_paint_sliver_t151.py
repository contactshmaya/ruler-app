"""T-151 point 3: pixels whose centre lies 0-0.5 px past a front's right / bottom line were never painted (a light sliver
at the bottom-right corner, own_075418 door N1). Synthetic geometry only (no photo), $0, no engine run.

Cause: signed_dist_polys took its inside / outside sign from a 16x cv2.fillPoly, which also fills pixel centres up to
~0.5 px past a right / bottom line, so those pixels got sd < 0 ("inside") and soften_edges never saw them; and
soften_edges only faded the engine's own value toward the photo, so where the engine left the photo (its raster sits
~0.4 px up-left of the map's line) nothing was painted at all. Now: exact sign, and the D-115 band (0 < sd <= 1 px)
takes the front's own paint from the nearest inner pixel, full up to 0.5 px out, fading 0.5-1.0 px out.
"""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.providers import EDGE_SD_REACH, near_polys, signed_dist_polys, soften_edges  # noqa: E402
from engine.qa import assert_no_bleed, exterior_bleed_pct  # noqa: E402

PAINT = np.array([123, 87, 71], np.uint8)       # AC09 #47577B in BGR
FACE = 160                                       # the light old face (luma ~160 at N1's corner)


def exact_centre(poly, shape):
    """Independent reference: (pixel centre strictly inside, distance of the centre to the outline), pixel i centred
    on coordinate i. Even-odd test + segment distance, no raster."""
    H, W = shape[:2]
    ys, xs = np.mgrid[0:H, 0:W].astype(float)
    p = np.asarray(poly, float)
    inside = np.zeros((H, W), bool)
    d = np.full((H, W), np.inf)
    for a, b in zip(p, np.roll(p, -1, axis=0)):
        if a[1] != b[1]:
            xint = a[0] + (ys - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            inside ^= ((a[1] > ys) != (b[1] > ys)) & (xs < xint)
        v = b - a
        t = np.clip(((xs - a[0]) * v[0] + (ys - a[1]) * v[1]) / float(v @ v), 0, 1)
        d = np.minimum(d, np.hypot(xs - a[0] - t * v[0], ys - a[1] - t * v[1]))
    return inside, d


def engine_like(photo, poly):
    """What the engine leaves: paint on pixel centres inside the line only; the mask = the D-115 limit (1 px out)."""
    inside, _ = exact_centre(poly, photo.shape)
    out = photo.copy()
    out[inside] = PAINT
    return out, near_polys(photo.shape, [poly], 1.0)


class TestSignedDistanceSign(unittest.TestCase):
    def test_right_and_bottom_sliver_is_outside(self):
        q = np.array([[10.0, 10.0], [20.6, 10.0], [20.6, 30.6], [10.0, 30.6]])
        sd = signed_dist_polys((40, 40), [q], 2.0)
        self.assertAlmostEqual(float(sd[20, 21]), 0.4, places=6)      # 0.4 px past the right line: outside
        self.assertAlmostEqual(float(sd[31, 15]), 0.4, places=6)      # 0.4 px below the bottom line
        self.assertAlmostEqual(float(sd[20, 20]), -0.6, places=6)
        self.assertAlmostEqual(float(sd[20, 9]), 1.0, places=6)       # left / top: same rule
        self.assertAlmostEqual(float(sd[20, 10]), 0.0, places=6)

    def test_sign_matches_exact_reference_on_a_slanted_quad(self):
        q = np.array([[5.3, 7.9], [41.7, 4.2], [38.55, 33.6], [8.1, 35.25]])
        sd = signed_dist_polys((45, 50), [q], 3.0)
        inside, d = exact_centre(q, (45, 50))
        near = d <= 3.0
        self.assertTrue(np.allclose(sd[near], np.where(inside, -d, d)[near], atol=1e-9))


class TestSliverPainted(unittest.TestCase):
    def test_n1_corner_pixels_painted(self):
        """N1's right / bottom corner (own_075418: E2 x E3 = (1758.52, 1152.60), the right line from (1766.10, 454.06)),
        moved into a small window. The light face reaches x 1758 / y 1153 (one px past the line)."""
        ox, oy = 1720, 1110
        q = np.array([[1445.3, 460.0], [1766.0994, 454.0556], [1758.5228, 1152.5997], [1445.3, 1156.3]]) - [ox, oy]
        H, W = 60, 60
        photo = np.full((H, W, 3), 45, np.uint8)                       # dark gap / plinth beyond
        inside, d = exact_centre(q, (H, W))
        face = inside | (d <= 0.55)                                    # the photo's light face: 0-0.5 px past the line
        photo[face] = FACE
        out, mask = engine_like(photo, q)
        res, _ = soften_edges(photo, out, mask, [q], sd=signed_dist_polys(photo.shape, [q], EDGE_SD_REACH))
        col = [(1759 - ox, y - oy) for y in range(1139, 1155) if (1158.5 - 0) > y]    # x 1759, y 1139-1154
        row = [(x - ox, 1153 - oy) for x in range(1748, 1759)]                         # y 1153, x 1748-1758
        for x, y in col + row:
            if d[y, x] <= 0.5 + 1e-9 and not inside[y, x]:
                self.assertTrue(np.array_equal(res[y, x], PAINT), (x + ox, y + oy, float(d[y, x]), res[y, x]))
        corner = res[1153 - oy, 1758 - ox]
        self.assertTrue(np.array_equal(corner, PAINT), corner)        # the corner pixel (1758, 1153)
        self.assertFalse(((res[..., 0] >= FACE - 5) & mask & ~inside & (d <= 0.5)).any())   # no light sliver left
        assert_no_bleed(photo, res, mask)

    def test_ramp_full_to_half_px_then_fades(self):
        q = np.array([[10.0, 10.0], [30.6, 10.0], [30.6, 30.0], [10.0, 30.0]])
        photo = np.full((40, 45, 3), 200, np.uint8)
        out, mask = engine_like(photo, q)
        res, px = soften_edges(photo, out, mask, [q])
        self.assertGreater(px, 0)
        self.assertTrue(np.array_equal(res[20, 31], PAINT))           # 0.4 px out: full paint (was the photo)
        self.assertTrue(np.array_equal(res[20, 32], photo[20, 32]))   # 1.4 px out: the photo
        self.assertTrue(np.array_equal(res[20, 30], PAINT))           # inside: the engine's paint, unchanged
        # 1.0 px out on the left side (x 9): half covered
        self.assertTrue(np.array_equal(res[20, 9], np.round((PAINT.astype(float) + 200) / 2).astype(np.uint8)))

    def test_nothing_past_one_px_and_zero_bleed(self):
        q = np.array([[6.4, 9.3], [52.7, 5.8], [49.35, 41.6], [9.2, 44.45]])
        photo = np.full((55, 62, 3), 190, np.uint8)
        photo[::3] = 90                                               # some texture
        out, mask = engine_like(photo, q)
        mask[30:40, 0:8] = True                                       # a wider mask must not widen the paint
        res, _ = soften_edges(photo, out, mask, [q])
        inside, d = exact_centre(q, photo.shape)
        changed = np.any(res != photo, axis=2)
        self.assertGreater(int((changed & ~inside).sum()), 50)         # the band is used
        self.assertFalse((changed & ~inside & (d > 1.0 + 1e-9)).any())  # nothing more than 1 px outside the line
        assert_no_bleed(photo, res, mask)
        self.assertEqual(exterior_bleed_pct(photo, res, mask), 0.0)

    def test_mask_still_wins(self):
        q = np.array([[10.0, 10.0], [30.6, 10.0], [30.6, 30.0], [10.0, 30.0]])
        photo = np.full((40, 45, 3), 200, np.uint8)
        out, mask = engine_like(photo, q)
        mask[:, 31] = False                                           # e.g. an occluder / keep element there
        res, _ = soften_edges(photo, out, mask, [q])
        self.assertTrue(np.array_equal(res[:, 31], photo[:, 31]))
        assert_no_bleed(photo, res, mask)


if __name__ == "__main__":
    unittest.main()
