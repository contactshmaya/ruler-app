"""T-121: a finished sim auto map carries the painted fronts' outlines, so the app's first tap on a colour / model
swatch flashes exactly the fronts the render will change (the render's own `paints` rule: no glass, no "client keeps
it"; "paint, don't quote" included). $0: fake provider, synthetic kitchen.

Run from server/:  .venv/Scripts/python -m unittest tests.test_sim_flash_t121 -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.providers import paints  # noqa: E402
from engine.quads import quads  # noqa: E402
from tests.test_sim_t073 import SimCase, rid  # noqa: E402


class SimOutlinesTest(SimCase):
    def owner(self):
        return self.sim.user_of("demo", self.visitor)

    def test_done_map_holds_one_quad_per_painted_front(self):
        pid, job = self.mapped()
        out = job["outlines"]
        self.assertIsInstance(out, list)
        self.assertEqual(len(out), job["fronts"])
        self.assertGreater(len(out), 0)
        doc = self.sim.repo.latest_map(self.owner(), pid).map
        want = quads({"lines": doc["lines"], "fronts": [f for f in doc["fronts"] if paints(f)]})
        got = sorted(tuple(tuple(p) for p in q) for q in out)
        exp = sorted(tuple((round(float(x), 1), round(float(y), 1)) for x, y in q) for q in want.values())
        self.assertEqual(got, exp)
        for q in out:
            self.assertEqual(len(q), 4)

    def test_unpainted_fronts_are_not_outlined(self):
        pid, job = self.mapped()
        mv = self.sim.repo.latest_map(self.owner(), pid)
        fronts = mv.map["fronts"]
        self.assertGreaterEqual(len(fronts), 3)
        fronts[0]["quote"], fronts[0]["not_quoted"] = False, "not_replaced"    # client keeps it: not painted
        fronts[1]["kind"] = "glass"                                          # glass: never painted by the sim
        fronts[2]["quote"], fronts[2]["not_quoted"] = False, "paint_only"    # paint, don't quote: painted
        self.sim.repo.save_map(self.owner(), pid, "edit", mv.map, mv.version)
        j = self.v.get(f"/api/v1/sim/demo/jobs/{job['job_id']}").json()
        self.assertEqual(len(j["outlines"]), sum(1 for f in fronts if paints(f)))
        self.assertEqual(len(j["outlines"]), len(job["outlines"]) - 2)

    def test_running_map_and_render_jobs_carry_no_outlines(self):
        pid, _ = self.mapped()
        r = self.v.post("/api/v1/sim/demo/renders", json={"photo_id": pid, "colour_code": "P318", "model_code": "Q101",
                                                           "request_id": rid()})
        self.assertEqual(r.status_code, 202, r.content)
        self.assertIsNone(r.json()["outlines"])
        r2 = self.upload()
        j = self.v.post("/api/v1/sim/demo/maps", json={"photo_id": r2.json()["photo_id"], "request_id": rid()})
        self.assertIsNone(j.json()["outlines"])                               # queued: no map yet


if __name__ == "__main__":
    unittest.main()
