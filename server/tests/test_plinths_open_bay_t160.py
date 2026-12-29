"""T-160 (rulebook a5, D-245, D-69 I23): a plinth the engine carried on under an open bay means the bay is probably a
missing door, which the carpenter should confirm. PlinthStep.apply lists those bays in its info as "open_bays" and
puts them on the map as a top-level hint list "open_bay_hints" (a preview outline, never a part): fronts, lines and
plinths are exactly what they were without it. An appliance bay never raises the flag. The carpenter's answer is saved on
the hint and a re-run keeps it. Synthetic reports / the synthetic kitchen only."""
import copy
import os
import sys
import unittest
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.mapdoc import validate_map  # noqa: E402
from cloud.plinths import PlinthStep, carry_open_bay_answers, is_plinth, open_bay_hints, open_bays  # noqa: E402
from engine.quads import quads  # noqa: E402
from tests.test_cloud_api import ApiCase  # noqa: E402
from tests.test_plinths_live_t085 import ScriptedProvider  # noqa: E402
from tests.test_engine_sync_t029 import kitchen_with_handles  # noqa: E402
from tests.test_plinths_live_t085 import agent_map  # noqa: E402


def plinth_rep(plinths):
    return {"steps": [{"rule": "plinth_rule", "runs": [], "plinths": plinths}]}


# the synthetic kitchen with its left base door F5 left open (taken off the agent map) and PL1 running on under that
# space to x 100: the open bay is x 112-290 (F6 / F8 start at 301), as tall as the run's door F7
END_BAY = {"id": "PL1", "parts": ["F7"], "corner": [False, False],
           "ends": [{"action": "kept", "open_bay": {"from_px": 12.0, "to_px": 190.0}}, {"action": "kept"}]}
LINE_BAY = [{"id": "PL1", "parts": ["F5"], "corner": [False, True],
             "ends": [{"action": "kept"}, {"action": "line_bay", "px": 140.2, "share": 0.95, "joint": "end", "to": "next"}]},
            {"id": "PL2", "parts": ["F7"], "corner": [True, False],
             "ends": [{"action": "line_bay", "px": 140.2, "share": 0.95, "joint": "end", "to": "previous"},
                      {"action": "kept"}]}]


class TestOpenBays(unittest.TestCase):
    def test_end_open_bay_is_listed(self):
        self.assertEqual(open_bays(plinth_rep([END_BAY])),
                         [{"plinth": "PL1", "side": 0, "kind": "end", "from_px": 12.0, "to_px": 190.0, "parts": ["F7"]}])

    def test_line_bay_listed_once(self):          # the joint is in both plinths' ends: one bay, from the first one
        self.assertEqual(open_bays(plinth_rep(LINE_BAY)),
                         [{"plinth": "PL1", "side": 1, "kind": "line", "next": "PL2", "gap_px": 140.2, "parts": ["F5"]}])

    def test_nothing_without_a_bay(self):
        plain = {"id": "PL1", "parts": ["F5"], "corner": [False, False],
                 "ends": [{"action": "open_cabinet", "px": 50.0}, {"action": "kept"}]}   # a cavity: plinth stopped
        self.assertEqual(open_bays(plinth_rep([plain])), [])
        self.assertEqual(open_bays({}), [])
        self.assertEqual(open_bays(None), [])
        self.assertEqual(open_bays({"steps": [{"rule": "seam_gap", "gaps": []}]}), [])

    def test_bad_entries_skipped(self):
        bad = {"id": "PL1", "ends": [{"open_bay": {"from_px": "x", "to_px": 3}}, {"open_bay": None}]}
        self.assertEqual(open_bays(plinth_rep([bad, {"ends": "no"}, "no"])), [])


