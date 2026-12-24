__version__ = "T9j"
"""engine/plinth.py T9j (owner review of the T9i sheet, output/T9i_plinth_ends_20261221/review/QUESTIONS.md) on
synthetic pictures: the floor line stays on the thin dark plinth-floor gap (not the end of the shadow under it); a
door standing ajar in front ends the plinth at its edge; an open end runs on past the cabinet side, in the plinth's
colour, to an object standing on the floor (the corner); a base-row front next to a much taller touching column is a
tall unit."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import harness  # noqa: E402,F401  (the app bridge, T-082)
from engine import plinth as PL  # noqa: E402
from engine.quads import quads  # noqa: E402  (ruler-app copy, T-082: Ruler imports tools.quads)

ON = {"enabled": True, "end_rules": True, "seam_gap_keep": True, "ajar_door_ends": True, "reach_object": True,
      "tall_by_neighbour": True}


def _pl(spec):
    Q = quads(spec)
    return {f["id"]: Q[f["id"]] for f in spec["fronts"] if f.get("type") == "plinth"}


def _spec(right=250, ajar=False):
    lines = {"T": [[0, 100], [600, 100]], "BOT": [[0, 300], [600, 300]],
             "V100": [[100, 50], [100, 400]], "V250": [[250, 50], [250, 400]], "VR": [[right, 50], [right, 400]]}
    fr = [{"id": "A", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V250", "BOT", "V100"]}]
    if right != 250:
        fr.append({"id": "B", "type": "front", "kind": "door", "group": "B", "sides": ["T", "VR", "BOT", "V250"]})
        if ajar:
            fr[-1]["state"] = "ajar"
    return {"lines": lines, "fronts": fr}


class T9jTest(unittest.TestCase):
    def test_floor_stays_on_the_dark_gap(self):          # owner T9i crop 7: never down onto the floor's shadow edge
        img = np.full((420, 600, 3), 200, np.uint8)
        img[100:300, 100:250] = 150                       # doors
        img[300:340, 100:250] = 110                       # plinth
        img[340:342, 100:250] = 40                        # the plinth-floor gap
        img[342:350, 100:250] = 85                        # the shadow on the floor under it
        for cfg in (ON, dict(ON, seam_gap_keep=False)):
            new, rep = PL.add_plinths(_spec(), img, cfg)
            pl = list(_pl(new).values())
            self.assertEqual(len(pl), 1, rep)
            if cfg["seam_gap_keep"]:
                self.assertTrue(339 <= pl[0][3][1] <= 343 and 339 <= pl[0][2][1] <= 343, (pl, rep["runs"]))

    def test_ajar_door_ends_the_plinth(self):             # owner T9i crop 7: the plinth is never painted over the door
        img = np.full((420, 600, 3), 200, np.uint8)
        img[335:, :] = 170                                # floor
        img[100:300, 100:350] = 150                       # doors
        img[300:335, 100:350] = 70                        # plinth
        img[100:300, 250:350] = 235                       # the open door B ...
        for y in range(300, 420):                         # ... hangs in front of the band, its edge leaning right
            img[y, 290 + (y - 300) * 20 // 35:360] = 235
        new, rep = PL.add_plinths(_spec(350, ajar=True), img, ON)
        pl = list(_pl(new).values())
        self.assertEqual(len(pl), 1, rep)
        e = rep["plinths"][0]["ends"][1]
        self.assertEqual(e.get("end_type"), "door_in_front", e)
        self.assertTrue(286 <= pl[0][1][0] <= 296, pl)    # top right corner at the door's edge
        self.assertTrue(304 <= pl[0][2][0] <= 314, pl)    # bottom right corner follows the leaning edge
        new2, rep2 = PL.add_plinths(_spec(350, ajar=False), img, ON)
        self.assertNotEqual(rep2["plinths"][0]["ends"][1].get("end_type"), "door_in_front")

    def test_open_end_reaches_the_object(self):           # owner T9i crop 4: to the corner, not short of it
        img = np.full((420, 600, 3), 200, np.uint8)
        img[335:, :] = 66                                 # floor, nearly the plinth's colour (the walk cannot tell)
        img[100:300, 100:250] = 150                       # doors
        img[300:335, 100:272] = 60                        # plinth, on past the cabinet side to x 272
        img[100:300, 250:] = 230                          # a tall side panel beyond the cabinet side ...
        img[300:420, 272:] = 230                          # ... standing on the floor from x 272
        new, rep = PL.add_plinths(_spec(), img, ON)
        pl = list(_pl(new).values())
        e = rep["plinths"][0]["ends"][1]
        self.assertEqual(e.get("end_type"), "object", e)
        self.assertTrue(268 <= pl[0][1][0] <= 275, (pl, e))
        new, rep = PL.add_plinths(_spec(), img, dict(ON, reach_object=False))
        self.assertEqual(rep["plinths"][0]["ends"][1].get("end_type"), "set_back")

    def test_tall_by_touching_neighbour(self):            # bs07 old: a tower labelled base row
        q = lambda x0, x1, yt: np.array([[x0, yt], [x1, yt], [x1, 600], [x0, 600]], float)  # noqa: E731
        rows = [{"f": {"id": "T", "type": "front"}, "q": q(0, 100, 0), "h": 600.0, "cut": False},
                {"f": {"id": "B", "type": "front"}, "q": q(100, 300, 380), "h": 220.0, "cut": False},
                {"f": {"id": "C", "type": "front"}, "q": q(300, 500, 370), "h": 230.0, "cut": False}]
        c = dict(PL.DEFAULTS, tall_by_neighbour=True)
        PL._tall_by_neighbour(rows, c)
        self.assertEqual(rows[0].get("tall_by_neighbour"), "B")
        self.assertAlmostEqual(rows[0]["h"], 600.0 * c["tall_base_share"])
        self.assertIsNone(rows[1].get("tall_by_neighbour"))
        self.assertIsNone(rows[2].get("tall_by_neighbour"))


if __name__ == "__main__":
    unittest.main()
