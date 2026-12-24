"""T-074: the agent's photo, its tools and its map share one pixel frame (cloud/agent_image.py). All $0.

Port of Ruler tests/test_t068_agent_frame.py (05ea4b1), plus the app path end to end: a scripted fake Anthropic client
(tests/test_ai_provider.py) and the synthetic kitchen only – never a customer photo, no network.
"""
import math
import os
import sys
import unittest
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import agent_image as AI  # noqa: E402
from cloud.providers import ProviderError  # noqa: E402
from cloud.config import Settings  # noqa: E402
from cloud.providers import make_map_provider  # noqa: E402
from tests.test_ai_provider import (CONSENT, ENV, FakeClient, good_script, kitchen_map, msg,  # noqa: E402
                                   provider, tool, turn_cost)
from tests.test_cloud_api import ApiCase, synthetic_kitchen  # noqa: E402
from vendor.yuval.agent import agent as A  # noqa: E402
from vendor.yuval.agent.tools import fit_size  # noqa: E402


def fit_rule(w, h, max_edge=2576, max_tokens=4784):
    """The 28-px patch rule written out, to pin the agent's fit_size."""
    def fits(a, b):
        return (math.ceil(a / 28) * 28 <= max_edge and math.ceil(b / 28) * 28 <= max_edge
                and math.ceil(a / 28) * math.ceil(b / 28) <= max_tokens)
    if fits(w, h):
        return w, h
    s = 1.0
    while not fits(int(w * s), int(h * s)):
        s *= 0.97
    return max(1, int(w * s)), max(1, int(h * s))


def forward(pts, f):
    a = np.asarray(pts, float)
    return np.c_[(a[:, 0] + 0.5) * f[0] - 0.5, (a[:, 1] + 0.5) * f[1] - 0.5].tolist()


class TestFit(unittest.TestCase):
    def test_work_sizes_that_fit_pass_unchanged(self):
        for w, h in ((2016, 1512), (1512, 2016), (1800, 1200), (2016, 1848), (447, 447)):
            img = np.zeros((h, w, 3), np.uint8)
            out, f = AI.fit_for_api(img, fit_size)
            self.assertIs(out, img, (w, h))
            self.assertIsNone(f)

    def test_square_work_image_is_shrunk_once(self):
        img = np.zeros((2016, 2016, 3), np.uint8)
        out, f = AI.fit_for_api(img, fit_size)
        H, W = out.shape[:2]
        self.assertEqual((W, H), fit_size(2016, 2016))
        self.assertLess(W, 2016)
        self.assertEqual(fit_size(W, H), (W, H))          # the agent's img_block will not shrink it again
        self.assertAlmostEqual(f[0], W / 2016)

    def test_agent_fit_size_is_the_patch_rule(self):
        for w, h in ((2016, 1512), (2016, 2016), (2016, 1849), (2016, 1848), (3000, 1000)):
            self.assertEqual(fit_size(w, h), fit_rule(w, h), (w, h))


