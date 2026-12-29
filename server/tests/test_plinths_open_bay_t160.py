"""T-160 (rulebook a5, D-245, D-69 I23): a plinth the engine carried on under an open bay means the bay is probably a
missing door, which the carpenter should confirm. Step 1 is the server flag only: PlinthStep.apply lists those bays in
its info as "open_bays"; the map itself (fronts, lines, plinths) is exactly what it was without the flag. Nothing
user-visible yet. Synthetic reports / the synthetic kitchen only."""
import copy
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.mapdoc import validate_map  # noqa: E402
from cloud.plinths import PlinthStep, open_bays  # noqa: E402
from tests.test_engine_sync_t029 import kitchen_with_handles  # noqa: E402
from tests.test_plinths_live_t085 import agent_map  # noqa: E402


def plinth_rep(plinths):
    return {"steps": [{"rule": "plinth_rule", "runs": [], "plinths": plinths}]}


END_BAY = {"id": "PL1", "parts": ["F5"], "corner": [False, False],
           "ends": [{"action": "kept", "open_bay": {"from_px": 12.0, "to_px": 80.5}}, {"action": "kept"}]}
LINE_BAY = [{"id": "PL1", "parts": ["F5"], "corner": [False, True],
             "ends": [{"action": "kept"}, {"action": "line_bay", "px": 140.2, "share": 0.95, "joint": "end", "to": "next"}]},
            {"id": "PL2", "parts": ["F7"], "corner": [True, False],
             "ends": [{"action": "line_bay", "px": 140.2, "share": 0.95, "joint": "end", "to": "previous"},
                      {"action": "kept"}]}]


class TestOpenBays(unittest.TestCase):
    def test_end_open_bay_is_listed(self):
        self.assertEqual(open_bays(plinth_rep([END_BAY])),
                         [{"plinth": "PL1", "side": 0, "kind": "end", "from_px": 12.0, "to_px": 80.5}])

    def test_line_bay_listed_once(self):          # the joint is in both plinths' ends: one bay, from the first one
        self.assertEqual(open_bays(plinth_rep(LINE_BAY)),
                         [{"plinth": "PL1", "side": 1, "kind": "line", "next": "PL2", "gap_px": 140.2}])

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
        self.m = validate_map(agent_map(self.img))

    def _apply_with(self, plinths):
        st = PlinthStep()
        real = st._run

        def run(doc, img):
            new, rep = real(doc, img)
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
        self.assertEqual(info["open_bays"], [{"plinth": "PL1", "side": 0, "kind": "end", "from_px": 12.0, "to_px": 80.5}])
        self.assertEqual(new, base)                # flag only: fronts, lines and plinths exactly as without it
        self.assertEqual(info["added"], info0["added"])


if __name__ == "__main__":
    unittest.main()
