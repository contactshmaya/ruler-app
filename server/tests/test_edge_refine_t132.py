"""T-132 A (T-126 C1): near-edge refinement per front (engine/edge_refine.py) and its live step with its own guard
(cloud/edge_step.py), run in the auto-map job BEFORE the plinth step. Synthetic pictures only (drawn rectangles). $0.

Owner's Formex demo points: 1 (one long shared bottom line: the door quad reaches into the dark gap at one front and
stops short of the door bottom at the next) and 6 (a small drawer's outline on the wooden frame, into the cubby).
All tests fail on 269bfc7 (no edge step)."""
import copy
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.mapdoc import validate_map  # noqa: E402
from engine.quads import quads  # noqa: E402
from engine.rulepack import load_pack  # noqa: E402
from tests.test_cloud_api import ApiCase  # noqa: E402

FACE, GAP, WALL, PLINTH, FLOOR = 150, 30, 205, 90, 170
BOTTOMS = {"A": 300, "B": 303, "C": 299}               # first dark row under each door (the photo's door bottoms)
# (the bound is 10 px on a 2016 px photo, 3.8 px on this 760 px picture: the agent line is 1.2-2.8 px off)


def run_scene():
    """Three doors over a plinth; the doors' real bottoms differ by up to 4 px (a bent run)."""
    img = np.full((420, 760, 3), WALL, np.uint8)
    img[345:] = FLOOR
    img[300:345, 60:700] = PLINTH
    xs = {"A": (60, 260), "B": (263, 480), "C": (483, 700)}
    for k, (x0, x1) in xs.items():
        img[100:BOTTOMS[k], x0:x1] = FACE
        img[BOTTOMS[k]:BOTTOMS[k] + 3, x0:x1] = GAP     # the dark gap under the door
    img[100:300, 260:263] = GAP                         # seams
    img[100:300, 480:483] = GAP
    return img


def run_map():
    """The agent's one straight bottom line for the whole run (y 301.5), seams on the gap centres."""
    lines = {"T": [[0, 100], [760, 100]], "B": [[0, 301.5], [760, 301.5]],
             "V0": [[60, 0], [60, 400]], "V1": [[261.5, 0], [261.5, 400]], "V2": [[481.5, 0], [481.5, 400]],
             "V3": [[700, 0], [700, 400]]}
    fronts = [{"id": "A", "type": "front", "kind": "door", "sides": ["T", "V1", "B", "V0"]},
              {"id": "B", "type": "front", "kind": "door", "sides": ["T", "V2", "B", "V1"]},
              {"id": "C", "type": "front", "kind": "door", "sides": ["T", "V3", "B", "V2"]}]
    return {"lines": lines, "fronts": fronts, "config": {"shared": ["T", "B", "V1", "V2"]}}


def frame_scene():
    """A small drawer (face) in a wooden frame of the same colour, on a 2016 px picture (bound 10 px); only a 1 px
    shadow line shows the drawer's right edge (x 1200); the frame runs on to x 1210, then a dark cubby."""
    img = np.full((300, 2016, 3), FACE, np.uint8)
    img[60:140, 1200] = FACE - 30                       # the drawer's own edge line
    img[40:160, 1210:1300] = 25                         # cubby behind the frame
    return img


def frame_map(right=1207.5):
    """The agent's outline 7 px out on the frame (075445 U4: 6 px, U5: 7 px)."""
    lines = {"T": [[0, 60], [2016, 60]], "Bt": [[0, 140], [2016, 140]], "L": [[1120, 0], [1120, 300]],
             "R": [[right, 0], [right, 300]]}
    return {"lines": lines, "fronts": [{"id": "D", "type": "front", "kind": "drawer", "sides": ["T", "R", "Bt", "L"]}]}


def bottom_y(m, fid, x):
    q = np.asarray(quads(m)[fid], float)
    bl, br = q[3], q[2]
    return float(bl[1] + (x - bl[0]) * (br[1] - bl[1]) / (br[0] - bl[0]))


