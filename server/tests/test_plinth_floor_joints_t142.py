__version__ = "T9q"
"""engine/plinth.py T9q r3 floor_joints (ruler-app T-142, owner's high-angle demo points 1, 2, 7): an edge is never
skipped as shading when the floor's tile joints run on up through the band under it and end at it - that band is
floor in the cabinet's shadow, even when plinth and tiles share one colour cast (shadow_over's colour test passes) -
and the photo's other plinths agree (edge k's depth / column height nearer their median than the lower edge's).
Synthetic pictures (CI) plus the owner's high-angle photo, read in place from the git-ignored ruler-app data folder
(skipped when absent; the photo is never copied or committed)."""
import json
import os
import sys
import unittest

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import harness  # noqa: E402,F401  (the app bridge)
from engine import plinth as PL  # noqa: E402
from engine.quads import quads  # noqa: E402

ON = {"enabled": True}
JT = {"enabled": True, "floor_joints": True}
OWN = os.environ.get("RULER_OWN_DATA", r"C:\DIR\AIDIR\ruler-app\data\own-kitchen")
PHOTO = os.path.join(OWN, "demo-tests", "2026-12-27_high-angle", "photo_chat-copy.jpg")
AGENT = os.path.join(OWN, "bench_d42", "t139", "hiangle_agent_map.json")


def _spec(second=True):
    """Doors A (x 100-300) and B (300-500) on the line y 300 (column 200 px); with second, a door E (x 530-590, rows
    60-260) on another line: its own run, the photo's other plinth."""
    lines = {"T": [[0, 100], [600, 100]], "BOT": [[0, 300], [600, 300]],
             "V100": [[100, 50], [100, 400]], "V300": [[300, 50], [300, 400]], "V500": [[500, 50], [500, 400]],
             "ET": [[0, 60], [600, 60]], "EB": [[0, 260], [600, 260]], "V530": [[530, 20], [530, 400]],
             "V590": [[590, 20], [590, 400]]}
    fronts = [{"id": fid, "type": "front", "kind": "door", "group": "B", "sides": ["T", f"V{x1}", "BOT", f"V{x0}"]}
              for fid, x0, x1 in (("A", 100, 300), ("B", 300, 500))]
    if second:
        fronts.append({"id": "E", "type": "front", "kind": "door", "group": "B", "sides": ["ET", "V590", "EB", "V530"]})
    return {"lines": lines, "fronts": fronts}


def _bottom(new, pid="PL1"):
    Q = quads(new)
    q = [Q[f["id"]] for f in new["fronts"] if f.get("type") == "plinth"][int(pid[2:]) - 1]
    return q[2:, 1]


def _shared_cast(joints_from=318, seam_x=None, e_plinth=18):
    """Plinth 300-318 (L 60) over a floor of the same cast: 318-342 in the cabinet's shadow (L 67), lit below (110).
    Tile joints (2 px, 22 darker) every 90 px from joints_from down; seam_x: a plinth board seam from the top down.
    Door E's plinth: 260 to 260 + e_plinth (18 px = 0.09 of its 200 px column, as A / B's 300-318)."""
    img = np.full((420, 600, 3), 215, np.uint8)
    img[300:, :] = 110
    img[100:300, 100:500] = 150
    img[300:318, 100:500] = 60
    img[318:342, 100:500] = 67
    img[60:260, 530:590] = 150
    img[260:, 520:600] = 110
    img[260:260 + e_plinth, 530:590] = 60
    for x in range(40, 600, 90):
        img[joints_from:, x:x + 2] -= 22
    if seam_x is not None:
        img[300:, seam_x:seam_x + 2] -= 22
    return img


