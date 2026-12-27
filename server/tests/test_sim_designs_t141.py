"""T-141 (D-301): the demo's front designs reach the painter per job, and the Formex demo's extra designs and colours.

All $0: fake / recording renderers, synthetic images only (tests/test_cloud_api.synthetic_kitchen). Covers:
- the profile → (style, handles) mapping: flat = slab (handles as today), frame = shaker 65 mm without a handle
  (D-287), handleless = slab with the integrated finger pull, groove = slab (not built);
- a sim render job carries its design's style + handles, and the job runner hands them to the render engine per job;
- the 0.00 % bleed assert still refuses every render, whatever the design;
- an old job (no style in its params) is rendered exactly as before: no style / handles passed, so slab;
- YuvalRenderEngine passes the style + handles to its render process (slab and no handles when none are given) and
  refuses a style or handle it does not know;
- formex.json: the two generic designs (no Formex product name or code), AC15 / AC17 / AC18 shown with no picture (the
  app draws the chip from the hex); AC16 shown too (its renders passed the shown colours' checks on the example
  kitchens, T-141 hand-off), also without a picture; AC07 / AC11 stay hidden.

Run from server/:  .venv/Scripts/python -m unittest tests.test_sim_designs_t141 -v
"""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import providers as P  # noqa: E402
from cloud import sim as SIM  # noqa: E402
from cloud.repo import Job, new_id  # noqa: E402
from tests.test_cloud_api import rid, synthetic_kitchen  # noqa: E402
from tests.test_sim_t073 import SimCase  # noqa: E402

SERVER = Path(__file__).resolve().parent.parent


class RecordingEngine(P.FakeRenderEngine):
    """The fake renderer, recording the keyword arguments of every call (style / handles only when the job had them)."""
    name = "recording"

    def __init__(self, bleed_on_style=None):
        self.calls, self.bleed_on_style = [], bleed_on_style

    def render(self, image_bgr, map_doc, color_hex, **kw):
        self.calls.append(dict(kw))
        out, mask, info = super().render(image_bgr, map_doc, color_hex)
        if self.bleed_on_style is not None and kw.get("style") == self.bleed_on_style:
            out = out.copy()
            out[0:4, 0:4] = (0, 0, 255)                  # a pixel outside every front changes: must be refused
        return out, mask, info


class ProfileLookTest(unittest.TestCase):
    def test_profile_to_style_and_handles(self):
        self.assertEqual(SIM.profile_look("flat"), ("slab", None))
        self.assertEqual(SIM.profile_look("frame"), ("shaker", "none"))
        self.assertEqual(SIM.profile_look("handleless"), ("slab", "integrated"))
        self.assertEqual(SIM.profile_look("groove"), ("slab", None))


