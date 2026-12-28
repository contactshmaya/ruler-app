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

SOURCE_SHA = "1602f809ce18b23a3c5cc07c306bf78cca892c706dc39bf5ac3444bf273b42e4"   # Ruler 087fc03:engine/plinth.py (LF; T-138 T9q r5 side strip, was e70d2c1 0fed35df..., T-142 owner's eye T9q r3c joint-gap bottom, was c82948f b053cd19..., T-143 T9q r4 border run-on, was 9db3e7c 3dd88349..., T-142 T9q r3/r3b floor joints, was bd3fab8 9de9da61..., T-132 A r3 T9q appliance door end, was 4716934 2bf9e161..., T9q wall recess, was 995bb1a dfd40b07..., T-113 sync T9p r7, was fef619d 24f6fc63..., was f2356d6 1299f9e3..., was a813052 992a527c..., 22dd676 2f81a5b9..., 5fe3c31 6147281e..., 880c36e 57b9fe0e..., was 0ec1d5a a49f1a59..., 36d5bda f43b4b8a...)
T9K_FLAGS = ("end_rules", "occlusion_trim", "seam_gap_keep", "tall_by_neighbour", "ajar_door_ends", "reach_object",
             "wall_line", "corner_top", "corner_bay",
             "ajar_nearest", "end_colour_trim", "end_seam", "open_bay_band",   # + T9l (T-085 sync)
             "end_local_colour", "line_bay",                                  # + T9m (T-097 sync)
             "panel_corner", "top_below_parts",                               # + T9n (T-104 sync)
             "floor_clamp",                                                   # + T9o (T-113 sync)
             "floor_gap", "corner_part_clip", "top_snap", "bay_floor",         # + T9p (T-113 follow-up sync; bay_run is OFF, r7b)
             "wall_recess", "appliance_door_end",                             # + T9q (T-132 A, r3)
             "floor_joints",                                                  # + T9q r3 (T-142)
             "border_run_on",                                                 # + T9q r4 (T-143)
             "side_strip")                                                    # + T9q r5 (T-138)


class TestPlinthSyncT082(unittest.TestCase):
    def test_copy_is_the_ruler_file(self):
        with open(plinth.__file__, "rb") as f:
            data = f.read().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha256(data).hexdigest(), SOURCE_SHA)
        self.assertEqual(plinth.__version__, "T9q")   # T-132 A (was T9p, T9o, T9n, T9m, T9l, T9k)

    def test_pack_has_the_settings_rule_on(self):
        """Deliberate intent change (T-085 flag on, 2026-12-25, after the owner's eye and Vera passed r2 de13e98):
        the app pack now has the rule ON. Not a loosening - the off case is still proved by test_off_leaves_the_map."""
        p = load_pack("kitchens")["plinth_rule"]
        self.assertTrue(p["enabled"])
        for k in T9K_FLAGS:
            self.assertIs(p[k], True, k)
        self.assertIs(p["bay_run"], False)            # T9p r7b: a shared run kept two boards' photo difference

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
        self.assertEqual(added[0]["source"], "plinth_rule T9q")   # T-132 A (was T9p, T9o, T9n, T9m, T9l, T9k)
        for s in added[0]["sides"]:
            self.assertRegex(s, r"^PL\d+_[tblr]$")
            self.assertIn(s, new["lines"])
        self.assertEqual({k: v for k, v in new["lines"].items() if k in m["lines"]}, m["lines"])   # never moves a line


class TestPostStepsSyncT113(unittest.TestCase):
    """T-113 follow-up sync (Ruler T9p r6 fef619d): engine/map_post.py and the new engine/thin_panel.py are the Ruler
    files byte for byte; the app pack runs thin_panel (on) before the plinth rule."""
    SHAS = {"map_post": "b18eca0f36d9ebb116e04b1cfe9b1a3c822a56dbc0d39d11e91d0250a79662b4",   # Ruler T12 4ba3ea9 (LF; T-128, was fef619d f18238c7...)
            "thin_panel": "19ff1c77aa30d38ad45f0690959b63da26af7317491250c9ac91cb0b180b6aa3",  # Ruler fef619d (LF)
            "seam_gap": "4732b32710c18b7a2213de92e38369a4a1e95d1bf11d6aede5c912f3ac0e67d3",    # Ruler T12 r2 793637b (LF; T-128 r2 dark core, was 4ba3ea9 2143f886...)
            "edge_refine": "242ce2bc14c78fe9cded68c4918579278e9a81bc65469415e8fc461c6dbdae35"}  # Ruler T13 r2 7d67e5d (LF; T-132 A r2, was 4716934 8c1de2f4...)

    def test_copies_are_the_ruler_files(self):
        import importlib
        for name, sha in self.SHAS.items():
            mod = importlib.import_module("engine." + name)
            with open(mod.__file__, "rb") as f:
                data = f.read().replace(b"\r\n", b"\n")
            self.assertEqual(hashlib.sha256(data).hexdigest(), sha, name)

    def test_pack_runs_thin_panel(self):
        self.assertIs(load_pack("kitchens")["thin_panel"]["enabled"], True)

    def test_pack_runs_edge_refine(self):
        self.assertIs(load_pack("kitchens")["edge_refine"]["enabled"], True)    # T-132 A (cloud/edge_step.py)

    def test_pack_runs_seam_gap(self):
        self.assertIs(load_pack("kitchens")["seam_gap"]["enabled"], True)     # T-128 (D-286)


if __name__ == "__main__":
    unittest.main()