def refine(m, img, **cfg):
    from engine.edge_refine import refine_edges
    return refine_edges(m, img, dict(load_pack("kitchens")["edge_refine"], **cfg))


class TestEdgeRefineEngine(unittest.TestCase):
    def test_each_front_gets_its_own_bottom(self):
        """Point 1: one shared bottom line, three different door bottoms -> each door's bottom on its own edge."""
        img, m = run_scene(), run_map()
        new, rep = refine(m, img)
        for fid, (x0, x1) in {"A": (60, 260), "B": (263, 480), "C": (483, 700)}.items():
            for x in (x0 + 20, (x0 + x1) / 2, x1 - 20):
                y = bottom_y(new, fid, x)
                self.assertLessEqual(abs(y - (BOTTOMS[fid] - 0.3)), 0.5, (fid, x, y, rep["moved"]))
        self.assertEqual([f["id"] for f in new["fronts"]], ["A", "B", "C"])
        self.assertEqual({f["sides"][2] for f in new["fronts"]}, {"B~A", "B~B", "B~C"})
        self.assertEqual(new["lines"]["B"], m["lines"]["B"])                 # the shared line itself is kept
        for c in ("B~A", "B~B", "B~C"):
            self.assertIn(c, new["config"]["shared"])                      # still a joint for the renderer
        self.assertEqual(m, run_map())                                      # input untouched

    def test_seams_tops_and_outer_sides_without_a_dark_edge_stay(self):
        img, m = run_scene(), run_map()
        new, _ = refine(m, img)
        for f0, f1 in zip(m["fronts"], new["fronts"]):
            for si in (0, 1, 3):                                            # T (wall above: lighter), R, L
                self.assertEqual(new["lines"][f1["sides"][si]], m["lines"][f0["sides"][si]], (f0["id"], si))

    def test_drawer_in_a_frame_snaps_to_its_own_line(self):
        """Point 6: the outline on the frame's far edge moves to the drawer's own shadow line, never to the cubby."""
        img, m = frame_scene(), frame_map()
        new, rep = refine(m, img)
        q = np.asarray(quads(new)["D"], float)
        self.assertLessEqual(abs(q[1][0] - 1199.6), 0.8, (q, rep))
        self.assertLessEqual(abs(q[2][0] - 1199.6), 0.8, (q, rep))

    def test_dark_line_with_a_cubby_right_behind_it(self):
        """Point 6, 075445 U5's left side: the drawer's own line is dark enough to be the first dip, and the cubby
        starts 4 px past it. The edge is the line's, not the cubby's (9f238a4 took the cubby: 8.0 px off)."""
        img = np.full((300, 2016, 3), FACE, np.uint8)
        img[60:140, 1200] = FACE - 60
        img[40:160, 1204:1300] = 25
        new, rep = refine(frame_map(right=1206.5), img)
        q = np.asarray(quads(new)["D"], float)
        self.assertLessEqual(abs(q[1][0] - 1199.6), 0.8, (q, rep))
        self.assertLessEqual(abs(q[2][0] - 1199.6), 0.8, (q, rep))

    def test_fixed_line_is_never_moved(self):
        img, m = run_scene(), run_map()
        m["fixed_lines"] = ["B"]
        new, rep = refine(m, img)
        self.assertEqual([f["sides"] for f in new["fronts"]], [f["sides"] for f in m["fronts"]])
        self.assertEqual(new["lines"], m["lines"])

    def test_soft_shading_is_not_an_edge(self):
        """A shading ramp (L falls over ~12 px, like a door face under a worktop overhang) moves nothing."""
        img = np.full((300, 2016, 3), FACE, np.uint8)
        for i in range(12):
            img[140 + i] = FACE - 8 * (i + 1)
        img[152:] = FACE - 96
        new, rep = refine(frame_map(right=1500.0), img)
        self.assertNotIn("Bt", [mv["line"] for mv in rep["moved"]], rep)

    def test_edge_beyond_the_bound_is_not_taken(self):
        """On a 2016 px picture (bound 10 px): a dark edge 14 px inside the line is not taken, one 6 px inside is."""
        img = np.full((300, 2016, 3), FACE, np.uint8)
        img[:, 986:] = 25                                   # dark beyond x 986
        m = {"lines": {"T": [[0, 60], [2016, 60]], "Bt": [[0, 240], [2016, 240]], "L": [[600, 0], [600, 300]],
                       "R": [[1000.0, 0], [1000.0, 300]]},
             "fronts": [{"id": "D", "type": "front", "kind": "door", "sides": ["T", "R", "Bt", "L"]}]}
        new, rep = refine(m, img)
        self.assertEqual(new["lines"]["R"], m["lines"]["R"], rep)
        img[:, 986:] = FACE
        img[:, 994:] = 25                                   # 6 px inside: taken
        new, rep = refine(m, img)
        self.assertLessEqual(abs(new["lines"]["R"][0][0] - 993.7), 0.8, rep)


