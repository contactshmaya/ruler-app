__version__ = "T9n"
"""engine/plinth.py T9n (T-104, D-266, owner on own_hob_low W1) on synthetic pictures.
1. panel_corner: under an end side panel standing on the run's line, when the photo shows the plinth there (the walk
   went under it), the plinth runs to the panel's outer side - the corner, the end of the run - unless the band shows
   floor or a part of the map stands on it first.
2. top_below_parts: the plinth's top line never rises into a front or panel above it (map bottom lines); a top end
   that would lie inside one moves down onto it.
Tests 1 and 4 fail on T9m (22dd676)."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import harness  # noqa: E402,F401  (the app bridge, T-085)
from engine import plinth as PL  # noqa: E402
from engine.quads import quads  # noqa: E402  (ruler-app copy, T-104: Ruler imports tools.quads)

T9M = {"enabled": True, "end_rules": True, "seam_gap_keep": True, "ajar_door_ends": True, "reach_object": True,
       "tall_by_neighbour": True, "wall_line": True, "corner_top": True, "corner_bay": True, "ajar_nearest": True,
       "end_colour_trim": True, "end_seam": True, "open_bay_band": True, "end_local_colour": True, "line_bay": True}
T9N = dict(T9M, panel_corner=True, top_below_parts=True)


def _pl(spec):
    Q = quads(spec)
    return [Q[f["id"]] for f in spec["fronts"] if f.get("type") == "plinth"]


def _spec(panel_drop=0.0, panel_bottom=300.0):
    """Door A x 100-400 and an end side panel P x 400-640 on the same bottom line (P's bottom may sink by panel_drop
    px at its outer end, or sit elsewhere: panel_bottom)."""
    lines = {"T": [[0, 100], [700, 100]], "BOT": [[0, 300], [700, 300]], "V100": [[100, 50], [100, 400]],
             "V400": [[400, 50], [400, 400]], "V640": [[640, 50], [640, 400]],
             "PB": [[400, panel_bottom], [640, panel_bottom + panel_drop]]}
    return {"lines": lines, "fronts": [
        {"id": "A", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V400", "BOT", "V100"]},
        {"id": "P", "type": "front", "kind": "panel", "group": "B", "sides": ["T", "V640", "PB", "V400"]}]}


def _picture(floor_from=None, panel_drop=0.0, darken=True):
    """Doors (175) x 100-400, the end panel (wood, 140) x 400-640 over a plinth band (110) down to the floor seam at
    y 335, floor 170. Past x 640 the side wall of the corner (60). The band darkens towards the corner (shade) over
    its last 80 px. floor_from: the band shows floor from there on (no plinth under the rest of the panel)."""
    img = np.full((420, 700, 3), 215, np.uint8)
    img[100:300, 100:400] = 175
    for x in range(400, 640):
        yb = int(round(300 + panel_drop * (x - 400) / 240.0))
        img[100:yb, x] = 140
        img[yb:335, x] = 110
    img[300:335, 100:400] = 110
    img[335:, :] = 170
    if darken:
        for x in range(560, 640):
            v = int(round(110 - 45 * (x - 560) / 80.0))
            img[int(300 + panel_drop):335, x] = v
    img[100:335, 640:] = 60
    img[300:335, :100] = 170
    if floor_from is not None:
        img[300:335, floor_from:640] = 170
    return img


def _right(q):
    return max(q[1][0], q[2][0])


class T9nPanelCornerTest(unittest.TestCase):
    def test_plinth_reaches_the_corner_under_an_end_panel(self):      # own_hob_low W1 (D-266)
        img = _picture()
        (q9m,) = _pl(PL.add_plinths(_spec(), img, T9M)[0])
        new, rep = PL.add_plinths(_spec(), img, T9N)
        (q9n,) = _pl(new)
        self.assertLess(_right(q9m), 450)                 # T9m: end_reach (0.15 x column height) past the run end
        self.assertGreater(_right(q9n), 625, rep["plinths"][0]["ends"][1])
        self.assertLessEqual(_right(q9n), 641)

    def test_stops_where_the_band_under_the_panel_shows_floor(self):
        img = _picture(floor_from=440)
        new, rep = PL.add_plinths(_spec(), img, T9N)
        (q,) = _pl(new)
        self.assertLess(_right(q), 450, rep["plinths"][0]["ends"][1])

    def test_band_under_the_panel_not_the_plinth(self):   # bench own_075332 PL1: a lighter skirting under the panel
        img = _picture(darken=False)
        img[300:335, 440:640] = (110, 150, 215)           # neither floor nor plinth, but nearer the floor's colour
        new, rep = PL.add_plinths(_spec(), img, T9N)
        (q,) = _pl(new)
        self.assertLess(_right(q), 450, rep["plinths"][0]["ends"][1])

    def test_panel_down_to_the_floor_is_not_an_end_panel_on_the_plinth(self):
        img = _picture()
        img[300:335, 400:640] = 140                       # the panel runs down to the floor: no plinth under it
        spec = _spec(panel_bottom=335.0)
        new, rep = PL.add_plinths(spec, img, T9N)
        (q,) = _pl(new)
        self.assertLess(_right(q), 450, rep["plinths"][0]["ends"][1])


class T9nTopLineTest(unittest.TestCase):
    def test_top_line_stays_below_the_panel(self):        # own_hob_low W1: the red top edge inside the panel
        drop = 5.0
        img = _picture(panel_drop=drop, darken=False)
        spec = _spec(panel_drop=drop)
        new, rep = PL.add_plinths(spec, img, T9N)
        (q,) = _pl(new)
        r = 1 if q[1][0] > q[0][0] else 0
        tr = q[r]
        pb = 300 + drop * (tr[0] - 400) / 240.0
        self.assertGreater(tr[0], 600, rep["plinths"])
        self.assertGreaterEqual(tr[1], pb - 0.5, (tr, pb))
        (q_off,) = _pl(PL.add_plinths(spec, img, dict(T9N, top_below_parts=False))[0])
        t_off = q_off[1 if q_off[1][0] > q_off[0][0] else 0]
        self.assertLess(t_off[1], 300 + drop * (t_off[0] - 400) / 240.0 - 2.0)   # switch off: it rises into P

    def test_no_change_when_the_top_is_below_every_part(self):
        img = _picture(darken=False)
        a = _pl(PL.add_plinths(_spec(), img, T9N)[0])[0]
        b = _pl(PL.add_plinths(_spec(), img, dict(T9N, top_below_parts=False))[0])[0]
        self.assertTrue(np.allclose(np.asarray(a), np.asarray(b), atol=0.05), (a, b))


if __name__ == "__main__":
    unittest.main()