class FloorJointsSyntheticTest(unittest.TestCase):
    def _run(self, rep):
        return next(r for r in rep["runs"] if r["parts"] == ["A", "B"])

    def test_joints_ending_at_the_edge_keep_it(self):           # owner points 1, 2, 7
        new, rep = PL.add_plinths(_spec(), _shared_cast(), JT)
        self.assertTrue(np.all(np.abs(_bottom(new) - 318) <= 2), self._run(rep))
        fj = self._run(rep)["floor_joints"]
        self.assertTrue(fj[0]["kept"] and fj[0]["end_at_k"] >= 2, fj)
        self.assertTrue(np.all(np.abs(_bottom(new, "PL2") - 278) <= 2))          # the other plinth unchanged

    def test_off_still_skips_it(self):                           # the switch: off = the T9q behaviour
        new, rep = PL.add_plinths(_spec(), _shared_cast(), ON)
        self.assertTrue(np.all(np.abs(_bottom(new) - 342) <= 2), self._run(rep))
        self.assertNotIn("floor_joints", self._run(rep))

    def test_other_plinths_deeper_still_skip_it(self):           # hp08 / hp1509: the other runs side with the lower edge
        new, rep = PL.add_plinths(_spec(), _shared_cast(e_plinth=42), JT)
        self.assertTrue(np.all(np.abs(_bottom(new) - 342) <= 2), self._run(rep))
        self.assertFalse(self._run(rep)["floor_joints"][0]["kept"])

    def test_no_other_plinth_no_change(self):                    # nothing to compare with: the T9q behaviour
        new, rep = PL.add_plinths(_spec(second=False), _shared_cast(), JT)
        self.assertTrue(np.all(np.abs(_bottom(new) - 342) <= 2), rep["runs"][0])

    def test_shading_on_the_plinth_is_still_skipped(self):      # hp08: L 70 -> 88 -> 130, joints only in the floor
        img = np.full((420, 600, 3), 215, np.uint8)
        img[300:, :] = 130
        img[100:300, 100:500] = 40
        img[300:318, 100:500] = 70
        img[318:342, 100:500] = 88
        img[60:260, 530:590] = 40
        img[260:, 520:600] = 130
        img[260:278, 530:590] = 88
        for x in range(40, 600, 90):
            img[342:, x:x + 2] -= 22
        new, rep = PL.add_plinths(_spec(), img, JT)
        self.assertTrue(np.all(np.abs(_bottom(new) - 342) <= 2), self._run(rep))
        self.assertFalse(self._run(rep)["floor_joints"][0]["kept"])

    def test_joints_stopping_at_the_lower_edge_do_not_count(self):   # the band itself has no joints: plinth
        new, rep = PL.add_plinths(_spec(), _shared_cast(joints_from=342), JT)
        self.assertTrue(np.all(np.abs(_bottom(new) - 342) <= 2), self._run(rep))

    def test_one_line_through_the_plinth_is_no_floor_joint(self):     # a board seam runs on up into the plinth
        new, rep = PL.add_plinths(_spec(), _shared_cast(joints_from=342, seam_x=220), JT)
        self.assertTrue(np.all(np.abs(_bottom(new) - 342) <= 2), self._run(rep))


    def _gap_scene(self, gap=True):
        """T9q r3c: a 6 px plinth face (under the edge search's 0.03 x 290 px start), its thin dark gap with the floor
        (306-308), the floor in the cabinet's deep shadow to 318, lighter shadow to 342, lit floor; joints from 308."""
        spec = _spec()
        spec["lines"]["T"] = [[0, 10], [600, 10]]
        img = _shared_cast()
        img[10:300, 100:500] = 150
        img[300:306, 100:500] = 60
        img[306:318, 100:500] = 62
        if gap:
            img[306:308, 100:500] = 36
        img[318:342, 100:500] = 72
        for x in range(40, 600, 90):
            img[308:, x:x + 2] = np.clip(img[308:, x:x + 2].astype(int) - 22, 0, 255)
        return spec, img

    def test_bottom_moves_up_onto_the_plinths_dark_gap(self):  # owner's eye on T-142: light patches at the foot
        spec, img = self._gap_scene()
        new, rep = PL.add_plinths(spec, img, JT)
        self.assertTrue(np.all(np.abs(_bottom(new) - 306.5) <= 1.5), self._run(rep))
        self.assertIn("moved_px", rep["plinths"][0]["joint_gap"])
        new0, _ = PL.add_plinths(spec, img, ON)
        self.assertTrue(np.all(np.abs(_bottom(new0) - 342) <= 2))                 # off: the T9q behaviour

    def test_no_dark_gap_keeps_the_edge(self):
        spec, img = self._gap_scene(gap=False)
        new, rep = PL.add_plinths(spec, img, JT)
        self.assertTrue(np.all(np.abs(_bottom(new) - 318) <= 2), self._run(rep))