class TestStepInfo(unittest.TestCase):
    def setUp(self):
        self.img = kitchen_with_handles()
        m = agent_map(self.img)
        m["fronts"] = [f for f in m["fronts"] if f["id"] != "F5"]          # an open bay at x 100-300
        self.m = validate_map(m)

    def _apply_with(self, plinths):
        st = PlinthStep()
        real = st._run

        def run(doc, img):
            new, rep = real(doc, img)
            pl = next(f for f in new["fronts"] if is_plinth(f))
            new["lines"][pl["sides"][3]] = [[100.0, 0.0], [100.0, 1000.0]]     # the plinth runs on under the bay
            for s in rep["steps"]:
                if s.get("rule") == "plinth_rule":
                    s["plinths"] = copy.deepcopy(plinths)
            return new, rep
        with mock.patch.object(st, "_run", side_effect=run):
            return st.apply(self.m, self.img)

    def test_flag_in_info_map_unchanged(self):
        base, info0 = self._apply_with([])
        new, info = self._apply_with([END_BAY])
        self.assertNotIn("open_bays", info0)
        self.assertNotIn("open_bay_hints", base)
        self.assertEqual(info["open_bays"], [{"plinth": "PL1", "side": 0, "kind": "end", "from_px": 12.0, "to_px": 190.0, "parts": ["F7"]}])
        self.assertEqual(len(new["open_bay_hints"]), 1)
        self.assertEqual({k: v for k, v in new.items() if k != "open_bay_hints"}, base)   # flag only: no geometry change
        self.assertEqual(info["added"], info0["added"])
        validate_map(new)                                                                  # the schema allows the hint

    def test_hint_outline_on_the_plinth_top(self):
        new, _ = self._apply_with([END_BAY])
        [h] = new["open_bay_hints"]
        self.assertEqual((h["id"], h["plinth"], h["kind"]), ("OB1", "PL1", "end"))
        q = quads(new)
        pl = [q[f["id"]] for f in new["fronts"] if is_plinth(f)][0]
        x_left = float(pl[0][0])
        (x0, _y0), (x1, _y1), (bx1, by1), (bx0, by0) = h["quad"]
        self.assertGreater(x0, x_left)                       # from_px .. to_px in from the plinth's left end
        self.assertAlmostEqual(x0, x_left + 12.0, delta=0.2)
        self.assertAlmostEqual(x1, x_left + 190.0, delta=0.2)
        self.assertAlmostEqual(by0, float(pl[0][1] + (x0 - pl[0][0]) * (pl[1][1] - pl[0][1]) / (pl[1][0] - pl[0][0])), delta=0.2)

    def test_appliance_bay_never_flagged(self):          # CTO condition (1): dishwasher / oven / fridge bay
        new, _ = self._apply_with([END_BAY])
        [h] = new["open_bay_hints"]
        for kind in ("appliance", "opening"):
            m = copy.deepcopy(new)
            m.pop("open_bay_hints")
            (x0, y0), (x1, _), (_, _), (_, y3) = h["quad"]
            m["lines"].update({"AP_t": [[0, y0], [1000, y0]], "AP_b": [[0, y3], [1000, y3]],
                               "AP_l": [[x0 - 2, 0], [x0 - 2, 1000]], "AP_r": [[x1 + 2, 0], [x1 + 2, 1000]]})
            m["fronts"].append({"id": "AP", "type": kind, "kind": kind, "sides": ["AP_t", "AP_r", "AP_b", "AP_l"]})
            self.assertEqual(open_bay_hints(m, [open_bays(plinth_rep([END_BAY]))[0]]), [], kind)
        far = copy.deepcopy(new)                             # an appliance elsewhere in the kitchen: still flagged
        far["lines"].update({"AP_t": [[0, 10], [1000, 10]], "AP_b": [[0, 40], [1000, 40]],
                             "AP_l": [[2, 0], [2, 1000]], "AP_r": [[30, 0], [30, 1000]]})
        far["fronts"].append({"id": "AP", "type": "appliance", "kind": "appliance", "sides": ["AP_t", "AP_r", "AP_b", "AP_l"]})
        self.assertEqual(len(open_bay_hints(far, open_bays(plinth_rep([END_BAY])))), 1)

    def _no_front_under(self, m, hint):
        q = quads(m)
        box = np.asarray(hint["quad"], np.float32)
        for f in m["fronts"]:
            if is_plinth(f):
                continue
            area, _ = cv2.intersectConvexConvex(box, np.asarray(q[f["id"]], np.float32))
            self.assertEqual(area, 0.0, f"{hint['id']} over {f['id']}")

    def test_box_never_over_a_mapped_front(self):       # owner's eye r2 (2): only the open space
        new, _ = self._apply_with([END_BAY])
        self._no_front_under(new, new["open_bay_hints"][0])
        wide = dict(END_BAY, ends=[{"action": "kept", "open_bay": {"from_px": 12.0, "to_px": 300.0}}, {"action": "kept"}])
        m = {k: v for k, v in new.items() if k != "open_bay_hints"}
        [h] = open_bay_hints(m, open_bays(plinth_rep([wide])))          # the engine's range runs on under F6 / F8
        self.assertLessEqual(h["quad"][1][0], 301.0)                     # cut at F6's side
        self._no_front_under(m, h)
        under = dict(END_BAY, ends=[{"action": "kept", "open_bay": {"from_px": 150.0, "to_px": 450.0}}, {"action": "kept"}])
        self.assertEqual(open_bay_hints(m, open_bays(plinth_rep([under]))), [])   # mostly mapped fronts: no question



def front_box(x0, x1, y0=10.0, y1=90.0):
    return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float)


