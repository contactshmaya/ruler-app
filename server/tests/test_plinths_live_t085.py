"""T-085: the post-map plinth step (cloud/plinths.py) in the auto-map job. On with the app pack (flag on 2026-12-25,
after the owner's eye and Vera passed r2); off (pack override) it leaves the agent's map; on it adds plinth parts to the agent's map and nothing else, keeps the map valid, is idempotent, costs $0 (the job's spend
is the agent's only), and keeps the agent's map whenever the step fails. Synthetic kitchen only."""
import copy
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.mapdoc import validate_map  # noqa: E402
from cloud.plinths import PlinthStep, is_plinth, only_plinths_changed  # noqa: E402
from cloud.providers import MapResult  # noqa: E402
from tests.test_cloud_api import ApiCase  # noqa: E402
from tests.test_engine_sync_t029 import kitchen_map, kitchen_with_handles  # noqa: E402

ON = {"plinth_rule": {"enabled": True}}
OFF = {"plinth_rule": {"enabled": False}}


def agent_map(img):
    m = kitchen_map(img)
    m.pop("carpenter_checked", None)                   # a fresh auto map (the T-029 fixture is a checked one)
    for f in m["fronts"]:
        f["group"] = "B" if f["id"] in {"F5", "F6", "F7", "F8"} else "U"
    return m


class ScriptedProvider:
    """The agent's map for the synthetic kitchen, at a fixed cost."""
    name, service, ready = "agent", "fake", True

    def __init__(self, m, cost=0.25):
        self.m, self.cost = m, cost

    def auto_map(self, image_bgr, job_params=None):
        return MapResult(copy.deepcopy(self.m), self.cost, {})


class TestPlinthStep(unittest.TestCase):
    def setUp(self):
        self.img = kitchen_with_handles()
        self.m = validate_map(agent_map(self.img))

    def test_on_with_the_app_pack(self):
        """Deliberate intent change (T-085 flag on, 2026-12-25, after the owner's eye and Vera passed r2 de13e98):
        the app pack turns the step on and it adds the plinth. Not a loosening - test_off_when_the_pack_turns_it_off
        proves the step can still be turned off."""
        st = PlinthStep()
        self.assertTrue(st.ready)
        new, info = st.apply(self.m, self.img)
        self.assertEqual(info["added"], ["PL1"])
        self.assertTrue(only_plinths_changed(self.m, new))

    def test_off_when_the_pack_turns_it_off(self):
        st = PlinthStep(OFF)
        self.assertFalse(st.ready)
        self.assertEqual(st.apply(self.m, self.img), (self.m, {"added": [], "kept": "off"}))

    def test_on_adds_plinths_only_valid_and_idempotent(self):
        st = PlinthStep(ON)
        new, info = st.apply(self.m, self.img)
        self.assertEqual(info["kept"], None)
        self.assertEqual(info["added"], ["PL1"])
        self.assertTrue(only_plinths_changed(self.m, new))
        self.assertEqual([f for f in new["fronts"] if not is_plinth(f)], self.m["fronts"])
        self.assertEqual(validate_map(copy.deepcopy(new)), new)
        again, info2 = st.apply(new, self.img)
        self.assertEqual(again, new)
        self.assertEqual(info2["added"], [])

    def test_runs_once_on_its_own_output(self):
        st = PlinthStep(ON)
        new, _ = st.apply(self.m, self.img)
        with mock.patch("engine.map_post.post_map") as pm:
            again, info = st.apply(new, self.img)
        pm.assert_not_called()
        self.assertIs(again, new)
        self.assertEqual(info, {"added": [], "kept": "done_before"})

    def test_checked_map_untouched(self):
        m = dict(self.m, carpenter_checked="2026-12-24T10:00:00+02:00")
        new, info = PlinthStep(ON).apply(m, self.img)
        self.assertIs(new, m)

    def test_error_keeps_the_agent_map(self):
        st = PlinthStep(ON)
        with mock.patch("engine.map_post.post_map", side_effect=RuntimeError("boom")):
            new, info = st.apply(self.m, self.img)
        self.assertIs(new, self.m)
        self.assertEqual(info["kept"], "error")

    def test_non_plinth_change_keeps_the_agent_map(self):
        st = PlinthStep(ON)

        def moved(doc, img, pack):
            d = copy.deepcopy(doc)
            k = d["fronts"][0]["sides"][0]
            d["lines"][k] = [[p[0], p[1] + 3] for p in d["lines"][k]]
            return d, {}
        with mock.patch("engine.map_post.post_map", side_effect=moved):
            new, info = st.apply(self.m, self.img)
        self.assertIs(new, self.m)
        self.assertEqual(info["kept"], "non_plinth_change")

    def test_timeout_keeps_the_agent_map(self):
        st = PlinthStep(ON, timeout_s=0.01)
        import time
        with mock.patch("engine.map_post.post_map", side_effect=lambda *a: time.sleep(0.5)):
            new, info = st.apply(self.m, self.img)
        self.assertIs(new, self.m)
        self.assertEqual(info["kept"], "timeout")


