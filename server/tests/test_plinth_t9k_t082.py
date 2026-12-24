__version__ = "T9k"
"""engine/plinth.py T9k (owner review of the T9j sheet, output/T9j_plinth_fixes_20261221/review/QUESTIONS.md) on
synthetic pictures: a run on a wrong map bottom line takes its same-wall neighbour's top line (crop 10, sh08); an
end's top point drops onto the photo's plinth top (crops 3, 4, 8), never onto a seam inside the plinth. Each test
fails on the T9j code."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import harness  # noqa: E402,F401  (the app bridge, T-082)
from engine import plinth as PL  # noqa: E402
from engine.quads import quads  # noqa: E402  (ruler-app copy, T-082: Ruler imports tools.quads)

T9J = {"enabled": True, "end_rules": True, "seam_gap_keep": True, "ajar_door_ends": True, "reach_object": True,
       "tall_by_neighbour": True}
T9K = dict(T9J, wall_line=True, corner_top=True, corner_bay=True)


def _pl(spec):
    Q = quads(spec)
    return [Q[f["id"]] for f in spec["fronts"] if f.get("type") == "plinth"]


def _y(q, x, which):
    a, b = (q[0], q[1]) if which == "top" else (q[3], q[2])
    return a[1] + (x - a[0]) * (b[1] - a[1]) / (b[0] - a[0])


class T9kTest(unittest.TestCase):
    def test_wrong_map_line_takes_the_wall_line(self):          # owner T9j crop 10 (sh08 old)
        img = np.full((420, 700, 3), 200, np.uint8)
        img[100:300, 100:550] = 150                       # three doors, their real bottom y 300 ...
        img[300:335, 100:550] = 60                        # ... over one straight plinth on one wall
        for x in (250, 400):
            img[100:300, x - 1:x + 1] = 90                # door joints
        lines = {"T": [[0, 100], [700, 100]], "BOT": [[0, 300], [700, 300]],
                 "BOTC": [[400, 312], [550, 312]],           # door C's map bottom line: wrong, 12 px low
                 "V100": [[100, 50], [100, 400]], "V250": [[250, 50], [250, 400]], "V400": [[400, 50], [400, 400]],
                 "V550": [[550, 50], [550, 400]]}
        spec = {"lines": lines, "fronts": [
            {"id": "A", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V250", "BOT", "V100"]},
            {"id": "B", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V400", "BOT", "V250"]},
            {"id": "C", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V550", "BOTC", "V400"]}]}
        new, rep = PL.add_plinths(spec, img, T9K)
        under_c = [q for q in _pl(new) if max(p[0] for p in q) > 500]
        self.assertEqual(len(under_c), 1, rep["runs"])
        self.assertLessEqual(abs(_y(under_c[0], 540, "top") - 300), 3, (under_c, rep["runs"]))
        self.assertLessEqual(abs(_y(under_c[0], 540, "bottom") - 335), 3, (under_c, rep["runs"]))
        self.assertTrue(any(r.get("wall_line") for r in rep["runs"]), rep["runs"])
        new, rep = PL.add_plinths(spec, img, dict(T9K, wall_line=False))
        under_c = [q for q in _pl(new) if max(p[0] for p in q) > 500]
        self.assertTrue(not under_c or abs(_y(under_c[0], 540, "top") - 300) > 3, under_c)

    def _corner(self, post_foot):
        """Two walls meeting in an inside corner at x 300: door bottoms rise to y 300 there, plinths 35 px high
        under them, a corner post (x 292-308) whose foot reaches post_foot."""
        img = np.full((420, 600, 3), 200, np.uint8)
        L = lambda x: 300 + abs(x - 300) * 0.2                                     # noqa: E731  door bottom
        for x in range(60, 540):
            y = int(round(L(x)))
            img[100:y, x] = 150                       # doors
            img[y:y + 35, x] = 60                     # plinth
        img[100:post_foot, 292:309] = 152              # the corner post (the doors' colour), over the plinth's top
        lines = {"T": [[0, 100], [600, 100]], "BL": [[60, L(60)], [300, 300]], "BR": [[300, 300], [540, L(540)]],
                 "V60": [[60, 50], [60, 400]], "V300": [[300, 50], [300, 400]], "V540": [[540, 50], [540, 400]]}
        spec = {"lines": lines, "fronts": [
            {"id": "A", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V300", "BL", "V60"]},
            {"id": "B", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V540", "BR", "V300"]}]}
        return img, spec

    def test_corner_top_drops_onto_the_plinth(self):             # owner T9j crops 4, 8 (bs07): not up into the post
        img, spec = self._corner(306)
        new, rep = PL.add_plinths(spec, img, dict(T9K, corner_top=False))
        self.assertTrue(all(any(p["corner"]) for p in rep["plinths"]), rep["plinths"])
        tops = [min(q, key=lambda p: abs(p[0] - 300))[1] for q in _pl(new)]
        self.assertTrue(all(t < 302 for t in tops), tops)                   # T9j: the joint's top in the post
        new, rep = PL.add_plinths(spec, img, T9K)
        tops = [min(q, key=lambda p: abs(p[0] - 300))[1] for q in _pl(new)]
        self.assertTrue(all(303 <= t <= 307 for t in tops), (tops, rep["plinths"]))
        self.assertTrue(all(p.get("corner_top") for p in rep["plinths"]), rep["plinths"])

    def test_corner_top_stays_without_a_sharp_edge(self):      # hp04: shade on the plinth is no top edge
        img, spec = self._corner(300)
        for x in range(60, 540):                          # the plinth's top 10 px fade from the doors' colour
            y = int(round(300 + abs(x - 300) * 0.2))
            for k in range(10):
                img[y + k, x] = 150 - (150 - 60) * k // 10
        new, rep = PL.add_plinths(spec, img, T9K)
        self.assertTrue(all(not any(p.get("corner_top") or []) for p in rep["plinths"]), rep["plinths"])

    def test_plinth_meets_the_corner_across_an_open_bay(self):  # owner eye on T9k crops 1, 2 (sh08 old PL2 / PL3)
        """Right wall: an open bay (no front, dark inside) from the corner to x 470, the plinth runs on under it. Both
        plinths end on ONE corner joint at x 300 - no gap, no overlap."""
        img, spec = self._corner(300)
        for x in range(300, 470):
            img[100:int(round(300 + (x - 300) * 0.2)), x] = 30          # the open bay over the plinth
        spec["lines"]["V470"] = [[470, 50], [470, 400]]
        spec["lines"]["BR"] = [[470, 334], [540, 348]]
        spec["fronts"][1]["sides"] = ["T", "V540", "BR", "V470"]
        new, rep = PL.add_plinths(spec, img, T9K)
        qs = sorted(_pl(new), key=lambda q: min(p[0] for p in q))
        self.assertEqual(len(qs), 2, rep["plinths"])
        left_end, right_start = max(p[0] for p in qs[0]), min(p[0] for p in qs[1])
        self.assertLessEqual(abs(left_end - right_start), 1, (qs, rep["plinths"]))
        # the corner sits on the floor seam crossing: walls at 1:5 turn a 1 px seam step into 5 px along x
        self.assertLessEqual(abs(right_start - 300), 5, (qs, rep["plinths"]))
    def test_bay_part_fits_its_own_edges(self):                 # owner's eye on T9k r2 crop 2 (sh08 old PL3)
        """As above, but under the open bay the plinth's band rises 8 px toward the corner (recessed kick / lens): the
        far-fitted straight lines would leave floor inside and old plinth above. The bay part's top and bottom lie
        within 2 px of the band's real edges near the corner and mid-bay; the corner joint stays shared."""
        img, spec = self._corner(300)
        yt = lambda x: 300 + (x - 300) * 0.2 - 8 * (470 - x) / 170              # noqa: E731  band top in the bay
        for x in range(300, 470):
            y = int(round(yt(x)))
            img[100:y, x] = 30                        # the open bay
            img[y:y + 35, x] = 60                     # the plinth under it
            img[y + 35:, x] = 200                     # floor
        spec["lines"]["V470"] = [[470, 50], [470, 400]]
        spec["lines"]["BR"] = [[470, 334], [540, 348]]
        spec["fronts"][1]["sides"] = ["T", "V540", "BR", "V470"]
        new, rep = PL.add_plinths(spec, img, T9K)
        qs = sorted(_pl(new), key=lambda q: min(p[0] for p in q))
        left_end = max(p[0] for p in qs[0])
        bay = qs[1]
        self.assertLessEqual(abs(min(p[0] for p in bay) - left_end), 1, (qs, rep["plinths"]))
        for x in (315, 385):
            self.assertLessEqual(abs(_y(bay, x, "top") - (yt(x) - 0.5)), 2, (x, bay, rep["plinths"]))
            self.assertLessEqual(abs(_y(bay, x, "bottom") - (yt(x) + 34.5)), 2, (x, bay, rep["plinths"]))

if __name__ == "__main__":
    unittest.main()