class TestEdgeGuard(unittest.TestCase):
    def setUp(self):
        from engine.edge_refine import refine_edges
        self.img, self.m = run_scene(), validate_map(run_map())
        self.new, _ = refine_edges(self.m, self.img, load_pack("kitchens")["edge_refine"])

    def check(self, new):
        from cloud.edge_step import check_edges
        return check_edges(self.m, new, 760.0)

    def test_engine_output_passes(self):
        out, reverted = self.check(copy.deepcopy(self.new))
        self.assertEqual(reverted, [])
        self.assertEqual(out, self.new)

    def test_front_count_or_ids_changed(self):
        n = copy.deepcopy(self.new)
        n["fronts"].pop()
        self.assertEqual(self.check(n), (None, "FRONTS_CHANGED"))
        n = copy.deepcopy(self.new)
        n["fronts"][0]["id"] = "Z"
        self.assertEqual(self.check(n), (None, "FRONTS_CHANGED"))

    def test_other_changes_rejected(self):
        n = copy.deepcopy(self.new)
        n["fronts"][0]["kind"] = "drawer"
        self.assertEqual(self.check(n), (None, "FRONT_KEY_CHANGED"))
        n = copy.deepcopy(self.new)
        n["seam_gaps"] = []
        self.assertEqual(self.check(n), (None, "OTHER_KEY_CHANGED"))
        n = copy.deepcopy(self.new)
        n["lines"]["T"] = [[0, 98], [760, 98]]                          # a shared line moved in place
        self.assertEqual(self.check(n)[0], None)
        n = copy.deepcopy(self.new)
        n["fronts"][0]["sides"][2] = "Bx"
        n["lines"]["Bx"] = n["lines"].pop("B~A")
        self.assertEqual(self.check(n), (None, "SIDE_RENAMED"))
        n = copy.deepcopy(self.new)
        n["config"]["reflectance"] = 0.5
        self.assertEqual(self.check(n), (None, "CONFIG_CHANGED"))

    def test_fixed_line_move_rejected(self):
        from cloud.edge_step import check_edges
        m = copy.deepcopy(self.m)
        m["fixed_lines"] = ["B"]
        self.assertEqual(check_edges(m, dict(copy.deepcopy(self.new), fixed_lines=["B"]), 760.0),
                         (None, "FIXED_LINE_MOVED"))

    def test_front_over_the_bound_is_reverted_alone(self):
        """A copy that moves front B's corners 12 px (bound 10 px on 2016 -> 3.8 px on 760) is undone for B only."""
        n = copy.deepcopy(self.new)
        n["lines"]["B~B"] = [[0, 313.5], [760, 313.5]]
        out, reverted = self.check(n)
        self.assertEqual(reverted, ["B"])
        self.assertEqual(out["fronts"][1]["sides"], self.m["fronts"][1]["sides"])
        self.assertNotIn("B~B", out["lines"])
        self.assertNotIn("B~B", out["config"]["shared"])
        self.assertEqual(out["fronts"][0]["sides"][2], "B~A")              # the others keep their edits


