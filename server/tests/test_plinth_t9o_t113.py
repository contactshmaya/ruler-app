__version__ = "T9o"
"""engine/plinth.py T9o (T-113 c, owner's demo run: "the painted front lines continue into the floor") on synthetic
pictures. floor_clamp: a plinth's bottom never lies below the floor line found in the photo - where the band under the
plinth's colour is floor (a shadowed floor next to the plinth, then lighter tiles), the bottom moves up onto the
plinth -> floor seam. No floor line found (no contrast, plinth all the way down) -> nothing changes. Moves up only;
ends, corners and the top line stay. New check floor_paint_px: plinth area below the found floor line.
Tests 1-5 fail on T9n (a813052): no floor_clamp / floor_paint_px."""
import os
import sys
import unittest

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import harness  # noqa: E402,F401  (the app bridge, T-085)
from engine import plinth as PL  # noqa: E402
from engine.quads import quads  # noqa: E402  (ruler-app copy, T-113: Ruler imports tools.quads)

C = dict(PL.DEFAULTS)


def _plinth_spec(bottom):
    """One plinth PL1 x 100-500, top y 300, bottom line y `bottom` (the engine's floor line)."""
    return {"lines": {"PL1_t": [[0, 300], [700, 300]], "PL1_b": [[0, bottom], [700, bottom]],
                      "PL1_l": [[100, 200], [100, 500]], "PL1_r": [[500, 200], [500, 500]]},
            "fronts": [{"id": "PL1", "type": "plinth", "kind": "plinth", "group": "B",
                        "sides": ["PL1_t", "PL1_r", "PL1_b", "PL1_l"]}]}


def _picture(seam=330, plinth=(60, 60, 60), floor=(170, 170, 170), shade=True):
    """Doors above y 300, the plinth band (dark) down to the seam, then the floor: in shade (darker) for 30 px under
    the seam, lighter further down - the engine's floor line fell on the end of the shade, as on own_075318 PL1."""
    img = np.full((480, 700, 3), 200, np.uint8)
    img[300:seam, :] = plinth
    img[seam:, :] = floor
    if shade:
        for y in range(seam, seam + 30):
            v = int(round(110 + 60 * (y - seam) / 30.0))
            img[y, :] = (v, v, v)
    return img


def _bottom_y(spec):
    q = np.asarray(quads(spec)["PL1"], float)
    return float(q[2][1]), float(q[3][1])


class FloorClamp(unittest.TestCase):
    def test_1_bottom_moves_up_onto_the_seam(self):
        img = _picture(seam=330)
        spec = _plinth_spec(360)                         # floor line found at the end of the floor's shade
        out = [{"id": "PL1"}]
        PL._floor_clamp(spec, out, PL._lab(img), 700, 480, dict(C, floor_clamp=True))
        yb = _bottom_y(spec)
        self.assertTrue(all(abs(y - 330) <= 3 for y in yb), yb)
        self.assertTrue(out[0]["floor_clamp"]["found"])
        self.assertGreater(out[0]["floor_clamp"]["moved_px"], 20)

    def test_2_no_contrast_no_change(self):
        img = _picture(seam=330, plinth=(170, 170, 170), shade=False)   # plinth and floor alike: no line found
        spec = _plinth_spec(360)
        out = [{"id": "PL1"}]
        PL._floor_clamp(spec, out, PL._lab(img), 700, 480, dict(C, floor_clamp=True))
        self.assertEqual(_bottom_y(spec), (360.0, 360.0))
        self.assertFalse(out[0]["floor_clamp"]["found"])
        self.assertIn("reason", out[0]["floor_clamp"])

    def test_3_right_bottom_or_two_tone_plinth_stays(self):
        img = _picture(seam=360, shade=False)            # the bottom is on the seam already
        spec = _plinth_spec(360)
        out = [{"id": "PL1"}]
        PL._floor_clamp(spec, out, PL._lab(img), 700, 480, dict(C, floor_clamp=True))
        self.assertEqual(_bottom_y(spec), (360.0, 360.0))
        img = _picture(seam=360, shade=False)
        img[335:360, :] = 95                             # a two-tone plinth: lighter lower half, not floor-coloured
        spec = _plinth_spec(360)
        PL._floor_clamp(spec, out, PL._lab(img), 700, 480, dict(C, floor_clamp=True))
        self.assertEqual(_bottom_y(spec), (360.0, 360.0))

    def test_4_floor_paint_check(self):
        img = _picture(seam=330)
        px = PL.floor_paint_px(_plinth_spec(360), img)
        self.assertAlmostEqual(px["PL1"], 400 * 30, delta=400 * 4)
        self.assertLess(PL.floor_paint_px(_plinth_spec(330), img)["PL1"], 400 * 4)

    def test_6_unevenly_lit_plinth_is_not_cut(self):
        """own_hob_low PL2 (bench, first draft): a plinth lit lighter towards the floor, with no edge inside it, and a
        sharp seam to the floor at its bottom - the bottom stays on the seam."""
        img = _picture(seam=360, shade=False)
        for y in range(300, 360):
            v = int(round(60 + 100 * (y - 300) / 60.0))
            img[y, :] = (v, v, v)
        img[360:, :] = (175, 175, 175)
        img[360:362, :] = 40                             # the thin dark gap at the seam
        spec = _plinth_spec(360)
        out = [{"id": "PL1"}]
        PL._floor_clamp(spec, out, PL._lab(img), 700, 480, dict(C, floor_clamp=True))
        self.assertEqual(_bottom_y(spec), (360.0, 360.0))

    def test_5_engine_off_by_default_pack_on(self):
        self.assertFalse(PL.DEFAULTS["floor_clamp"])
        from engine.rulepack import load_pack
        self.assertTrue(load_pack("kitchens")["plinth_rule"]["floor_clamp"])


if __name__ == "__main__":
    unittest.main()
