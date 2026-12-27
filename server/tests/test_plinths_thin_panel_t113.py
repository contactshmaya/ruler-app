"""T-113 follow-up sync (Ruler T9p r2, owner point 10, own_075418 S2): the live plinth step (cloud/plinths.py) runs the
pack's thin_panel before the plinth rule, in the same post_map call. Its guard accepts exactly the panels thin_panel
reports as dropped (kind panel); any other non-plinth change still keeps the agent's map. Synthetic kitchen only.
Fails first on e771615: the step passed post_map the plinth rule only and its guard refused any dropped part."""
import copy
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.mapdoc import validate_map  # noqa: E402
from cloud.plinths import PlinthStep, only_plinths_changed  # noqa: E402
from tests.test_engine_sync_t029 import kitchen_with_handles  # noqa: E402
from tests.test_plinths_live_t085 import agent_map  # noqa: E402


def gap_kitchen():
    """The synthetic kitchen with a 9 px dark gap between the upper doors F1 and F2, which the agent mapped as a
    thin panel S (x 242-251, sharing F1's right and F2's left line), as own_075418 S2."""
    img = kitchen_with_handles()
    img[70:260, 242:251] = (40, 42, 44)
    m = agent_map(img)
    m["lines"]["R1"] = [[242.0, 0.0], [242.0, 600.0]]
    m["fronts"].insert(1, {"id": "S", "type": "front", "kind": "panel", "sides": ["T1", "L2", "B1", "R1"],
                           "group": "U"})
    return img, validate_map(m)


class TestThinPanelInTheLiveStep(unittest.TestCase):
    def test_thin_panel_in_a_gap_is_dropped_by_the_step(self):
        img, m = gap_kitchen()
        new, info = PlinthStep().apply(m, img)
        self.assertEqual(info.get("dropped"), ["S"], info)
        self.assertNotIn("S", [f["id"] for f in new["fronts"]])
        self.assertEqual(info["added"], ["PL1"])                          # the plinth rule still runs after it
        self.assertEqual(validate_map(copy.deepcopy(new)), new)

    def test_pack_off_keeps_the_panel(self):
        img, m = gap_kitchen()
        new, info = PlinthStep({"thin_panel": {"enabled": False}}).apply(m, img)
        self.assertNotIn("dropped", info)
        self.assertIn("S", [f["id"] for f in new["fronts"]])

    def test_guard_takes_only_reported_panels(self):
        img, m = gap_kitchen()
        gone = copy.deepcopy(m)
        gone["fronts"] = [f for f in gone["fronts"] if f["id"] != "S"]
        self.assertFalse(only_plinths_changed(m, gone))                   # not reported: refused (as before)
        self.assertTrue(only_plinths_changed(m, gone, ["S"]))
        door = copy.deepcopy(m)
        door["fronts"] = [f for f in door["fronts"] if f["id"] != "F2"]
        self.assertFalse(only_plinths_changed(m, door, ["F2"]))           # a door is never a thin panel
        moved = copy.deepcopy(gone)
        moved["lines"]["R2"] = [[405.0, 0.0], [405.0, 600.0]]
        self.assertFalse(only_plinths_changed(m, moved, ["S"]))           # any other change still refused

    def test_unreported_drop_keeps_the_agent_map(self):
        img, m = gap_kitchen()
        gone = copy.deepcopy(m)
        gone["fronts"] = [f for f in gone["fronts"] if f["id"] != "S"]
        with mock.patch("engine.map_post.post_map", return_value=(gone, {"steps": []})):
            new, info = PlinthStep().apply(m, img)
        self.assertIs(new, m)
        self.assertEqual(info["kept"], "non_plinth_change")


if __name__ == "__main__":
    unittest.main()