class TestEdgeStep(unittest.TestCase):
    def test_on_in_the_app_pack(self):
        from cloud.edge_step import EdgeStep
        self.assertIs(load_pack("kitchens")["edge_refine"]["enabled"], True)
        st = EdgeStep()
        new, info = st.apply(validate_map(run_map()), run_scene())
        self.assertEqual(info["kept"], None)
        self.assertGreaterEqual(info["moved"], 3)
        self.assertEqual(len(new["fronts"]), 3)

    def test_off_and_checked_keep_the_map(self):
        from cloud.edge_step import EdgeStep
        m = validate_map(run_map())
        off = EdgeStep({"edge_refine": {"enabled": False}})
        self.assertEqual(off.apply(m, run_scene()), (m, {"moved": 0, "kept": "off"}))
        c = dict(copy.deepcopy(m), owner_checked="2026-12-27T10:00:00Z")
        self.assertEqual(EdgeStep().apply(c, run_scene())[1]["kept"], "checked")

    def test_guard_break_keeps_the_agent_map_and_logs(self):
        from cloud import edge_step as ES
        m = validate_map(run_map())

        def bad(doc, img, cfg):
            doc = copy.deepcopy(doc)
            doc["fronts"].pop()
            return doc, {"moved": []}
        with mock.patch("engine.edge_refine.refine_edges", bad), self.assertLogs("ruler.edges", "WARNING") as lg:
            new, info = ES.EdgeStep().apply(m, run_scene())
        self.assertIs(new, m)
        self.assertEqual(info["kept"], "fronts_changed")
        self.assertIn("FRONTS_CHANGED", lg.output[0])

    def test_over_bound_front_is_logged(self):
        from cloud import edge_step as ES
        from engine import edge_refine as ER
        m = validate_map(run_map())
        real = ER.refine_edges

        def wide(doc, img, cfg):
            new, rep = real(doc, img, cfg)
            new["lines"]["B~B"] = [[0, 313.5], [760, 313.5]]
            return new, rep
        with mock.patch("engine.edge_refine.refine_edges", wide), self.assertLogs("ruler.edges", "WARNING") as lg:
            new, info = ES.EdgeStep().apply(m, run_scene())
        self.assertEqual(info["reverted"], ["B"])
        self.assertTrue(any("front B: OVER_BOUND" in x for x in lg.output), lg.output)


class TestEdgeStepInTheJob(ApiCase):
    ENGINE_STEPS = True              # T-158: checks the edge step through the job and the default runner's app-pack step
    def test_edge_step_runs_before_the_plinth_step(self):
        from tests.test_plinths_live_t085 import ScriptedProvider
        img = run_scene()
        self.make(provider=ScriptedProvider(run_map()))
        seen = []

        class Edge:
            def apply(self, doc, im):
                seen.append("edge")
                return dict(doc, fixed_lines=["EDGE_RAN"]), {"moved": 1, "kept": None}

        class Plinth:
            def apply(self, doc, im):
                seen.append(("plinth", doc.get("fixed_lines")))
                return doc, {"added": [], "kept": None}
        self.app.state.runner.edge_step = Edge()
        self.app.state.runner.plinth_step = Plinth()
        r = self.auto_map(self.photo(img=img, allow_small=True)["photo_id"])
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        self.assertEqual(seen, ["edge", ("plinth", ["EDGE_RAN"])])

    def test_default_runner_has_the_app_pack_step(self):
        from cloud.edge_step import EdgeStep
        self.make()
        self.assertIsInstance(self.app.state.runner.edge_step, EdgeStep)
        self.assertTrue(self.app.state.runner.edge_step.ready)


if __name__ == "__main__":
    unittest.main()
