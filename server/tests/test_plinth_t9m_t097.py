__version__ = "T9m"
"""engine/plinth.py T9m (T-097, own_hob_low: the plinth under the open shelf bay and under the end panel W1) on
synthetic pictures. The light changes steadily along a run, so the plinth's colour at one end differs from the run's
median colour by more than end_de, while the floor directly under it still differs clearly. The walk outward judges
each step against the plinth's colour just inside the end (followed as the walk goes on) and the floor directly under
the band (end_local_colour); end_de, the seam test, end_reach and end_gap_steps are unchanged. Each test fails on the
T9l code (0ec1d5a)."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import harness  # noqa: E402,F401  (the app bridge, T-085)
from engine import plinth as PL  # noqa: E402
from engine.quads import quads  # noqa: E402  (ruler-app copy, T-097: Ruler imports tools.quads)

T9L = {"enabled": True, "end_rules": True, "seam_gap_keep": True, "ajar_door_ends": True, "reach_object": True,
       "tall_by_neighbour": True, "wall_line": True, "corner_top": True, "corner_bay": True, "ajar_nearest": True,
       "end_colour_trim": True, "end_seam": True, "open_bay_band": True}
T9M = dict(T9L, end_local_colour=True)


def _pl(spec):
    Q = quads(spec)
    return [Q[f["id"]] for f in spec["fronts"] if f.get("type") == "plinth"]


def _spec():
    lines = {"T": [[0, 100], [700, 100]], "BOT": [[0, 300], [700, 300]], "V100": [[100, 50], [100, 400]],
             "V400": [[400, 50], [400, 400]]}
    return {"lines": lines, "fronts": [{"id": "A", "type": "front", "kind": "door", "group": "B",
                                        "sides": ["T", "V400", "BOT", "V100"]}]}


def _graded(x0, x1, v0, v1):
    return np.clip(np.round(v0 + (np.arange(x0, x1) - x0) * (v1 - v0) / (x1 - x0)), 0, 255).astype(np.uint8)


def _picture(band_to=520, light=True):
    """Doors x 100-400 over a plinth band (y 300-335) that runs on to band_to past the run's end (an open shelf bay
    above it, no map part). With light, the band and the floor both brighten from left to right (a lamp on the right):
    band grey 60 -> 150 over x 100-700, the floor always 30 lighter. Past band_to the band is floor."""
    img = np.full((420, 700, 3), 215, np.uint8)
    img[100:300, 100:400] = 175                       # doors
    img[100:300, 400:band_to] = 90                    # the open bay's inside above the band
    v0, v1 = (60, 150) if light else (100, 100)
    band = _graded(0, 700, v0 - (100 - 0) * (v1 - v0) / 600, v1)
    for y in range(300, 335):
        img[y, :, :] = band[:, None]
    for y in range(335, 420):
        img[y, :, :] = np.clip(band.astype(int) + 30, 0, 255)[:, None]
    img[300:335, band_to:] = img[340, band_to:]       # no plinth past band_to: the band shows floor
    img[300:335, :100] = img[340, :100]
    return img


class T9mTest(unittest.TestCase):
    def _end(self, img, cfg):
        new, rep = PL.add_plinths(_spec(), img, cfg)
        (q,) = _pl(new)
        return max(q[1][0], q[2][0]), rep

    def test_walk_follows_the_light_along_the_band(self):
        img = _picture()
        x9l, rep9l = self._end(img, T9L)
        x9m, rep9m = self._end(img, T9M)
        self.assertLess(x9l, 410)                     # T9l: the band past the run end is too far from the run's colour
        self.assertGreater(x9m, 420)                  # T9m: it goes on under the bay, end_reach (0.15 x ~200 px) out

    def test_no_change_in_even_light(self):
        img = _picture(light=False)
        self.assertAlmostEqual(self._end(img, T9L)[0], self._end(img, T9M)[0], delta=1.0)

    def test_stops_where_the_band_shows_floor(self):
        img = _picture(band_to=420)
        x9m, rep = self._end(img, T9M)
        self.assertLess(x9m, 428, rep["plinths"][0]["ends"][1])


    def test_does_not_follow_an_object_in_front_of_the_end(self):   # bench hp15 old: a dress in front of the end
        """The run's end lies on an object standing in front of the plinth (its own colour, its own edges down to the
        floor). The local reference starts from plinth the run's own colours confirm and follows it to the end; it
        breaks on the object, so T9m keeps the T9l end there. A guard only: this synthetic picture does not reproduce
        the bench case (hp15 old, +15 px over the dress on 880c36e), which the 44-map comparison checks."""
        img = _picture(light=False)
        rng = np.random.default_rng(4)
        obj = np.clip(rng.normal(55, 3, (420, 120)), 0, 255).astype(np.uint8)   # a dark object down to the floor
        for k in range(3):
            img[200:420, 370:490, k] = obj[200:420]
        x9l, rep9l = self._end(img, T9L)
        x9m, rep9m = self._end(img, T9M)
        self.assertLessEqual(x9m, x9l + 2.0, (rep9l["plinths"][0]["ends"][1], rep9m["plinths"][0]["ends"][1]))


def _two_runs():
    lines = {"T": [[0, 100], [700, 100]], "BOT": [[0, 300], [700, 300]], "V60": [[60, 50], [60, 400]],
             "V260": [[260, 50], [260, 400]], "V420": [[420, 50], [420, 400]], "V640": [[640, 50], [640, 400]]}
    return {"lines": lines, "fronts": [
        {"id": "A", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V260", "BOT", "V60"]},
        {"id": "C", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V640", "BOT", "V420"]}]}


def _bay_picture(cavity=False):
    """Two runs on one line (doors x 60-260 and 420-640) and an open shelf bay between them (no map part). One
    plinth board runs from x 60 to a dark joint at x 418-421, then the next board; a cavity: the band in the bay is
    dark down to the floor."""
    img = np.full((420, 700, 3), 215, np.uint8)
    img[100:300, 60:260] = 175
    img[100:300, 420:640] = 175
    img[100:300, 260:420] = 90                        # the bay's inside
    img[300:335, 60:640] = 110                        # plinth
    img[335:, :] = 160                                # floor
    img[300:335, 418:421] = 25                        # the joint between the boards
    if cavity:
        img[300:335, 262:418] = 20
    return img


class T9mLineBayTest(unittest.TestCase):
    def test_bay_between_two_runs_on_one_line(self):    # own_hob_low PL1 / PL2: one joint at the boards' seam
        img = _bay_picture()
        cfg = dict(T9M, line_bay=True)
        new, rep = PL.add_plinths(_two_runs(), img, cfg)
        qs = sorted(_pl(new), key=lambda q: q[0][0])
        self.assertEqual(len(qs), 2, rep["plinths"])
        self.assertTrue(all(abs(qs[0][k][0] - 419.5) <= 2 for k in (1, 2)), (qs, rep["plinths"]))
        self.assertTrue(all(abs(qs[1][k][0] - 419.5) <= 2 for k in (0, 3)), (qs, rep["plinths"]))
        old = sorted(_pl(PL.add_plinths(_two_runs(), img, T9M)[0]), key=lambda q: q[0][0])
        self.assertLess(max(old[0][1][0], old[0][2][0]), 330)     # T9l / switch off: the bay stays open

    def test_no_bay_joint_over_a_cavity(self):
        img = _bay_picture(cavity=True)
        new, rep = PL.add_plinths(_two_runs(), img, dict(T9M, line_bay=True))
        qs = sorted(_pl(new), key=lambda q: q[0][0])
        self.assertLess(max(qs[0][1][0], qs[0][2][0]), 330, rep["plinths"])


if __name__ == "__main__":
    unittest.main()
