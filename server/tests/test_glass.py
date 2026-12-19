"""T-024 (D-178): glass fronts on the server – the shared paint cases (schema/rules.cases.json "glass", also run by
web/src/core/glass.test.ts), the provisional `glass_hint` field in the map schema, what the renderer gets, and (r2) the
render request's `paint_included_glass` (the app's glass flag): included glass painted as a solid front ($0)."""
import copy
import json
import os
import sys
import unittest
from pathlib import Path

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SERVER)

from cloud.mapdoc import MapInvalid, validate_map  # noqa: E402
from cloud.providers import engine_map, included_glass_painted, paints  # noqa: E402
from tests.test_cloud_api import ApiCase, rid  # noqa: E402

CASES = json.loads((Path(__file__).resolve().parents[2] / "schema" / "rules.cases.json").read_text(encoding="utf-8"))["glass"]["cases"]
LINES = {"t": [[0, 0], [10, 0]], "r": [[10, 0], [10, 10]], "b": [[0, 10], [10, 10]], "l": [[0, 0], [0, 10]]}
SIDES = ["t", "r", "b", "l"]


def doc_of(cases):
    return {"lines": LINES, "fronts": [{**c["front"], "sides": SIDES} for c in cases]}


class GlassTest(unittest.TestCase):
    def test_shared_paint_cases(self):
        on = included_glass_painted(doc_of(CASES))["fronts"]
        for c, g in zip(CASES, on):
            with self.subTest(c["front"]["id"]):
                self.assertEqual(paints({**c["front"], "sides": SIDES}), c["paints_off"])     # request without the flag
                self.assertEqual(paints(g), c["paints"])                                      # paint_included_glass

    def test_renderer_gets_only_painted_fronts(self):
        ids = [f["id"] for f in engine_map(doc_of(CASES))["fronts"]]
        self.assertEqual(ids, [c["front"]["id"] for c in CASES if c["paints_off"]])
        ids = [f["id"] for f in engine_map(included_glass_painted(doc_of(CASES)))["fronts"]]
        self.assertEqual(ids, [c["front"]["id"] for c in CASES if c["paints"]])
        # the hint is not sent to the renderer (allow-list) and changes nothing there
        self.assertNotIn("glass_hint", engine_map(doc_of(CASES))["fronts"][1])

    def test_included_glass_becomes_its_solid_kind(self):
        doc = doc_of(CASES)
        before = copy.deepcopy(doc)
        by = {f["id"]: f for f in included_glass_painted(doc)["fronts"]}
        self.assertEqual(doc, before)                                         # a copy: the stored map is untouched
        self.assertEqual([(by[i]["type"], by[i]["kind"]) for i in ("GI", "GWI", "GPI", "KI")],
                         [("front", "door"), ("front", "drawer"), ("panel", "panel"), ("front", "door")])
        self.assertEqual([(by[i]["type"], by[i]["kind"]) for i in ("G", "GP", "K")],
                         [("glass", "door"), ("glass", "panel"), ("front", "glass")])     # not included: unchanged

    def test_glass_hint_in_schema_and_kept(self):
        doc = doc_of(CASES)
        before = copy.deepcopy(doc)
        self.assertEqual(validate_map(doc), before)                  # glass maps come back unchanged
        bad = doc_of([{"front": {"id": "H", "type": "front", "kind": "door", "glass_hint": "yes"}}])
        with self.assertRaises(MapInvalid):
            validate_map(bad)


class GlassRenderApiTest(ApiCase):
    """POST /jobs/render with and without paint_included_glass (the app's glass flag), fake renderer."""

    def painted(self, ph, **extra):
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(), "color": "#3b536b", **extra})
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual(j["status"], "done", j)
        return j["result"]["painted_px"]

    def test_included_glass_painted_only_with_the_flag(self):
        self.make()
        ph, _ = self.mapped_photo()
        mv = self.a.get(f"/api/v1/photos/{ph['photo_id']}/map").json()
        doc = mv["map"]
        solid = self.painted(ph)
        doors = [f for f in doc["fronts"] if f.get("type", "front") == "front" and f.get("kind") != "drawer"]
        doors[0].update(type="glass", quote=True)                            # included glass
        doors[1].update(type="glass")                                        # glass left as it is
        r = self.a.put(f"/api/v1/photos/{ph['photo_id']}/map", json={"map": doc, "base_version": mv["version"]})
        self.assertEqual(r.status_code, 200, r.content)
        off, on = self.painted(ph), self.painted(ph, paint_included_glass=True)
        self.assertLess(off, on)                                             # flag: the included one is painted
        self.assertLess(on, solid)                                           # the one left as it is never
        self.assertEqual(self.painted(ph, paint_included_glass=False), off)  # false = no flag, as before

    def test_same_request_id_with_other_glass_option_is_refused(self):
        self.make()
        ph, _ = self.mapped_photo()
        body = {"photo_id": ph["photo_id"], "request_id": rid(), "color": "#3b536b"}
        self.assertEqual(self.a.post("/api/v1/jobs/render", json=body).status_code, 202)
        r = self.a.post("/api/v1/jobs/render", json={**body, "paint_included_glass": True})
        self.assertEqual(r.json()["reason"], "REQUEST_ID_REUSED")


if __name__ == "__main__":
    unittest.main()