class TestPlinthsInTheJob(ApiCase):
    ENGINE_STEPS = True              # T-158: checks the plinth step through the job, with the real edge step before it
    def job(self, step):
        img = kitchen_with_handles()
        self.make(provider=ScriptedProvider(agent_map(img)))
        self.app.state.runner.plinth_step = step
        r = self.auto_map(self.photo(img=img, allow_small=True)["photo_id"])
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual(j["status"], "done", j)
        return j

    def saved(self, j):
        return self.a.get(f"/api/v1/photos/{j['photo_id']}/map").json()["map"]

    def test_on_saves_the_plinths_at_the_agent_spend_only(self):
        j = self.job(PlinthStep(ON))
        m = self.saved(j)
        self.assertEqual([f["id"] for f in m["fronts"] if is_plinth(f)], ["PL1"])
        [row] = self.guard.rows()
        self.assertEqual(row.status, "settled")
        self.assertAlmostEqual(row.actual_usd, 0.25)                     # the agent's call only: the step is $0

    def test_off_saves_the_agent_map(self):
        j = self.job(PlinthStep(OFF))
        m = self.saved(j)
        self.assertEqual([f for f in m["fronts"] if is_plinth(f)], [])

    def test_app_pack_job_saves_the_plinths(self):
        """T-085 flag on: the job's default step (the app pack) adds the plinth to the saved map."""
        j = self.job(PlinthStep())
        m = self.saved(j)
        self.assertEqual([f["id"] for f in m["fronts"] if is_plinth(f)], ["PL1"])


class TestAgentPlinthsNotDoubled(unittest.TestCase):
    """A fresh agent map that already has its own plinth part: after the step no two plinth parts overlap (> 5 % of
    the smaller one) and the agent's part is kept (the engine's drop_duplicate_plinths drops a rule part over it)."""
    def setUp(self):
        self.img = kitchen_with_handles()
        self.m = validate_map(agent_map(self.img))
        self.ruled, _ = PlinthStep(ON).apply(self.m, self.img)

    def with_agent_plinth(self, frac):
        import numpy as np
        from engine.quads import quads
        m = copy.deepcopy(self.m)
        pl = [f for f in self.ruled["fronts"] if is_plinth(f)][0]
        q = np.asarray(quads(self.ruled)[pl["id"]], float)          # tl tr br bl
        tr, br = q[0] + (q[1] - q[0]) * frac, q[3] + (q[2] - q[3]) * frac
        m["lines"].update({"AP_t": [q[0].tolist(), tr.tolist()], "AP_b": [q[3].tolist(), br.tolist()],
                           "AP_l": [q[0].tolist(), q[3].tolist()], "AP_r": [tr.tolist(), br.tolist()]})
        m["fronts"].append({"id": "AP1", "type": "plinth", "group": "B", "sides": ["AP_t", "AP_r", "AP_b", "AP_l"]})
        return validate_map(m)

    def overlaps(self, m):
        import itertools
        import cv2
        import numpy as np
        from engine.quads import quads
        Q = quads(m)
        masks = {}
        for f in m["fronts"]:
            if is_plinth(f):
                k = np.zeros(self.img.shape[:2], np.uint8)
                cv2.fillPoly(k, [np.round(np.asarray(Q[f["id"]])).astype(np.int32)], 1)
                masks[f["id"]] = k.astype(bool)
        return [(a, b) for a, b in itertools.combinations(sorted(masks), 2)
                if (masks[a] & masks[b]).sum() > 0.05 * max(1, min(masks[a].sum(), masks[b].sum()))]

    def test_agent_plinth_over_the_whole_run(self):
        doc = self.with_agent_plinth(1.0)
        new, info = PlinthStep(ON).apply(doc, self.img)
        self.assertEqual(self.overlaps(new), [])
        self.assertIn("AP1", [f["id"] for f in new["fronts"]])
        self.assertEqual(info["added"], [])

    def test_agent_plinth_over_half_the_run(self):
        doc = self.with_agent_plinth(0.5)
        new, info = PlinthStep(ON).apply(doc, self.img)
        self.assertEqual(self.overlaps(new), [])
        self.assertIn("AP1", [f["id"] for f in new["fronts"]])


class TestMapPostCopy(unittest.TestCase):
    """engine/map_post.py is Ruler T12 4ba3ea9:engine/map_post.py byte for byte (LF; T-128 sync, was fef619d
    f18238c7..., 36d5bda 967f43a8...); the step passes it the plinth rule, thin_panel and seam_gap only
    (engine/thin_panel.py and engine/seam_gap.py are in the app), so its near_edge / bottom_snap branches (modules not
    in the app) never run."""
    def test_copy_is_the_ruler_file(self):
        import hashlib
        from engine import map_post
        with open(map_post.__file__, "rb") as f:
            data = f.read().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha256(data).hexdigest(),
                         "b18eca0f36d9ebb116e04b1cfe9b1a3c822a56dbc0d39d11e91d0250a79662b4")


if __name__ == "__main__":
    unittest.main()