class SimDesignJobTest(SimCase):
    def setUp(self):
        self.code = SIM_CODE()
        self.engine = RecordingEngine()
        self.make(sim_demo_code=self.code, sim_daily_usd=10.0, renderer=self.engine)

    def job(self, r):
        self.assertEqual(r.status_code, 202, r.content)
        self.sim.runner.drain(10)
        return self.v.get(f"/api/v1/sim/demo/jobs/{r.json()['job_id']}").json()

    def test_each_design_reaches_the_engine_per_job(self):
        pid, _ = self.mapped()
        want = {"Q101": {}, "Q205": {"style": "shaker", "handles": "none"},
                "Q420": {"style": "slab", "handles": "integrated"}, "Q310": {}}
        for model, kw in want.items():
            self.engine.calls.clear()
            j = self.job(self.render(pid, model=model))
            self.assertEqual(j["status"], "done", (model, j))
            self.assertEqual(self.engine.calls, [kw], model)

    def test_config_answer_carries_show_code(self):
        cfg = self.v.get("/api/v1/sim/demo").json()
        self.assertTrue(all(m["show_code"] is True for m in cfg["models"]))

    def test_the_job_params_hold_the_design(self):
        pid, _ = self.mapped()
        j = self.job(self.render(pid, model="Q205"))
        owner = self.sim.user_of("demo", self.visitor)
        params = self.sim.repo.get_job(owner, j["job_id"]).params
        self.assertEqual((params["style"], params["handles"]), ("shaker", "none"))
        j = self.job(self.render(pid, model="Q101"))
        params = self.sim.repo.get_job(owner, j["job_id"]).params
        self.assertNotIn("style", params)                # flat: as before (the engine's slab, its default handles)
        self.assertNotIn("handles", params)

    def test_bleed_assert_refuses_a_design_render(self):
        self.engine.bleed_on_style = "shaker"
        pid, _ = self.mapped()
        j = self.job(self.render(pid, model="Q205"))
        self.assertEqual(j["status"], "failed", j)
        self.assertEqual(j["error"]["reason"], "RENDER_QA_FAILED")
        j = self.job(self.render(pid, model="Q101"))
        self.assertEqual(j["status"], "done", j)

    def test_old_job_without_style_renders_as_slab(self):
        pid, _ = self.mapped()
        owner = self.sim.user_of("demo", self.visitor)
        mv = self.sim.repo.latest_map(owner, pid)
        job = Job(new_id(), owner, "render", rid(), f"{pid}|P318|Q205", pid,
                  {"color": "#4A4F55", "map_version": mv.version, "colour_code": "P318", "model_code": "Q205",
                   "sim": "demo"}, created_at=self.sim.clock())
        job, _ = self.sim.repo.add_job_or_existing(job)
        self.engine.calls.clear()
        self.sim.runner.submit(job)
        self.sim.runner.drain(10)
        self.assertEqual(self.sim.repo.get_job(owner, job.id).status, "done")
        self.assertEqual(self.engine.calls, [{}])        # nothing passed: the engine's own slab


def SIM_CODE():
    import uuid
    return "t-" + uuid.uuid4().hex[:12]


class YuvalEngineStyleTest(unittest.TestCase):
    """The style + handles go to the render process (its args 2 and 8); the process is replaced by a stand-in."""

    def setUp(self):
        self.img = synthetic_kitchen(600, 400)
        self.doc = P.FakeMapProvider().auto_map(self.img).map
        self.seen = []

        def child(target, args, deadline, extra_env=None):
            self.seen.append(args)
            return {"after_raw": self.img.copy(), "paint_mask": np.zeros(self.img.shape[:2], bool), "engine": "stand-in"}
        self.patch = mock.patch.object(P, "_run_child", child)
        self.patch.start()
        self.eng = P.YuvalRenderEngine(30.0)

    def tearDown(self):
        self.patch.stop()

    def test_default_is_slab_with_no_handles_argument(self):
        self.eng.render(self.img, self.doc, "#4A4F55")
        self.assertEqual((self.seen[0][2], self.seen[0][8]), ("slab", None))

    def test_style_and_handles_reach_the_render_process(self):
        self.eng.render(self.img, self.doc, "#4A4F55", style="shaker", handles="none")
        self.eng.render(self.img, self.doc, "#4A4F55", style="slab", handles="integrated")
        self.assertEqual([(a[2], a[8]) for a in self.seen], [("shaker", "none"), ("slab", "integrated")])

    def test_unknown_style_or_handles_is_refused(self):
        with self.assertRaises(ValueError):
            self.eng.render(self.img, self.doc, "#4A4F55", style="baroque")
        with self.assertRaises(ValueError):
            self.eng.render(self.img, self.doc, "#4A4F55", handles="bar")
        self.assertEqual(self.seen, [])


