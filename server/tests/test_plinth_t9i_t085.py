__version__ = "T9i"
"""engine/plinth.py T9i end rules (owner review INTEG 2026-12-21, rules 1-10) on synthetic pictures: an open end is
set back from the cabinet side, measured in the photo; the end does not depend on where the map's side line was
snapped; a floor-standing appliance in the map is a hard stop; a wall end stops a skirting tile short of the wall;
a thin joint between two plinth boards is neither an end nor a split."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import harness  # noqa: E402,F401  (the app bridge, T-085)
from engine import plinth as PL  # noqa: E402
from engine.quads import quads  # noqa: E402  (ruler-app copy, T-085: Ruler imports tools.quads)

ON = {"enabled": True, "end_rules": True}   # as in the kitchens pack


def _pl(spec):
    Q = quads(spec)
    return {f["id"]: Q[f["id"]] for f in spec["fronts"] if f.get("type") == "plinth"}


def _one(x_right=250):
    lines = {"T": [[0, 100], [600, 100]], "BOT": [[0, 300], [600, 300]],
             "V100": [[100, 50], [100, 400]], "VR": [[x_right, 50], [x_right, 400]]}
    return {"lines": lines, "fronts": [{"id": "A", "type": "front", "kind": "door", "group": "B",
                                        "sides": ["T", "VR", "BOT", "V100"]}]}


def _scene(beyond_strip=200, beyond_band=170, plinth_to=240, joint=None):
    img = np.full((420, 600, 3), 200, np.uint8)
    img[335:, :] = 170                                       # floor
    img[100:300, 100:250] = 150                              # doors
    img[300:335, 100:plinth_to] = 70                         # plinth
    img[300:335, plinth_to:250] = 170                        # floor under the cabinet's last part (set back)
    img[285:300, 250:] = beyond_strip                        # beyond the cabinet side: strip level
    img[300:335, 250:] = beyond_band                         # ... and band level
    if joint is not None:
        img[300:335, joint:joint + 2] = 20                   # a thin joint between two boards
    return img


def _right(spec, img, cfg=ON):
    new, rep = PL.add_plinths(spec, img, cfg)
    pls = sorted(_pl(new).values(), key=lambda q: q[0][0])
    return pls, rep


class T9iTest(unittest.TestCase):
    def test_open_end_set_back_measured(self):               # rule 3: open space beyond -> set back
        pls, rep = _right(_one(), _scene())
        self.assertEqual(len(pls), 1, rep)
        self.assertTrue(236 <= pls[0][1][0] <= 244, (pls, rep["plinths"]))
        self.assertEqual(rep["plinths"][0]["ends"][1]["end_type"], "set_back")

    def test_end_independent_of_the_snapped_side(self):      # the map side 10 px off gives the same end
        a, _ = _right(_one(250), _scene())
        b, rep = _right(_one(262), _scene())
        self.assertLessEqual(abs(a[0][1][0] - b[0][1][0]), 2.0, (a, b, rep["plinths"]))

    def test_open_end_default_set_back(self):                # no visible end: small default from the cabinet side
        pls, rep = _right(_one(), _scene(plinth_to=250))
        e = rep["plinths"][0]["ends"][1]
        self.assertEqual(e["end_type"], "set_back", e)
        self.assertTrue(e["setback"].startswith("default"), e)
        self.assertTrue(243 <= pls[0][1][0] <= 249, (pls, e))

    def test_wall_end_skirting_short(self):                  # rule 7: wall above, skirting tile below
        pls, rep = _right(_one(), _scene(beyond_strip=235, beyond_band=120, plinth_to=250))
        e = rep["plinths"][0]["ends"][1]
        self.assertEqual(e["end_type"], "wall", e)
        self.assertTrue(245 <= pls[0][1][0] <= 250, (pls, e))

    def test_appliance_flush(self):                          # rules 2, 8: one object down to the floor -> flush
        pls, rep = _right(_one(), _scene(beyond_strip=235, beyond_band=235, plinth_to=250))
        e = rep["plinths"][0]["ends"][1]
        self.assertEqual(e["end_type"], "appliance", e)
        self.assertTrue(248 <= pls[0][1][0] <= 252, (pls, e))

    def test_never_inside_a_floor_standing_appliance(self):  # rule 6: the map's fridge is a hard stop
        s = _one(270)
        s["lines"]["V250"] = [[250, 50], [250, 400]]
        s["lines"]["V350"] = [[350, 50], [350, 400]]
        s["lines"]["FB"] = [[0, 345], [600, 345]]
        s["fronts"].append({"id": "F", "type": "appliance", "kind": "appliance", "group": "B",
                            "sides": ["T", "V350", "FB", "V250"]})
        img = _scene(beyond_strip=60, beyond_band=60, plinth_to=250)
        img[100:345, 250:350] = 60
        pls, rep = _right(s, img)
        self.assertTrue(pls and pls[0][1][0] <= 252, (pls, rep["plinths"]))

    def test_joint_is_not_an_end(self):                      # rule 10: one continuous plinth across a joint
        pls, rep = _right(_one(), _scene(joint=200))
        self.assertEqual(len(pls), 1, rep)
        self.assertTrue(236 <= pls[0][1][0] <= 244, (pls, rep["plinths"]))
        self.assertLessEqual(pls[0][0][0], 104)


if __name__ == "__main__":
    unittest.main()
