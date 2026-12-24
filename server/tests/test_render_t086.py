"""T-086 (RULER-APP change in our copy of Yuval's renderer) – synthetic kitchen only, $0.

D-242: no detail of the old door may show through the new front. An old cup handle bigger than half the "soft shade"
median window and a lighter louvre panel with dark slats used to leave a soft dark blob and faint banding on the
painted door (h09 D1): photo_base kept half of the median-filtered detail layer (`mid_keep` 0.5). Our copy keeps none
of it (`photo_base.RULER_MID_KEEP` = 0); the room's real light (a left-to-right fall-off) must stay.
The engine renders once (~15–60 s).
"""
import os
import sys
import unittest

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.providers import YuvalRenderEngine  # noqa: E402
from engine.qa import assert_no_bleed, exterior_bleed_pct  # noqa: E402
from tests.test_yuval_render import H, W, synthetic_map  # noqa: E402
from tests.test_cloud_api import synthetic_kitchen  # noqa: E402

COLOR = "#3B536B"
# B1 = (100, 340)-(300, 530) on the 900 x 600 synthetic kitchen.
HANDLE = (200, 368, 30, 15)                  # centre x, y, half axes: an old cup handle, 60 x 30 px
PANEL = (130, 400, 270, 515)                 # a lighter louvre panel inside the door ...
SLAT_PITCH, SLAT_H = 14, 5                   # ... with dark slats


def old_door_case():
    img = synthetic_kitchen(W, H).astype(np.float32)
    cx, cy, ax, ay = HANDLE
    cv2.ellipse(img, (cx, cy), (ax, ay), 0, 0, 360, (85, 85, 90), -1)
    x0, y0, x1, y1 = PANEL
    img[y0:y1, x0:x1] = (242, 243, 245)
    for y in range(y0 + 8, y1 - 5, SLAT_PITCH):
        img[y:y + SLAT_H, x0 + 6:x1 - 6] = (175, 177, 180)
    light = 0.80 + 0.20 * np.arange(W, dtype=np.float32) / W   # the room's real light: the left side darker
    return np.clip(img * light[None, :, None], 0, 255).astype(np.uint8)


def _y(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)


def handle_print(img):
    """mean luminance over the old handle's spot / the face beside it (1 = no print)"""
    Y = _y(img)
    cx, cy, ax, ay = HANDLE
    spot = Y[cy - ay + 2:cy + ay - 1, cx - ax + 10:cx + ax - 9].mean()
    ring = np.r_[Y[cy - 13:cy + 12, cx - 50:cx - 32].ravel(), Y[cy - 13:cy + 12, cx + 32:cx + 50].ravel()].mean()
    return float(spot / ring)


def slat_banding(img):
    """std of the panel's row means around their 15-row running mean (grey levels): the slats' print"""
    x0, y0, x1, y1 = PANEL
    rows = _y(img)[y0 + 2:y1 - 3, x0 + 20:x1 - 20].mean(1)
    hi = rows - np.convolve(rows, np.ones(15) / 15, "same")
    return float(np.std(hi[7:-7]))


def light_fall_off(img):
    """right edge / left edge of B1 (the room's light from the right)"""
    Y = _y(img)
    return float(Y[350:520, 270:292].mean() / Y[350:520, 108:130].mean())


class TestNoOldDoorDetail(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.img = old_door_case()
        cls.out, cls.mask, cls.info = YuvalRenderEngine().render(cls.img, synthetic_map(), COLOR)

    def test_zero_bleed(self):
        assert_no_bleed(self.img, self.out, self.mask)
        self.assertEqual(exterior_bleed_pct(self.img, self.out, self.mask), 0.0)

    def test_precondition_the_photo_has_the_detail(self):
        self.assertLess(handle_print(self.img), 0.6)
        self.assertGreater(slat_banding(self.img), 10.0)

    def test_no_handle_blob(self):                              # Yuval's mid_keep 0.5: 0.92
        self.assertGreater(handle_print(self.out), 0.96)

    def test_no_slat_banding(self):                             # Yuval's mid_keep 0.5: 0.17
        self.assertLess(slat_banding(self.out), 0.08)

    def test_real_light_stays(self):                            # the photo: 1.044
        self.assertGreater(light_fall_off(self.img), 1.03)
        self.assertGreater(light_fall_off(self.out), 1.025)


if __name__ == "__main__":
    unittest.main()