class HandlelessDoorPullTest(unittest.TestCase):
    """Owner's eye FIX 1: in Handleless the base doors get the top pull too. The vendor planner (handle_plan.plan,
    `below_of`) reads a plinth right under a base door as the lower unit of an oven tower and calls the door a wall
    cabinet without a pull; for integrated-pull jobs the planner is given the fronts without the plinths."""
    DOOR = {"id": "D1", "type": "front", "kind": "door", "sides": ["T1", "R1", "B1", "L1"], "quad": [[100, 100], [400, 100], [400, 700], [100, 700]]}
    PLINTH = {"id": "P1", "type": "plinth", "kind": "plinth", "sides": ["T2", "R2", "B2", "L2"], "quad": [[100, 705], [400, 705], [400, 780], [100, 780]]}

    def setUp(self):
        P._yuval_engine()
        import handle_plan
        self.hp = handle_plan

    def role(self):
        return self.hp.plan([dict(self.DOOR), dict(self.PLINTH)], None, 1512)["D1"]["role"]

    def test_vendor_planner_alone_calls_the_door_a_wall_cabinet(self):
        self.assertEqual(self.role(), "wall_door")          # the cause, as the vendor copy has it (unchanged)

    def test_integrated_jobs_plan_base_doors_over_a_plinth(self):
        with P.plinths_out_of_handle_plan():
            self.assertEqual(self.role(), "base_door")
        self.assertEqual(self.role(), "wall_door")          # restored after the job

    def test_only_integrated_render_jobs_get_it(self):
        seen = []
        ew = P._yuval_engine()
        with mock.patch.object(ew, "render_job", lambda args: seen.append(self.role()) or {}):
            for handles in ("integrated", "none", None):
                P._yuval_render_job(("f", "#000000", "slab", 100, 95, 3, 16, "map_final.json", handles))
        self.assertEqual(seen, ["base_door", "wall_door", "wall_door"])


class FormexDesignsColoursTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = SIM.load_makers()["formex"]
        cls.doc = json.loads((SERVER / "sim" / "makers" / "formex.json").read_text(encoding="utf-8"))

    def test_three_designs_flat_first(self):
        self.assertEqual([x["profile"] for x in self.m["models"]], ["flat", "frame", "handleless"])
        self.assertEqual(self.m["models"][0]["code"], "CT-ACRYL")

    def test_generic_codes_are_not_shown_but_the_real_one_is(self):
        # owner's eye FIX 3: SHAKER / HANDLELESS only repeat the name; CT-ACRYL is a real code and stays
        self.assertEqual([x["show_code"] for x in self.m["models"]], [True, False, False])
        raw = json.loads((SERVER / "sim" / "makers" / "demo.json").read_text(encoding="utf-8"))
        self.assertTrue(all(x["show_code"] for x in SIM.parse_maker(raw)["models"]))   # default: shown
        bad = json.loads(json.dumps(self.doc))
        bad["models"][1]["show_code"] = "no"
        with self.assertRaises(SIM.MakerInvalid):
            SIM.parse_maker(bad)

    def test_new_designs_have_generic_names(self):
        names = {x["profile"]: x["name"] for x in self.m["models"][1:]}
        self.assertEqual(names["frame"], {"he": "שייקר", "en": "Shaker"})
        self.assertEqual(names["handleless"]["en"], "Handleless")
        for x in self.m["models"][1:]:
            text = json.dumps(x, ensure_ascii=False).lower()
            for word in ("formex", "פורמקס", "cleantech", "acryl", "ct-"):
                self.assertNotIn(word, text)

    def test_four_new_colours_shown_with_drawn_chips(self):
        shown = {c["code"]: c for c in self.m["colours"]}
        for code, hx in (("AC15", "#A19E95"), ("AC16", "#414D43"), ("AC17", "#BEA795"), ("AC18", "#F3E9D4")):
            self.assertIn(code, shown)
            self.assertEqual(shown[code]["hex"], hx)
            self.assertIsNone(shown[code]["image"])      # no Formex picture: the app fills the chip with the hex
        self.assertEqual(len(shown), 14)

    def test_hidden_colours_stay_hidden(self):
        shown = {c["code"] for c in self.m["colours"]}
        hidden = {c["code"] for c in self.doc["colours"] if c.get("hidden")}
        self.assertEqual(hidden, {"AC07", "AC11"})
        self.assertFalse(hidden & shown)


if __name__ == "__main__":
    unittest.main()
