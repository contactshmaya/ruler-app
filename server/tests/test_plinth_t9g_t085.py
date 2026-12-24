__version__ = "T9h"
"""engine/plinth.py T9g (owner review of the T9f sheets, OUTPUT T9f_plinth_vertical_20261220/OWNER_REVIEW_20261220.md
rules 1-6) on synthetic pictures: no plinth across a dishwasher opening (1), the end where the plinth's colour stops
at a dark void (2), one corner joint shared at top and bottom (3), the corner from the plinth's own floor lines, not
the cabinet corner (6), no plinth on a map line that shows no edge."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import harness  # noqa: E402,F401  (the app bridge, T-085)
from engine import plinth as PL  # noqa: E402
from engine.quads import quads  # noqa: E402  (ruler-app copy, T-085: Ruler imports tools.quads)

ON = {"enabled": True}


def _pl(spec):
    Q = quads(spec)
    return {f["id"]: Q[f["id"]] for f in spec["fronts"] if f.get("type") == "plinth"}


def _row(img_fn=None, extra=None):
    lines = {"T": [[0, 100], [600, 100]], "BOT": [[0, 300], [600, 300]]}
    fronts = []
    for fid, x0, x1 in (("A", 100, 250), ("B", 350, 500)):
        lines.setdefault(f"V{x0}", [[x0, 50], [x0, 400]])
        lines.setdefault(f"V{x1}", [[x1, 50], [x1, 400]])
        fronts.append({"id": fid, "type": "front", "kind": "door", "group": "B",
                       "sides": ["T", f"V{x1}", "BOT", f"V{x0}"]})
    return {"lines": lines, "fronts": fronts}


class T9gTest(unittest.TestCase):
    def test_no_plinth_across_a_dishwasher_opening(self):    # rule 1
        s = _row()
        s["lines"]["V250"], s["lines"]["V350"] = [[250, 50], [250, 400]], [[350, 50], [350, 400]]
        s["lines"]["DWB"] = [[0, 315], [600, 315]]
        s["fronts"].append({"id": "DW", "type": "appliance", "kind": "appliance", "group": "B",
                            "sides": ["T", "V350", "DWB", "V250"]})
        img = np.full((420, 600, 3), 215, np.uint8)
        img[335:, :] = 170
        img[100:300, 100:500] = 150
        img[100:315, 250:350] = 200
        img[300:335, 100:500] = 70
        img[300:315, 250:350] = 200
        img[315:335, 250:350] = 15                                # an opening: dark void under the dishwasher
        new, rep = PL.add_plinths(s, img, ON)
        pl = sorted(_pl(new).values(), key=lambda q: q[0][0])
        self.assertEqual(len(pl), 2, rep)
        self.assertLessEqual(pl[0][1][0], 253)
        self.assertGreaterEqual(pl[1][0][0], 347)

    def test_end_where_the_plinth_colour_stops(self):        # rule 2: a dark void at the cabinet edge
        s = _row()
        s["fronts"] = s["fronts"][:1]
        s["fronts"][0]["sides"] = ["T", "V250", "BOT", "V100"]
        img = np.full((420, 600, 3), 215, np.uint8)
        img[335:, :] = 170
        img[100:300, 100:250] = 150
        img[300:335, 100:250] = 110
        img[300:335, 225:262] = 15                                # black void under the last 25 px
        new, rep = PL.add_plinths(s, img, dict(ON, void_dl=12.0))   # void trim is off by default (T9g full run)
        (q,) = _pl(new).values()
        self.assertTrue(220 <= q[1][0] <= 229, (q, rep["plinths"]))
        self.assertEqual(rep["plinths"][0]["ends"][1]["action"], "void")

    def test_corner_joint_shared_top_and_bottom(self):       # rules 3, 6
        # left run's door bottom ends 4 px higher at the corner than the right run's: tops must still meet
        img = np.full((520, 600, 3), 215, np.uint8)
        ys = np.arange(520)[:, None]
        xs = np.arange(600)[None]
        bot = np.where(xs < 300, 300 - 0.2 * (xs - 300), 300 + 0.2 * (xs - 300))
        img[ys >= bot + 30] = 170
        img[(ys >= bot) & (ys < bot + 30)] = 70
        img[(ys < bot) & (ys > bot - 200) & (xs >= 100) & (xs <= 500)] = 150
        lines = {"TL": [[0, 60], [600, 60]], "BL": [[100, 336], [300, 296]], "BR": [[300, 300], [500, 340]],
                 "V100": [[100, 20], [100, 500]], "V280": [[280, 20], [280, 500]], "V284": [[284, 20], [284, 500]],
                 "V500": [[500, 20], [500, 500]]}
        s = {"lines": lines, "fronts": [
            {"id": "L", "type": "front", "kind": "door", "group": "B", "sides": ["TL", "V280", "BL", "V100"]},
            {"id": "R", "type": "front", "kind": "door", "group": "B", "sides": ["TL", "V500", "BR", "V284"]}]}
        new, rep = PL.add_plinths(s, img, dict(ON, end_reach=0.0, end_trim=0.0))
        a, b = sorted(_pl(new).values(), key=lambda q: q[:, 0].min())
        self.assertTrue(np.allclose(a[1], b[0], atol=0.6), (a, b))     # shared top point
        self.assertTrue(np.allclose(a[2], b[3], atol=0.6), (a, b))     # shared bottom point
        self.assertAlmostEqual(a[1][0], 300, delta=3)                  # the plinths' floor turn, not the cabinet
        self.assertAlmostEqual(a[1][0], a[2][0], delta=0.5)            # line at 280/284 (rule 6), vertical

    def test_hidden_plinth_not_forced_into_the_corner(self):  # rule 3 clarified
        img = np.full((520, 600, 3), 215, np.uint8)
        ys = np.arange(520)[:, None]
        xs = np.arange(600)[None]
        bot = np.where(xs < 300, 300 - 0.2 * (xs - 300), 300 + 0.2 * (xs - 300))
        img[ys >= bot + 30] = 170
        img[(ys >= bot) & (ys < bot + 30)] = 70
        img[(ys < bot) & (ys > bot - 200) & (xs >= 100) & (xs <= 500)] = 150
        img[40:350, 300:360] = 30                                 # an appliance in front hides the right plinth's start
        lines = {"TL": [[0, 60], [600, 60]], "BL": [[100, 340], [300, 300]], "BR": [[300, 300], [500, 340]],
                 "V100": [[100, 20], [100, 500]], "V290": [[290, 20], [290, 500]], "V310": [[310, 20], [310, 500]],
                 "V500": [[500, 20], [500, 500]], "OT": [[0, 40], [600, 40]], "OB": [[0, 350], [600, 350]],
                 "V300": [[300, 20], [300, 500]], "V360": [[360, 20], [360, 500]]}
        s = {"lines": lines, "fronts": [
            {"id": "L", "type": "front", "kind": "door", "group": "B", "sides": ["TL", "V290", "BL", "V100"]},
            {"id": "R", "type": "front", "kind": "door", "group": "B", "sides": ["TL", "V500", "BR", "V310"]},
            {"id": "OV", "type": "appliance", "kind": "appliance", "group": "T", "sides": ["OT", "V360", "OB", "V300"]}]}
        new, rep = PL.add_plinths(s, img, dict(ON, end_reach=0.0))
        a, b = sorted(_pl(new).values(), key=lambda q: q[:, 0].min())
        self.assertAlmostEqual(a[1][0], 300, delta=3, msg=(a, b, rep.get("plinths")))   # visible one: at the joint
        self.assertGreaterEqual(b[0][0], 308, (a, b, rep.get("plinths")))               # hidden one: not extended

    def test_skewed_map_line_is_realigned_not_dropped(self):   # T9h: owner - never drop, re-align (hp04 t7, sh08 t7)
        img = np.full((420, 600, 3), 170, np.uint8)
        img[60:300, 100:500] = 150                                # doors, their real bottom at y = 300
        img[300:335, 100:500] = 70                                # plinth band
        q = np.array([[100, 60], [500, 60], [500, 318], [100, 290]], float)   # agent's skewed bottom line
        run = [{"q": q, "h": 245.0, "f": {"id": "A"}}]
        c = dict(PL.DEFAULTS)
        top = PL.realign_top(run, PL.work_image(img, c["image"]), np.zeros(img.shape[:2], bool), c)
        self.assertIsNotNone(top)
        self.assertAlmostEqual(top[0][1], 300, delta=3)
        self.assertAlmostEqual(top[1][1], 300, delta=3)

    def test_plinth_kept_when_no_edge_found(self):            # T9h: never dropped for "no edge"
        s = _row()
        img = np.full((420, 600, 3), 170, np.uint8)               # faint band (a tile joint / shading, step 7 L)
        img[304:338, 100:500] = 163
        new, rep = PL.add_plinths(s, img, ON)
        self.assertEqual(len(_pl(new)), 2, rep)
        self.assertTrue(all(r.get("realigned") for r in rep["runs"] if r.get("accepted")), rep["runs"])

    def test_no_plinth_under_an_open_cabinet(self):           # rule 1: a void / open cabinet above the end
        s = _row()
        s["fronts"] = s["fronts"][:1]
        s["lines"]["V400"] = [[400, 50], [400, 400]]
        s["fronts"][0]["sides"] = ["T", "V400", "BOT", "V100"]
        img = np.full((420, 600, 3), 215, np.uint8)
        img[335:, :] = 170
        img[100:300, 100:400] = 150
        img[100:300, 100:190] = 20                                # open cabinet: dark inside, no door
        img[300:335, 100:400] = 70                                # the plinth band itself runs on below it
        new, rep = PL.add_plinths(s, img, ON)
        (q,) = _pl(new).values()
        self.assertTrue(185 <= q[0][0] <= 205, (q, rep["plinths"]))
        self.assertEqual(rep["plinths"][0]["ends"][0]["action"], "open_cabinet")
        new0, _ = PL.add_plinths(s, img, dict(ON, open_de=0))
        (q0,) = _pl(new0).values()
        self.assertLess(q0[0][0], 110)                            # switch off: T9f end

    def test_switches_give_t9f(self):
        c = dict(PL.DEFAULTS)
        self.assertTrue(c["appliance_breaks_run"] and c["shared_joint"] and c["line_guard"])


if __name__ == "__main__":
    unittest.main()
