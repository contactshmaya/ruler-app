__version__ = "T9f"
"""engine/plinth.py T9f (owner review of the T9e sheets, OUTPUT T9e_plinth_geometry_20261219/OWNER_REVIEW_20261220.md
rules 1-4) on synthetic pictures with exact truth: short ends and corner joints vertical (1, 2), corners at any angle
(2), stop at an object in front and at a crossing plinth (3), top and bottom parallel as far as perspective allows (4)."""
import os
import sys
import unittest

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import harness  # noqa: E402,F401  (the app bridge, T-085)
from engine import plinth as PL  # noqa: E402
from engine.quads import quads  # noqa: E402  (ruler-app copy, T-085: Ruler imports tools.quads)
from vendor.yuval.agent.tools import validate  # noqa: E402  (Yuval's agent copy of his tools.validate)

ON = {"enabled": True}


def _pl(spec):
    Q = quads(spec)
    return {f["id"]: Q[f["id"]] for f in spec["fronts"] if f.get("type") == "plinth"}


def _corner_scene(k_left, k_right):
    """Left wall run slanting down to a corner at x 300, right wall run slanting from it (slopes k_left / k_right:
    two different angles = a kitchen that is not square). Cabinet side lines are image verticals."""
    img = np.full((520, 600, 3), 215, np.uint8)
    yl = lambda x: 300 + k_left * (x - 300)                  # noqa: E731  door bottom, left run (300 at the corner)
    yr = lambda x: 300 + k_right * (x - 300)                 # noqa: E731
    ys = np.arange(520)[:, None]
    xs = np.arange(600)[None]
    bot = np.where(xs < 300, yl(xs), yr(xs))
    img[ys >= bot + 30] = 170
    img[(ys >= bot) & (ys < bot + 30)] = 70
    img[(ys < bot) & (ys > bot - 200) & (xs >= 100) & (xs <= 500)] = 150
    lines = {"TL": [[0, 60], [600, 60]], "BL": [[100, yl(100)], [300, yl(300)]],
             "BR": [[300, yr(300)], [500, yr(500)]], "V100": [[100, 20], [100, 500]],
             "V290": [[290, 20], [290, 500]], "V310": [[310, 20], [310, 500]], "V500": [[500, 20], [500, 500]]}
    s = {"lines": lines, "fronts": [
        {"id": "L", "type": "front", "kind": "door", "group": "B", "sides": ["TL", "V290", "BL", "V100"]},
        {"id": "R", "type": "front", "kind": "door", "group": "B", "sides": ["TL", "V500", "BR", "V310"]}]}
    return s, img