class TestHalfRule(unittest.TestCase):
    """CTO 12-29: the "mostly mapped" boundary. Bay x 0-100, top 0, bottom 100; mapped parts beside it (middle level
    with it). The open part = the widest x range of the bay no part's x span covers; flag kept when it is >= 0.5 x the
    bay's width (50 px), dropped below."""
    def test_just_below_at_and_just_above(self):
        F = __import__("cloud.plinths", fromlist=["_free_box"])._free_box
        self.assertEqual(F(0.0, 100.0, 0.0, 100.0, [front_box(0.0, 49.9)]), (49.9, 100.0, 0.0))   # open 50.1: kept
        self.assertEqual(F(0.0, 100.0, 0.0, 100.0, [front_box(0.0, 50.0)]), (50.0, 100.0, 0.0))   # open 50.0: kept (>=)
        self.assertIsNone(F(0.0, 100.0, 0.0, 100.0, [front_box(0.0, 50.1)]))                       # open 49.9: no flag

    def test_overlapping_parts_counted_once_widest_gap_only(self):
        F = __import__("cloud.plinths", fromlist=["_free_box"])._free_box
        # two parts overlapping each other (x 0-30 and 20-50): their union covers 0-50 once -> open 50: kept
        self.assertEqual(F(0.0, 100.0, 0.0, 100.0, [front_box(0.0, 30.0), front_box(20.0, 50.0)]), (50.0, 100.0, 0.0))
        # a part in the middle (x 40-60) leaves 40 + 40 px open: the widest single gap (40) counts, not the sum -> no flag
        self.assertIsNone(F(0.0, 100.0, 0.0, 100.0, [front_box(40.0, 60.0)]))


QUAD = [[100.0, 200.0], [160.0, 200.0], [160.0, 300.0], [100.0, 300.0]]


class TestAnswersKept(unittest.TestCase):
    def test_answer_carried_to_the_same_bay(self):
        old = {"open_bay_hints": [{"id": "OB1", "quad": QUAD, "answer": "open"}]}
        moved = [[x + 8, y] for x, y in QUAD]                 # same bay a little off (T-161: 8 <= 3 pt = 8.86 px of 4032)
        new = {"lines": {}, "fronts": [], "open_bay_hints": [{"id": "OB1", "quad": moved}]}
        self.assertEqual(carry_open_bay_answers(old, new, 4032)["open_bay_hints"][0]["answer"], "open")
        other = {"lines": {}, "fronts": [], "open_bay_hints": [{"id": "OB1", "quad": [[x + 400, y] for x, y in QUAD]}]}
        self.assertIs(carry_open_bay_answers(old, other, 4032), other)          # a different bay: still to check
        self.assertIs(carry_open_bay_answers(None, new, 4032), new)
        self.assertIs(carry_open_bay_answers({"open_bay_hints": [{"id": "OB1", "quad": QUAD}]}, new, 4032), new)


class FakeStep:
    """Adds one open-bay hint to the agent's map (the real step's output shape), nothing else."""
    def apply(self, doc, img):
        return dict(doc, open_bay_hints=[{"id": "OB1", "plinth": "PL1", "kind": "end", "quad": QUAD}]), {"added": [], "kept": None}


class TestAnswerInTheJob(ApiCase):
    def test_leave_it_survives_reload_and_rerun(self):   # CTO condition (3)
        img = kitchen_with_handles()
        self.make(provider=ScriptedProvider(agent_map(img)))
        self.app.state.runner.plinth_step = FakeStep()
        ph = self.photo(img=img, allow_small=True)["photo_id"]

        def run():
            r = self.auto_map(ph)
            self.assertEqual(r.status_code, 202, r.content)
            self.drain()
            return self.a.get(f"/api/v1/photos/{ph}/map").json()
        mv = run()
        self.assertNotIn("answer", mv["map"]["open_bay_hints"][0])
        m = copy.deepcopy(mv["map"])
        m["open_bay_hints"][0]["answer"] = "open"
        r = self.a.put(f"/api/v1/photos/{ph}/map", json={"map": m, "base_version": mv["version"]})
        self.assertEqual(r.status_code, 200, r.content)
        again = self.a.get(f"/api/v1/photos/{ph}/map").json()["map"]          # reload
        self.assertEqual(again["open_bay_hints"][0]["answer"], "open")
        self.assertEqual({k: v for k, v in again.items() if k != "open_bay_hints"},
                         {k: v for k, v in mv["map"].items() if k != "open_bay_hints"})   # no geometry change
        rerun = run()["map"]                                                     # a fresh auto map of the photo
        self.assertEqual(rerun["open_bay_hints"][0]["answer"], "open")

    def test_bad_answer_refused(self):
        img = kitchen_with_handles()
        self.make(provider=ScriptedProvider(agent_map(img)))
        ph = self.photo(img=img, allow_small=True)["photo_id"]
        m = validate_map(agent_map(img))
        m["open_bay_hints"] = [{"id": "OB1", "quad": QUAD, "answer": "maybe"}]
        self.assertEqual(self.a.put(f"/api/v1/photos/{ph}/map", json={"map": m}).status_code, 422)

if __name__ == "__main__":
    unittest.main()
