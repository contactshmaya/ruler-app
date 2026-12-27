"""T-132 A, owner's Formex demo point 2 ("the plinth runs into the wall at the right end"): engine/plinth.py T9q
recess-aware wall end. A synthetic picture drawn from a pinhole camera: doors in the plane Z, the plinth recess_ratio x
its height further back, a wall at the right end of the run. The recessed plinth meets the wall at a point the camera
sees INSIDE the cabinet side line; the rule's end (cabinet side - skirting gap - recess seen from the camera) must land
there. Fails on T9p (wall end = 0.07 x plinth height short of the cabinet side). $0, drawn rectangles only."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import harness  # noqa: E402,F401  (the app bridge)
from engine import plinth as PL  # noqa: E402
from engine.quads import quads  # noqa: E402
from engine.rulepack import load_pack  # noqa: E402

W, H = 1200, 420
F35, RR = 26.0, 0.5                      # the camera and the plinth set-back the scene is drawn with


def project(X, Y, Z, f, c):
    return c[0] + f * X / Z, c[1] + f * Y / Z


def scene():
    """Door plane Z = 2500 mm; plinth 100 mm high, set back RR x 100 mm; wall at the run's right end X_w."""
    f = F35 / 43.27 * float(np.hypot(W, H))
    c = ((W - 1) / 2.0, (H - 1) / 2.0)
    Z, h, r = 2500.0, 100.0, RR * 100.0
    X_w = (1000.0 - c[0]) * Z / f                       # cabinet side (door plane) at x = 1000 px
    X_l = (300.0 - c[0]) * Z / f
    y_top = (300.0 - c[1]) * (Z + r) / f                # plinth top at y 300 px at the plinth's depth
    ph = f * h / (Z + r)                                # plinth height in px
    side_x = project(X_w, y_top, Z, f, c)[0]            # cabinet side line (door plane), = 1000
    end_x = project(X_w, y_top, Z + r, f, c)[0]         # where the recessed plinth meets the wall, seen
    img = np.full((H, W, 3), 200, np.uint8)
    y0, y1 = 300, int(round(300 + ph))
    img[y1:] = 170                                      # floor
    img[100:300, 300:1000] = 150                        # doors
    img[y0:y1, 300:int(round(end_x))] = 70              # plinth up to its wall end
    img[285:300, 1000:] = 235                           # beyond the cabinet side: wall ...
    img[y0:y1, int(round(end_x)):] = 120                # ... and the skirting along it, behind the plinth's end
    spec = {"lines": {"T": [[0, 100], [W, 100]], "BOT": [[0, 300], [W, 300]], "VL": [[300, 50], [300, 400]],
                      "VR": [[1000, 50], [1000, 400]]},
            "fronts": [{"id": "A", "type": "front", "kind": "door", "group": "B", "sides": ["T", "VR", "BOT", "VL"]}]}
    return img, spec, side_x, end_x, ph


def right_end(cfg):
    img, spec, side_x, end_x, ph = scene()
    new, rep = PL.add_plinths(spec, img, cfg)
    Q = quads(new)
    pls = [Q[f["id"]] for f in new["fronts"] if f.get("type") == "plinth"]
    return pls, rep, side_x, end_x, ph


class WallRecessTest(unittest.TestCase):
    def cfg(self, **kw):
        c = dict(load_pack("kitchens")["plinth_rule"], recess_ratio=RR, recess_focal_35mm=F35)
        c.update(kw)
        return c

    def test_wall_end_is_where_the_recessed_plinth_meets_the_wall(self):
        pls, rep, side_x, end_x, ph = right_end(self.cfg())
        self.assertEqual(len(pls), 1, rep)
        e = rep["plinths"][0]["ends"][1]
        self.assertEqual(e["end_type"], "wall", e)
        want = end_x - e["wall_gap_px"]                     # plus the skirting tile, as before (the rule's own px)
        self.assertLess(end_x, side_x - 5.0)                # the scene: the recess shows (> 5 px here)
        x = max(pls[0][1][0], pls[0][2][0])
        self.assertLessEqual(abs(x - want), 1.0, (x, want, e))
        self.assertGreater(e["wall_recess_px"], 5.0, e)

    def test_switch_off_is_the_old_end(self):
        pls, rep, side_x, end_x, ph = right_end(self.cfg(wall_recess=False))
        e = rep["plinths"][0]["ends"][1]
        x = max(pls[0][1][0], pls[0][2][0])
        self.assertNotIn("wall_recess_px", e)
        self.assertLessEqual(abs(x - (side_x - e["wall_gap_px"])), 1.0, (x, e))

    def test_principal_point_beyond_the_end_adds_nothing(self):
        """The T9i scene (run 100-250 on a 600 px picture, centre beyond the right end): the end stays at the
        skirting gap (T9i test_wall_end_skirting_short: 245-250)."""
        from tests.test_plinth_t9i_t085 import _one, _scene
        img = _scene(beyond_strip=235, beyond_band=120, plinth_to=250)
        new, rep = PL.add_plinths(_one(), img, self.cfg())
        e = rep["plinths"][0]["ends"][1]
        self.assertEqual(e["end_type"], "wall", e)
        self.assertEqual(e["wall_recess_px"], 0.0, e)

    def test_pack_has_it_on(self):
        p = load_pack("kitchens")["plinth_rule"]
        self.assertIs(p["wall_recess"], True)
        self.assertIs(PL.DEFAULTS["wall_recess"], False)    # engine default off (old behaviour), the pack turns it on


if __name__ == "__main__":
    unittest.main()