class T9fGeometryTest(unittest.TestCase):
    def _corner(self, k_left, k_right):
        s, img = _corner_scene(k_left, k_right)
        new, rep = PL.add_plinths(s, img, ON)
        pl = _pl(new)
        self.assertEqual(len(pl), 2, rep)
        a, b = sorted(pl.values(), key=lambda q: q[:, 0].min())
        fa, fb = (f for f in sorted((f for f in new["fronts"] if f.get("type") == "plinth"),
                                    key=lambda f: _pl(new)[f["id"]][:, 0].min()))
        self.assertEqual(fa["sides"][1], fb["sides"][3], "one shared joint line")
        for x in (a[1][0], a[2][0], b[0][0], b[3][0]):            # the joint: vertical, at the floor's turn (x 300)
            self.assertAlmostEqual(x, 300, delta=2.0, msg=(a, b))
        self.assertAlmostEqual(a[0][0], a[3][0], delta=0.5)       # free short ends vertical (rule 1)
        self.assertAlmostEqual(b[1][0], b[2][0], delta=0.5)
        self.assertEqual(validate(new, img.shape)[0], [])
        return a, b

    def test_square_corner_joint_is_vertical(self):             # rules 1, 2
        self._corner(-0.2, 0.2)

    def test_corner_at_another_angle(self):                     # rule 2: not always 90 degrees
        self._corner(-0.12, 0.35)

    def test_free_ends_vertical_on_a_sloping_run(self):         # rule 1: not at 90 degrees to the plinth
        s, img = _corner_scene(-0.3, 0.3)
        s["fronts"] = s["fronts"][:1]                             # the left run alone
        new, rep = PL.add_plinths(s, img, dict(ON, end_reach=0.0, end_trim=0.0))
        (q,) = _pl(new).values()
        self.assertAlmostEqual(q[0][0], q[3][0], delta=0.5, msg=q)
        self.assertAlmostEqual(q[1][0], q[2][0], delta=0.5, msg=q)
        self.assertAlmostEqual(q[0][0], 100, delta=2)             # on the cabinet line

    def test_stops_at_an_object_in_front(self):                 # rule 3: a refrigerator in front of the plinth
        img = np.full((420, 600, 3), 215, np.uint8)
        img[335:, :] = 170
        img[100:300, 100:500] = 150
        img[300:335, 100:500] = 70
        img[60:400, 60:170] = 25                                  # fridge (not in the map) covers x 100-170
        lines = {"T": [[0, 100], [600, 100]], "BOT": [[0, 300], [600, 300]],
                 "V100": [[100, 50], [100, 400]], "V300": [[300, 50], [300, 400]], "V500": [[500, 50], [500, 400]]}
        s = {"lines": lines, "fronts": [
            {"id": "A", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V300", "BOT", "V100"]},
            {"id": "B", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V500", "BOT", "V300"]}]}
        new, rep = PL.add_plinths(s, img, ON)
        (q,) = _pl(new).values()
        self.assertTrue(167 <= q[0][0] <= 176, (q, rep["plinths"]))
        self.assertEqual(rep["plinths"][0]["ends"][0]["action"], "object_in_front")
        self.assertAlmostEqual(q[1][0], 500, delta=3)

    def test_never_runs_past_a_crossing_plinth(self):           # rule 3
        c = dict(PL.DEFAULTS, **ON)
        a = PL._Pl({"top": [[0, 300], [400, 300]], "floor": [[0, 330], [400, 330]], "parts": ["A"]}, 300)
        b = PL._Pl({"top": [[380, 250], [460, 350]], "floor": [[350, 270], [430, 370]], "parts": ["B"]}, 300)
        PL._crossing_trim([a, b], c)
        qa, qb = PL._quad_of(a), PL._quad_of(b)
        for pl, other, side in ((a, qb, 1), (b, qa, 0)):           # no end lies inside the other plinth any more
            m = (pl.top(pl.s[side]) + pl.floor(pl.s[side])) / 2
            self.assertLess(cv2.pointPolygonTest(other, (float(m[0]), float(m[1])), False), 0, (pl.s, pl.ends))
        self.assertEqual(a.s[0], 0.0)                              # the far ends stay
        self.assertGreater(a.s[1], 300)
        self.assertIn("crossing", (a.ends[1]["action"], b.ends[0]["action"]))

    def test_parallel_within_perspective(self):                 # rule 4
        self.assertTrue(PL._parallel(np.array(30.0), np.array(26.0), 0.85, PL.DEFAULTS))
        self.assertFalse(PL._parallel(np.array(42.7), np.array(4.7), 0.84, PL.DEFAULTS))   # sh08 t7 in T9e
        self.assertTrue(PL._parallel(np.array(42.7), np.array(4.7), 0.84, dict(PL.DEFAULTS, parallel_tol=None)))

    def test_t9e_ends_switch(self):                             # vertical_ends off = T9e ends (perpendicular)
        s, img = _corner_scene(-0.3, 0.3)
        s["fronts"] = s["fronts"][:1]
        new, rep = PL.add_plinths(s, img, dict(ON, vertical_ends=False, end_reach=0.0, end_trim=0.0))
        (q,) = _pl(new).values()
        self.assertGreater(abs(q[0][0] - q[3][0]), 3, q)


if __name__ == "__main__":
    unittest.main()
