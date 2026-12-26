"""T-082 engine sync (Ruler T9j 784fba8 + T9k 36d5bda, plinths): engine/plinth.py is the Ruler file byte for byte, the
app pack carries the T9j / T9k plinth settings with the rule still OFF (no app path calls add_plinths yet), and the
rule turned on with those settings still adds named plinth lines on the synthetic kitchen. The Ruler plinth tests are
ported as tests/test_plinth_t9j_t082.py and tests/test_plinth_t9k_t082.py (only the quads import changed)."""
import hashlib
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import plinth  # noqa: E402
from engine.rulepack import load_pack  # noqa: E402
from tests.test_engine_sync_t029 import kitchen_map, kitchen_with_handles  # noqa: E402

SOURCE_SHA = "1299f9e3acb759f2f910b49fbbdb9b00190c126805b2048cb8c2123c35120fe3"   # Ruler f2356d6:engine/plinth.py (LF; T-113 sync T9o, was a813052 992a527c..., 22dd676 2f81a5b9..., 5fe3c31 6147281e..., 880c36e 57b9fe0e..., was 0ec1d5a a49f1a59..., 36d5bda f43b4b8a...)
T9K_FLAGS = ("end_rules", "occlusion_trim", "seam_gap_keep", "tall_by_neighbour", "ajar_door_ends", "reach_object",
             "wall_line", "corner_top", "corner_bay",
             "ajar_nearest", "end_colour_trim", "end_seam", "open_bay_band",   # + T9l (T-085 sync)
             "end_local_colour", "line_bay",                                  # + T9m (T-097 sync)
             "panel_corner", "top_below_parts",                               # + T9n (T-104 sync)
             "floor_clamp")                                                   # + T9o (T-113 sync)


class TestPlinthSyncT082(unittest.TestCase):
    def test_copy_is_the_ruler_file(self):
        with open(plinth.__file__, "rb") as f:
            data = f.read().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha256(data).hexdigest(), SOURCE_SHA)
        self.assertEqual(plinth.__version__, "T9o")   # T-113 sync (was T9n, T9m, T9l, T9k)

    def test_pack_has_the_settings_rule_on(self):
        """Deliberate intent change (T-085 flag on, 2026-12-25, after the owner's eye and Vera passed r2 de13e98):
        the app pack now has the rule ON. Not a loosening - the off case is still proved by test_off_leaves_the_map."""
        p = load_pack("kitchens")["plinth_rule"]
        self.assertTrue(p["enabled"])
        for k in T9K_FLAGS:
            self.assertIs(p[k], True, k)

    def test_off_leaves_the_map(self):
        """The rule can still be turned off: the pack's settings with enabled false add nothing, even on a map with
        a base row (T-085 flag on: the pack itself is now on, so the off case is set here)."""
        img = kitchen_with_handles()
        m = kitchen_map(img)
        for f in m["fronts"]:
            f["group"] = "B" if f["id"] in {"F5", "F6", "F7", "F8"} else "U"
        new, rep = plinth.add_plinths(m, img, dict(load_pack("kitchens")["plinth_rule"], enabled=False))
        self.assertEqual(new, m)

    def test_on_with_the_pack_settings_adds_named_plinths(self):
        img = kitchen_with_handles()
        m = kitchen_map(img)
        for f in m["fronts"]:
            f["group"] = "B" if f["id"] in {"F5", "F6", "F7", "F8"} else "U"
        new, rep = plinth.add_plinths(m, img, dict(load_pack("kitchens")["plinth_rule"], enabled=True))
        added = [f for f in new["fronts"] if f.get("type") == "plinth"]
        self.assertEqual([f["id"] for f in added], ["PL1"])
        self.assertEqual(added[0]["source"], "plinth_rule T9o")   # T-113 sync (was T9n, T9m, T9l, T9k)
        for s in added[0]["sides"]:
            self.assertRegex(s, r"^PL\d+_[tblr]$")
            self.assertIn(s, new["lines"])
        self.assertEqual({k: v for k, v in new["lines"].items() if k in m["lines"]}, m["lines"])   # never moves a line


if __name__ == "__main__":
    unittest.main()
