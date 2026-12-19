"""T-024 (D-178): glass fronts on the server – the shared paint cases (schema/rules.cases.json "glass", also run by
web/src/core/glass.test.ts), the provisional `glass_hint` field in the map schema, and what the renderer gets ($0)."""
import copy
import json
import os
import sys
import unittest
from pathlib import Path

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SERVER)

from cloud.mapdoc import MapInvalid, validate_map  # noqa: E402
from cloud.providers import engine_map, paints  # noqa: E402

CASES = json.loads((Path(__file__).resolve().parents[2] / "schema" / "rules.cases.json").read_text(encoding="utf-8"))["glass"]["cases"]
LINES = {"t": [[0, 0], [10, 0]], "r": [[10, 0], [10, 10]], "b": [[0, 10], [10, 10]], "l": [[0, 0], [0, 10]]}
SIDES = ["t", "r", "b", "l"]


def doc_of(cases):
    return {"lines": LINES, "fronts": [{**c["front"], "sides": SIDES} for c in cases]}


class GlassTest(unittest.TestCase):
    def test_shared_paint_cases(self):
        for c in CASES:
            with self.subTest(c["front"]["id"]):
                self.assertEqual(paints({**c["front"], "sides": SIDES}), c["paints"])

    def test_renderer_gets_only_painted_fronts(self):
        ids = [f["id"] for f in engine_map(doc_of(CASES))["fronts"]]
        self.assertEqual(ids, [c["front"]["id"] for c in CASES if c["paints"]])
        # the hint is not sent to the renderer (allow-list) and changes nothing there
        self.assertNotIn("glass_hint", engine_map(doc_of(CASES))["fronts"][1])

    def test_glass_hint_in_schema_and_kept(self):
        doc = doc_of(CASES)
        before = copy.deepcopy(doc)
        self.assertEqual(validate_map(doc), before)                  # glass maps come back unchanged
        bad = doc_of([{"front": {"id": "H", "type": "front", "kind": "door", "glass_hint": "yes"}}])
        with self.assertRaises(MapInvalid):
            validate_map(bad)


if __name__ == "__main__":
    unittest.main()
