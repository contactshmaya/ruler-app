__version__ = "T9q"
"""engine/plinth.py T9q r4 border_run_on (ruler-app T-143, owner's high-angle demo points 5, 6): where the front
beyond a plinth's end is cut by the photo edge (its bottom edge on the photo frame, so its own run is refused as
outside the photo), the plinth runs on under it to its visible end - the photo frame, or where the band leaves the
plinth's colour - instead of stopping flush at that front as at an appliance. Synthetic pictures (CI) plus the owner's
high-angle photo, read in place from the git-ignored ruler-app data folder (skipped when absent)."""
import json
import os
import sys
import unittest

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import harness  # noqa: E402,F401  (the app bridge)
from engine import plinth as PL  # noqa: E402
from engine.rulepack import load_pack  # noqa: E402
from engine.quads import quads  # noqa: E402

OWN = os.environ.get("RULER_OWN_DATA", r"C:\DIR\AIDIR\ruler-app\data\own-kitchen")
PHOTO = os.path.join(OWN, "demo-tests", "2026-12-27_high-angle", "photo_chat-copy.jpg")
AGENT = os.path.join(OWN, "bench_d42", "t139", "hiangle_agent_map.json")


def _spec(c_bottom=419):
    """Doors A (x 100-300) and B (300-500) on the line y 300; door C (500-599) beyond B, its bottom on c_bottom
    (419 = the photo's bottom row: cut by the photo edge)."""
    lines = {"T": [[0, 100], [600, 100]], "BOT": [[0, 300], [600, 300]], "CB": [[0, c_bottom], [600, c_bottom]],
             "V100": [[100, 50], [100, 420]], "V300": [[300, 50], [300, 420]], "V500": [[500, 50], [500, 420]],
             "V599": [[599, 50], [599, 420]]}
    fronts = [{"id": "A", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V300", "BOT", "V100"]},
              {"id": "B", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V500", "BOT", "V300"]},
              {"id": "C", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V599", "CB", "V500"]}]
    return {"lines": lines, "fronts": fronts}


def _scene(plinth_to=600, c_door_to=300):
    img = np.full((420, 600, 3), 200, np.uint8)
    img[330:] = 170                                    # floor
    img[100:300, 100:500] = 150                        # doors A, B
    img[100:c_door_to, 502:600] = 150                  # door C (to 300: on a plinth; to 330: down to the floor)
    img[300:330, 100:plinth_to] = 70                   # plinth
    return img


def _plinth(new):
    Q = quads(new)
    (q,) = [Q[f["id"]] for f in new["fronts"] if f.get("type") == "plinth"]
    return q


class BorderRunOnSyntheticTest(unittest.TestCase):
    def setUp(self):
        self.pack = load_pack("kitchens")["plinth_rule"]

    def test_pack_turns_it_on(self):
        self.assertIs(self.pack.get("border_run_on"), True)

    def test_runs_on_under_the_cut_front_to_the_frame(self):     # owner points 5, 6
        new, rep = PL.add_plinths(_spec(), _scene(), self.pack)
        q = _plinth(new)
        self.assertGreaterEqual(q[1][0], 595.0, q)                # was flush at C, x 500
        e = rep["plinths"][0]["ends"][1]
        self.assertEqual((e["end_type"], e["run_on"]), ("frame", "frame"), e)

    def test_stops_at_the_visible_end(self):                     # the band turns to floor at x 540
        new, rep = PL.add_plinths(_spec(), _scene(plinth_to=540), self.pack)
        q = _plinth(new)
        self.assertLessEqual(abs(q[1][0] - 540.0), 3.0, q)

    def test_off_stays_flush(self):                              # the switch: off = the T9q r3 behaviour
        new, rep = PL.add_plinths(_spec(), _scene(), dict(self.pack, border_run_on=False))
        self.assertLessEqual(abs(_plinth(new)[1][0] - 500.0), 1.0)

    def test_a_front_down_to_the_floor_still_stops_it(self):     # not cut by the photo edge: flush as before
        new, rep = PL.add_plinths(_spec(330), _scene(c_door_to=330), self.pack)
        self.assertLessEqual(abs(_plinth(new)[1][0] - 500.0), 1.0)
        self.assertEqual(rep["plinths"][0]["ends"][1]["end_type"], "appliance")


@unittest.skipUnless(os.path.exists(PHOTO) and os.path.exists(AGENT), "owner's high-angle photo not on this machine")
class HighAnglePhotoRunOnTest(unittest.TestCase):
    """T-139 points 5, 6 on the owner's photo (agent map from the T-139 run, $0): the last door B11's bottom is the
    photo border, so the sink-run plinth stopped flush at B10 / B11 (x ~1527); it now runs on to the photo frame."""

    @classmethod
    def setUpClass(cls):
        from engine.map_post import post_map
        img = cv2.imread(PHOTO)
        with open(AGENT, encoding="utf-8") as fh:
            agent = json.load(fh)
        cls.new, rep = post_map(agent, img, load_pack("kitchens"))
        cls.pr = next(s for s in rep["steps"] if s.get("rule") == "plinth_rule")
        cls.H, cls.W = img.shape[:2]

    def test_sink_run_reaches_the_photo_frame(self):
        pl = next(p for p in self.pr["plinths"] if p["parts"][0] == "B6")
        e = pl["ends"][1]
        self.assertEqual(e.get("end_type"), "frame", e)
        self.assertEqual(e.get("beyond"), "front B11 cut by the photo edge", e)
        q = quads(self.new)["PL4"]
        self.assertGreaterEqual(q[1][0], 1590.0, q)               # was 1527 (flush at B10 / B11)
        self.assertGreaterEqual(q[1][1], self.H - 6.0, q)         # its top line reaches the photo's bottom edge


if __name__ == "__main__":
    unittest.main()
