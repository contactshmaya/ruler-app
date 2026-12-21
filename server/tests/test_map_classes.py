"""D-96: the three not-quoted classes on the server – schema enum, migration of old maps, what the render paints ($0)."""
import copy
import os
import sys
import unittest

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SERVER)

from cloud.mapdoc import MapInvalid, migrate_map, validate_map  # noqa: E402
from cloud.providers import paints  # noqa: E402

LINES = {"t": [[0, 0], [10, 0]], "r": [[10, 0], [10, 10]], "b": [[0, 10], [10, 10]], "l": [[0, 0], [0, 10]]}
SIDES = ["t", "r", "b", "l"]


def front(i, **kw):
    return {"id": i, "type": "front", "kind": "door", "sides": SIDES, **kw}


class MapClassesTest(unittest.TestCase):
    def test_enum_is_checked(self):
        validate_map({"lines": LINES, "fronts": [front("A", quote=False, not_quoted="paint_only")]})
        with self.assertRaises(MapInvalid):
            validate_map({"lines": LINES, "fronts": [front("A", quote=False, not_quoted="maybe")]})

    def test_old_map_migrates(self):
        doc = {"lines": LINES, "fronts": [
            front("OLD", quote=False),                                         # old switch: out and not painted
            front("IN"),                                                       # untouched
            front("STALE", quote=True, not_quoted="paint_only"),               # quoted: the reason is dropped
            {"id": "FR", "type": "appliance", "kind": "appliance", "sides": SIDES, "quote": True},
            {"id": "PL", "type": "plinth", "kind": "plinth", "sides": SIDES, "quote": False},
            {"id": "XF", "type": "frame", "sides": SIDES, "quote": True},
        ]}
        self.assertEqual(sorted(migrate_map(doc)), ["FR", "OLD", "STALE", "XF"])
        f = {x["id"]: x for x in doc["fronts"]}
        self.assertEqual(f["OLD"]["not_quoted"], "not_replaced")
        self.assertNotIn("not_quoted", f["STALE"])
        self.assertIs(f["STALE"]["quote"], True)
        # D-119: appliance / other parts lose quote true, and the map keeps a note of them (same as web migrateMap)
        self.assertNotIn("quote", f["FR"])
        self.assertNotIn("quote", f["XF"])
        self.assertEqual(doc["quote_moved_out"], ["FR", "XF"])
        self.assertIs(f["PL"]["quote"], False)
        self.assertNotIn("not_quoted", f["PL"])
        again = copy.deepcopy(doc)
        self.assertEqual(migrate_map(again), [])                               # idempotent
        self.assertEqual(again, doc)

    def test_moved_out_note_same_as_web(self):
        """Same case as web classes.test.ts 'D-119: a new moved-out part joins the note once'."""
        doc = {"lines": LINES, "quote_moved_out": ["FR"], "fronts": [
            {"id": "FR", "type": "appliance", "kind": "appliance", "sides": SIDES, "quote": True},
            {"id": "OV", "type": "appliance", "kind": "appliance", "sides": SIDES, "quote": False},
            {"id": "RC", "type": "recess", "sides": SIDES, "quote": True},
            {"id": "G", "type": "glass", "kind": "door", "sides": SIDES, "quote": True},
        ]}
        self.assertEqual(migrate_map(doc), ["FR", "RC"])
        self.assertEqual(doc["quote_moved_out"], ["FR", "RC"])
        self.assertEqual([x.get("quote") for x in doc["fronts"]], [None, False, None, True])

    def test_validate_keeps_the_note(self):
        doc = validate_map({"lines": LINES, "fronts": [{"id": "A", "type": "appliance", "sides": SIDES, "quote": True}]})
        self.assertEqual(doc["quote_moved_out"], ["A"])
        with self.assertRaises(MapInvalid):
            validate_map({"lines": LINES, "fronts": [], "quote_moved_out": "A"})

    def test_validate_returns_migrated_map(self):
        doc = validate_map({"lines": LINES, "fronts": [front("A", quote=False)]})
        self.assertEqual(doc["fronts"][0]["not_quoted"], "not_replaced")

    def test_render_paints_by_class(self):
        self.assertTrue(paints(front("Q")))
        self.assertTrue(paints(front("P", quote=False, not_quoted="paint_only")))
        self.assertFalse(paints(front("K", quote=False, not_quoted="not_replaced")))
        self.assertFalse(paints(front("OLD", quote=False)))                    # unmigrated old map: as before
        self.assertFalse(paints({"id": "A", "type": "appliance", "sides": SIDES, "not_quoted": "paint_only"}))
        self.assertFalse(paints({"id": "G", "type": "glass", "kind": "door", "sides": SIDES}))
        self.assertFalse(paints({"id": "A", "type": "appliance", "sides": SIDES, "quote": True}))  # quoted, never painted
        self.assertFalse(paints({"id": "X", "type": "frame", "sides": SIDES, "quote": True}))


if __name__ == "__main__":
    unittest.main()