class TestScaleBack(unittest.TestCase):
    F = (1932 / 2016, 1932 / 2016)

    def test_round_trip_every_coordinate_field(self):
        photo = {"lines": {"TOP": [[10.0, 20.0], [2000.0, 30.0]]},
                 "occluders": [[[5.0, 5.0], [50.0, 5.0], [50.0, 60.0]]],
                 "surfaces": [{"type": "plinth", "poly": [[0.0, 1900.0], [2015.0, 1900.0], [2015.0, 2015.0]]}],
                 "fronts": [{"id": "A1", "type": "front", "sides": ["TOP"], "leaf": [[1.0, 2.0], [3.0, 4.0]]},
                            {"id": "D", "type": "appliance", "ref_mm": [210, 297]}],
                 "fixed_lines": ["TOP"], "line_kinds": {"TOP": "edge"},
                 "config": {"reflectance": 0.55, "light_box": [[100, 100, 200, 200], [300, 300, 400, 400]],
                            "shared": ["TOP"]}}
        sent = {"lines": {"TOP": forward(photo["lines"]["TOP"], self.F)},
                "occluders": [forward(photo["occluders"][0], self.F)],
                "surfaces": [{"type": "plinth", "poly": forward(photo["surfaces"][0]["poly"], self.F)}],
                "fronts": [{"id": "A1", "type": "front", "sides": ["TOP"],
                            "leaf": forward(photo["fronts"][0]["leaf"], self.F)}, photo["fronts"][1]],
                "fixed_lines": ["TOP"], "line_kinds": {"TOP": "edge"},
                "config": {"reflectance": 0.55, "shared": ["TOP"], "light_box": [
                    sum(forward([b[:2], b[2:]], self.F), []) for b in photo["config"]["light_box"]]}}
        back = AI.scale_map_back(sent, self.F)
        np.testing.assert_allclose(back["lines"]["TOP"], photo["lines"]["TOP"], atol=0.01)
        np.testing.assert_allclose(back["occluders"][0], photo["occluders"][0], atol=0.01)
        np.testing.assert_allclose(back["surfaces"][0]["poly"], photo["surfaces"][0]["poly"], atol=0.01)
        np.testing.assert_allclose(back["fronts"][0]["leaf"], photo["fronts"][0]["leaf"], atol=0.01)
        np.testing.assert_allclose(back["config"]["light_box"], photo["config"]["light_box"], atol=0.01)
        self.assertEqual(back["fronts"][1]["ref_mm"], [210, 297])            # millimetres, not pixels
        self.assertEqual(back["config"]["reflectance"], 0.55)
        self.assertEqual(sent["lines"]["TOP"], forward(photo["lines"]["TOP"], self.F))   # input not changed

    def test_single_light_box(self):
        back = AI.scale_map_back({"config": {"light_box": [0, 0, 10, 10]}}, (0.5, 0.5))
        self.assertEqual(back["config"]["light_box"], [0.5, 0.5, 20.5, 20.5])

    def test_unknown_numeric_field_stops(self):
        for spec in ({"handles": [[1, 2]]}, {"config": {"crop": [1, 2, 3, 4]}},
                     {"fronts": [{"id": "A", "box": [1, 2, 3, 4]}]}, {"surfaces": [{"poly": [[0, 0]], "y": 3}]}):
            with self.assertRaises(ValueError, msg=str(spec)):
                AI.scale_map_back(spec, (0.9, 0.9))

    def test_null_or_empty_light_box_is_no_light_box(self):          # r2, Vera F1
        for lb in (None, [], ()):
            back = AI.scale_map_back({"lines": {"A": [[10, 10], [20, 20]]}, "config": {"light_box": lb}}, (0.5, 0.5))
            self.assertEqual(back["config"]["light_box"], lb)
            self.assertEqual(back["lines"]["A"], [[20.5, 20.5], [40.5, 40.5]])

    def test_none_passes(self):
        self.assertIsNone(AI.scale_map_back(None, (0.9, 0.9)))
        m = {"lines": {"A": [[1, 2], [3, 4]]}}
        self.assertIs(AI.scale_map_back(m, None), m)


class TestAppProvider(unittest.TestCase):
    """AgentMapProvider.auto_map with the scripted fake client: what the agent got and the map that comes back."""

    def run_map(self, img, script):
        seen = {}
        real = A.run_agent

        def spy(image, *a, **kw):
            seen["img"] = image.copy()
            spec, rep = real(image, *a, **kw)
            seen["spec"] = None if spec is None else {"lines": {k: [list(p) for p in v]
                                                                for k, v in spec["lines"].items()}}
            return spec, rep

        p, _fc = provider(script)
        with mock.patch.object(A, "run_agent", spy):
            r = p.auto_map(img, CONSENT)
        return r, seen, p

    def test_oversized_photo_round_trips(self):
        img = synthetic_kitchen(2016, 2016)
        W, H = fit_size(2016, 2016)
        self.assertLess(H, 2016)
        small = cv2.resize(img, (W, H), interpolation=cv2.INTER_AREA)
        r, seen, _ = self.run_map(img, [msg(tool("check_map", {"map": kitchen_map(small)})),
                                        msg(tool("finish", {"notes": "ok"}))])
        self.assertEqual(seen["img"].shape[:2], (H, W))                 # the agent worked on the shrunk image
        self.assertEqual(r.info["sent_size"], [W, H])
        self.assertEqual(r.info["sent_scale"], [round(W / 2016, 6), round(H / 2016, 6)])
        f = (W / 2016, H / 2016)
        for k, pts in seen["spec"]["lines"].items():                    # every line mapped back by the pixel rule
            np.testing.assert_allclose(r.map["lines"][k], forward_inv(pts, f), atol=0.01)
        full = kitchen_map(img)                                          # same kitchen mapped on the full image
        self.assertEqual(len(r.map["fronts"]), len(full["fronts"]))
        for k, pts in full["lines"].items():                             # back in work-image px (shrink blur ≤ 1.5 px)
            np.testing.assert_allclose(r.map["lines"][k], pts, atol=1.5, err_msg=k)
        np.testing.assert_allclose(r.map["config"]["light_box"][0],
                                   [v for p in forward_inv([[10, 10], [120, 100]], f) for v in p], atol=0.01)
        self.assertIn("light", r.map["config"])                         # light read in work-image px

    def test_photo_under_budget_unchanged(self):
        img = synthetic_kitchen()                                        # 1800 x 1200: within the budget
        p0, _ = provider([])
        blurred = p0.blurred_copy(img)
        r, seen, _ = self.run_map(img, good_script(img))
        self.assertEqual(seen["img"].shape, img.shape)
        self.assertEqual(seen["img"].tobytes(), blurred.tobytes())       # byte for byte the blurred work image
        self.assertEqual({k: [list(p) for p in v] for k, v in r.map["lines"].items()}, seen["spec"]["lines"])
        self.assertNotIn("sent_size", r.info)
        self.assertNotIn("sent_scale", r.info)

    def shrunk_script(self, img, **cfg):
        W, H = fit_size(*img.shape[1::-1])
        m = kitchen_map(cv2.resize(img, (W, H), interpolation=cv2.INTER_AREA))
        m["config"].update(cfg)
        return [msg(tool("check_map", {"map": m})), msg(tool("finish", {"notes": "ok"}))], (W / 2016, H / 2016)

    def test_null_or_empty_light_box_keeps_the_map(self):            # r2, Vera F1: a paid map is not thrown away
        img = synthetic_kitchen(2016, 2016)
        full = kitchen_map(img)
        for lb in (None, []):
            script, _f = self.shrunk_script(img, light_box=lb)
            r, seen, _ = self.run_map(img, script)
            self.assertEqual(r.map["config"]["light_box"], lb, lb)
            self.assertNotIn("light", r.map["config"])                   # no box, no light colour
            self.assertEqual(len(r.map["fronts"]), len(full["fronts"]))
            for k, pts in full["lines"].items():
                np.testing.assert_allclose(r.map["lines"][k], pts, atol=1.5, err_msg=f"{lb} {k}")
            self.assertAlmostEqual(r.cost_usd, 2 * turn_cost())

    def test_any_frame_error_fails_closed_with_actual_spend(self):   # r2: not only ValueError
        img = synthetic_kitchen(2016, 2016)
        script, _f = self.shrunk_script(img)
        with mock.patch("cloud.ai_provider.scale_map_back", side_effect=TypeError("x")):
            with self.assertRaises(ProviderError) as cm:
                self.run_map(img, script)
        self.assertIn("map_frame", str(cm.exception))
        self.assertAlmostEqual(cm.exception.cost_usd, 2 * turn_cost())

    def test_unplaceable_field_fails_closed_with_cost(self):
        img = synthetic_kitchen(2016, 2016)
        W, H = fit_size(2016, 2016)
        m = kitchen_map(cv2.resize(img, (W, H), interpolation=cv2.INTER_AREA))
        m["config"]["crop"] = [1, 2, 3, 4]                               # numbers we cannot place
        with self.assertRaises(ProviderError) as cm:
            self.run_map(img, [msg(tool("check_map", {"map": m})), msg(tool("finish", {"notes": "ok"}))])
        self.assertIn("map_frame", str(cm.exception))
        self.assertAlmostEqual(cm.exception.cost_usd, 2 * turn_cost())   # what was really spent


