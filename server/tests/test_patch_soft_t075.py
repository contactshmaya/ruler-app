"""T-075 (CTO option 1): busy patches keep the same cells and coverage, only the look changes (soft edge instead of a
hard square). All $0, synthetic images only.

A test here FAILS if any old busy cell is not fully blurred: every mask pixel is at full weight, equals the
irreversible `blur_region` result and has lost its detail; the fade lies only OUTSIDE the cells, within
patch_feather_px; nothing beyond it changes; the number of parts reported is unchanged.
"""
import os
import sys
import unittest

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import privacy_blur as PB  # noqa: E402


def detail(a: np.ndarray) -> float:
    return float(cv2.Laplacian(cv2.cvtColor(np.ascontiguousarray(a), cv2.COLOR_RGB2GRAY), cv2.CV_64F).var())


def busy_image(seed=1, H=1200, W=1800):
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, size=(H, W, 3), dtype=np.uint8)


def cell_mask(H=1200, W=1800):
    """Three parts made of whole cells, like find_patches gives: an L shape, a single block, one at the image edge."""
    m = np.zeros((H, W), bool)
    c = 30
    m[300:300 + 3 * c, 400:400 + 5 * c] = True
    m[300 + 3 * c:300 + 6 * c, 400:400 + 2 * c] = True                  # the L's foot
    m[800:800 + 2 * c, 1200:1200 + 2 * c] = True
    m[0:2 * c, 1700:1800] = True                                       # cut by the top and right edges
    return m


class TestSoftPatches(unittest.TestCase):
    def setUp(self):
        self.img = busy_image()
        self.mask = cell_mask()
        self.out = self.img.copy()
        self.n = PB.blur_mask(self.out, self.mask)

    def test_parts_counted_as_before(self):
        self.assertEqual(self.n, len(PB.mask_boxes(self.mask)))
        self.assertEqual(self.n, 3)

    def test_every_old_cell_pixel_is_fully_blurred(self):
        # full weight on every mask pixel: the output there is the irreversible blur, never a mix with the original
        n, lab, st, _ = cv2.connectedComponentsWithStats(self.mask.astype(np.uint8), connectivity=8)
        H, W = self.mask.shape
        f = PB.patch_feather_px(self.mask)
        for i in range(1, n):
            x, y, w, h = (int(v) for v in st[i][:4])
            x0, y0, x1, y1 = max(0, x - f), max(0, y - f), min(W, x + w + f), min(H, y + h + f)
            part = lab[y0:y1, x0:x1] == i
            self.assertTrue((PB.mask_alpha(part, f)[part] == 1.0).all())
            tile = self.img[y0:y1, x0:x1].copy()
            PB.blur_region(tile, (0, 0, x1 - x0, y1 - y0))
            self.assertTrue(np.array_equal(self.out[y0:y1, x0:x1][part], tile[part]), i)
        self.assertLess(detail(self.out[300:390, 400:550]), 0.05 * detail(self.img[300:390, 400:550]))
        self.assertFalse((self.out[self.mask] == self.img[self.mask]).all(axis=1).all())

    def test_soft_edge_only_outside_and_nothing_beyond(self):
        f = PB.patch_feather_px(self.mask)
        d = cv2.distanceTransform((~self.mask).astype(np.uint8), cv2.DIST_L2, 5)
        changed = (self.out != self.img).any(axis=2)
        self.assertFalse(changed[d > f + 1].any())                     # nothing beyond the fade
        ring = (d > 0) & (d < f)
        self.assertGreater(float(changed[ring].mean()), 0.5)           # a soft fade exists outside the cells
        near, far = (d > 0) & (d <= f / 3), (d >= 2 * f / 3) & (d < f)
        diff = np.abs(self.out.astype(int) - self.img.astype(int)).sum(axis=2)
        self.assertGreater(diff[near].mean(), diff[far].mean())        # fades out with distance: no hard edge

    def test_empty_mask_changes_nothing(self):
        out = self.img.copy()
        self.assertEqual(PB.blur_mask(out, np.zeros(self.mask.shape, bool)), 0)
        self.assertTrue(np.array_equal(out, self.img))

    def test_find_patches_cells_are_inside_the_full_blur_of_the_provider_copy(self):
        # end to end: the real busy-patch step on a synthetic busy scene; every patch pixel ends up fully blurred
        from tests.test_auto_map_live_t039 import photo_on_wall
        img = photo_on_wall()
        rng = np.random.default_rng(4)
        img[700:820, 300:520] = rng.integers(0, 256, size=(120, 220, 3), dtype=np.uint8)   # a busy 'paper'
        gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        pm = PB.find_patches(gray)
        self.assertTrue(pm.any())
        [(x, y, w, h)] = [b for b in PB.mask_boxes(pm) if b[0] < 600]     # the part the (unchanged) step finds there
        core = (slice(y + 10, y + h - 10), slice(max(x, 300) + 10, min(x + w, 520) - 10))
        self.assertTrue(pm[core].all())
        out = img.copy()
        PB.blur_mask(out, pm)
        self.assertLess(detail(out[core]), 0.05 * detail(img[core]))

if __name__ == "__main__":
    unittest.main()
