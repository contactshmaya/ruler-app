__version__ = "T9l"
"""engine/plinth.py T9l (T-083: owner review of the T9j sheet, output/T9j_plinth_fixes_20261221/review/QUESTIONS.md,
points 5 and 6 on own_075348) on synthetic pictures: the end at a door ajar in front follows the door's real edge
where the door's face over the plinth is in shade (a different shade from the door strip above), so the plinth's
corner is hidden under the door; a kept end next to an object on the floor stops at the plinth's own colour edge,
not a few px past it on the cabinet's line. Each test fails on the T9k code (36d5bda). T9l r3 (T-085 r2, D-245): under
an open cabinet the plinth continues when the photo shows plinth in the band (one pass), and a cavity gets none."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import harness  # noqa: E402,F401  (the app bridge, T-085)
from engine import plinth as PL  # noqa: E402
from engine.quads import quads  # noqa: E402  (ruler-app copy, T-085: Ruler imports tools.quads)

T9K = {"enabled": True, "end_rules": True, "seam_gap_keep": True, "ajar_door_ends": True, "reach_object": True,
       "tall_by_neighbour": True, "wall_line": True, "corner_top": True, "corner_bay": True}
T9L_A = dict(T9K, ajar_nearest=True, end_colour_trim=True)                     # T9l faa8fff
T9L = dict(T9L_A, end_seam=True)


def _pl(spec):
    Q = quads(spec)
    return [Q[f["id"]] for f in spec["fronts"] if f.get("type") == "plinth"]


def _spec(ajar=True, left=100):
    lines = {"T": [[0, 100], [600, 100]], "BOT": [[0, 300], [600, 300]], "VL": [[left, 50], [left, 400]],
             "V250": [[250, 50], [250, 400]], "V350": [[350, 50], [350, 400]]}
    fr = [{"id": "A", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V250", "BOT", "VL"]},
          {"id": "B", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V350", "BOT", "V250"]}]
    if ajar:
        fr[1]["state"] = "ajar"
    return {"lines": lines, "fronts": fr}


def _x_at(q, y, side):
    a, b = (q[1], q[2]) if side == "r" else (q[0], q[3])
    return a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])


class T9lTest(unittest.TestCase):
    def test_ajar_end_on_the_shaded_door_edge(self):       # owner T9j crop 5 (own_075348): hidden under the door
        img = np.full((420, 600, 3), 200, np.uint8)
        img[335:, :] = 170                                # floor
        img[100:300, 100:350] = 150                       # doors
        img[300:335, 100:350] = 70                        # plinth
        img[100:300, 250:350] = 235                       # the open door B (its strip above the plinth) ...
        edge = lambda y: 270 + (y - 300) * 20 / 35        # noqa: E731  ... its edge over the plinth leans right
        for y in range(300, 420):
            e = int(round(edge(y)))
            img[y, e:360] = 235
            img[y, e:e + 30] = 205                        # the door's face in shade near its edge (dE 30 from 235)
        for cfg, ok in ((T9K, False), (T9L, True)):
            new, rep = PL.add_plinths(_spec(), img, cfg)
            q = _pl(new)[0]
            near = all(abs(_x_at(q, y, "r") - edge(y)) <= 2 for y in (303, 331))
            self.assertEqual(near, ok, (cfg, q, rep["plinths"]))

    def test_kept_end_stops_at_the_plinth_colour(self):    # owner T9j crop 6 (own_075348): minor overrun on the left
        img = np.full((420, 600, 3), 200, np.uint8)
        img[335:, :] = 170                                # floor
        img[100:300, 100:350] = 150                       # doors
        img[300:335, 103:350] = 70                        # plinth, 3 px set back from the cabinet side at x 100
        img[50:420, 60:103] = 20                          # a dark appliance down to the floor beside it
        for cfg, ok in ((T9K, False), (T9L, True)):
            new, rep = PL.add_plinths(_spec(ajar=False), img, cfg)
            q = _pl(new)[0]
            near = all(abs(_x_at(q, y, "l") - 103) <= 1 for y in (303, 331))
            self.assertEqual(near, ok, (cfg, q, rep["plinths"]))

    def test_end_at_the_seam_before_a_like_coloured_kick(self):  # owner's eye on T9l crop 5 (own_075418 PL2 right)
        """The appliance's own kick panel has nearly the plinth's colour; a dark seam is the plinth's end. The end
        stops at the seam (<= 2 px past it), not on the kick panel."""
        img = np.full((420, 600, 3), 200, np.uint8)
        img[360:, :] = 170                                # floor
        img[100:300, 100:350] = 150                       # doors
        img[300:360, 100:350] = 70                        # plinth (60 px: the trim window is 0.15 x that)
        img[50:420, 60:100] = 20                          # a dark appliance down to the floor ...
        img[300:360, 98:104] = 74                         # ... its kick panel, nearly the plinth's colour, to x 104
        img[300:360, 104:106] = 25                        # the seam between them (centre x 105)
        for cfg, ok in ((T9L_A, False), (T9L, True)):
            new, rep = PL.add_plinths(_spec(ajar=False), img, cfg)
            q = _pl(new)[0]
            near = all(104 <= _x_at(q, y, "l") <= 107 for y in (308, 352))
            self.assertEqual(near, ok, (cfg, q, rep["plinths"]))
    # D-245 (owner 2026-12-24, replaces T9f rule 1 for open cabinets; a rule change, not a loosening): under an open
    # cabinet / bay the photo decides. Same picture as T9g's test_no_plinth_under_an_open_cabinet (that test keeps the
    # T9g switch-off behaviour on DEFAULTS; the pack turns open_bay_band on).
    def _open_cabinet(self, band_under_bay):
        s = {"lines": {"T": [[0, 100], [600, 100]], "BOT": [[0, 300], [600, 300]], "V100": [[100, 50], [100, 400]],
                       "V400": [[400, 50], [400, 400]]},
             "fronts": [{"id": "A", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V400", "BOT", "V100"]}]}
        img = np.full((420, 600, 3), 215, np.uint8)
        img[335:, :] = 170
        img[100:300, 100:400] = 150
        img[100:300, 100:190] = 20                                # open cabinet: dark inside, no door
        img[300:335, 100:400] = 70                                # the plinth band
        if not band_under_bay:
            img[300:335, 100:190] = 20                            # a cavity: dark inside down to the floor, no plinth
        return s, img

    def test_plinth_continues_under_an_open_bay(self):     # D-245 (sh08 t7): plinth in the band -> it goes on
        s, img = self._open_cabinet(True)
        new, rep = PL.add_plinths(s, img, dict(T9L, open_bay_band=True))
        (q,) = _pl(new)
        self.assertLess(q[0][0], 110, (q, rep["plinths"]))        # one pass: under the open cabinet too
        self.assertIn("open_bay", rep["plinths"][0]["ends"][0])   # flagged: a probable missing door
        again, rep2 = PL.add_plinths(new, img, dict(T9L, open_bay_band=True))
        self.assertEqual(again, new)                              # a second pass adds nothing
        (q0,) = _pl(PL.add_plinths(s, img, T9L)[0])
        self.assertGreater(q0[0][0], 185)                         # switch off: the T9g stop at the open cabinet

    def test_no_plinth_under_a_cavity(self):               # D-245: no plinth in the band -> a cavity, none later
        s, img = self._open_cabinet(False)
        new, rep = PL.add_plinths(s, img, dict(T9L, open_bay_band=True))
        for q in _pl(new):
            self.assertGreater(min(p[0] for p in q), 185, (q, rep["plinths"]))


if __name__ == "__main__":
    unittest.main()