@unittest.skipUnless(os.path.exists(PHOTO) and os.path.exists(AGENT), "owner's high-angle photo not on this machine")
class HighAnglePhotoTest(unittest.TestCase):
    """T-139 points 1, 2, 7 on the owner's photo (agent map from the T-139 run, $0): the sink-run plinth (PL2-PL4)
    ends on the plinth-floor edge, not 44 px down at the end of the cabinet's shadow; the hob run (PL1) is unchanged."""

    @classmethod
    def setUpClass(cls):
        from engine.map_post import post_map
        from engine.rulepack import load_pack
        cls.img = cv2.imread(PHOTO)
        with open(AGENT, encoding="utf-8") as fh:
            agent = json.load(fh)
        cls.pack = load_pack("kitchens")
        cls.new, rep = post_map(agent, cls.img, cls.pack)
        cls.pr = next(s for s in rep["steps"] if s.get("rule") == "plinth_rule")
        off = load_pack("kitchens")
        off["plinth_rule"]["floor_joints"] = False
        cls.old, rep0 = post_map(agent, cls.img, off)
        cls.pr0 = next(s for s in rep0["steps"] if s.get("rule") == "plinth_rule")

    def _run(self, pr, first):
        return next(r for r in pr["runs"] if r["parts"][0] == first)

    def _y_bottom(self, spec, fid, x):
        q = quads(spec)[fid]
        a, b = q[3], q[2]
        return float(a[1] + (x - a[0]) * (b[1] - a[1]) / (b[0] - a[0]))

    def test_pack_turns_it_on(self):
        self.assertIs(self.pack["plinth_rule"]["floor_joints"], True)

    def test_sink_run_keeps_the_plinth_floor_edge(self):
        r, r0 = self._run(self.pr, "B6"), self._run(self.pr0, "B6")
        self.assertTrue(r0["shading_edges_skipped_px"])                          # before: 23 px skipped
        self.assertEqual(r["shading_edges_skipped_px"], [])
        self.assertTrue(r["floor_joints"][0]["kept"], r["floor_joints"])
        self.assertLessEqual(max(r["height_px"]), 30.0, r["height_px"])          # was 40-52 px (shadow's end)
        self.assertGreaterEqual(min(r0["height_px"]), 38.0, r0["height_px"])
        # x 1200 (under the drawers right of the corner, PL3): the photo's seam at y ~1240, the old paint ran to ~1275
        y = self._y_bottom(self.new, "PL3", 1200.0)
        self.assertLessEqual(y, 1252.0, y)
        self.assertGreaterEqual(y, 1228.0, y)

    def test_sink_run_bottom_on_the_photos_dark_gap(self):     # owner's eye on T-142 (T-139 points 2, 7)
        pl = next(p for p in self.pr["plinths"] if p["parts"][0] == "B6")
        self.assertIn("moved_px", pl.get("joint_gap", {}), pl)
        L = cv2.cvtColor(self.img, cv2.COLOR_BGR2LAB)[..., 0].astype(np.float32)
        Q = quads(self.new)
        off = []
        for pid in ("PL3", "PL4"):
            tl, tr, br, bl = (np.asarray(x, float) for x in Q[pid])
            for t in np.linspace(0.1, 0.9, 9):
                a, b = tl + t * (tr - tl), bl + t * (br - bl)
                if b[1] > self.img.shape[0] - 12 or b[0] > 1531.0:      # the run's own fronts (B11: T-143)
                    continue
                d = (b - a) / np.linalg.norm(b - a)
                prof = [cv2.getRectSubPix(L, (1, 1), tuple((b + o * d).astype(np.float32)))[0, 0] for o in range(-6, 7)]
                off.append(int(np.argmin(prof)) - 6)
        self.assertLessEqual(max(abs(x) for x in off), 2, off)                  # the thin dark gap, not the floor

    def test_hob_run_unchanged(self):
        self.assertEqual(self._run(self.pr, "B2")["height_px"], self._run(self.pr0, "B2")["height_px"])


if __name__ == "__main__":
    unittest.main()