class TestJobSettlesActualSpend(ApiCase):
    """The whole job path on a shrunk photo: reserve → agent → settle at the actual spend (r2, Vera F1)."""

    def job(self, script, est=1.0):
        fc = FakeClient(script)
        p = make_map_provider("agent", Settings(auto_map_est_usd=est))
        p.env, p.client_factory, p.sleep = ENV, (lambda k: fc), (lambda s: None)
        self.make(provider=p, est=est)
        r = self.auto_map(self.photo(img=synthetic_kitchen(2016, 2016))["photo_id"])
        self.assertEqual(r.status_code, 202, r.content)
        # Load-robust (T-074 r3): the job does a real agent pass on a 2016 px photo, which ran past the suite's 10 s
        # drain under parallel load. Wait up to 60 s for this job's own worker to finish (the runner's pending set),
        # then read its state; every spend assert below is unchanged.
        self.app.state.runner.drain(60)
        return self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()

    def script(self, **cfg):
        img = synthetic_kitchen(2016, 2016)
        W, H = fit_size(2016, 2016)
        m = kitchen_map(cv2.resize(img, (W, H), interpolation=cv2.INTER_AREA))
        m["config"].update(cfg)
        return [msg(tool("check_map", {"map": m})), msg(tool("finish", {"notes": "ok"}))]

    def test_null_light_box_done_at_actual_spend(self):
        j = self.job(self.script(light_box=None))
        self.assertEqual(j["status"], "done", j)
        [row] = self.guard.rows()
        self.assertEqual(row.status, "settled")
        self.assertAlmostEqual(row.actual_usd, 2 * turn_cost())

    def test_frame_error_failed_at_actual_spend_once(self):
        j = self.job(self.script(crop=[1, 2, 3, 4]))                     # a field that cannot be placed
        self.assertEqual((j["status"], j["error"]["reason"]), ("failed", "PROVIDER_DOWN"), j)
        [row] = self.guard.rows()                                        # one row, settled once
        self.assertEqual(row.status, "failed")
        self.assertAlmostEqual(row.actual_usd, 2 * turn_cost())          # the actual spend, not the estimate


def forward_inv(pts, f):
    a = np.asarray(pts, float)
    return np.c_[(a[:, 0] + 0.5) / f[0] - 0.5, (a[:, 1] + 0.5) / f[1] - 0.5].tolist()


if __name__ == "__main__":
    unittest.main()
