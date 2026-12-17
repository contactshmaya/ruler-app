"""Elevation (b): opening / hinges / handle fields – the engine checks the same schema and rules as the web ($0)."""
import os
import sys
import unittest

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SERVER)

from cloud.mapdoc import MapInvalid, validate_map  # noqa: E402

LINES = {"t": [[0, 0], [10, 0]], "r": [[10, 0], [10, 10]], "b": [[0, 10], [10, 10]], "l": [[0, 0], [0, 10]]}
SIDES = ["t", "r", "b", "l"]


def doc(**kw):
    return {"lines": LINES, "fronts": [{"id": "A", "type": "front", "kind": "door", "sides": SIDES, **kw}]}


class MapOpeningsTest(unittest.TestCase):
    def test_valid(self):
        validate_map(doc(opening="hinge_left", opening_src="guess"))
        validate_map(doc(opening="hinge_right", opening_src="set", hinges=2,
                         hinge_cups=[{"edge": "top", "mm": 100}, {"edge": "bottom", "mm": 100}],
                         handle={"type": "bar", "place": "top"}))
        validate_map(doc(opening="lift_up", hinges=3))
        validate_map({**doc(opening="drawer"), "handle_default": {"type": "knob"}})
        validate_map(doc(opening="hinge_left", hinges=3.0))     # JSON Schema: 3.0 is an integer – Zod reads it so too
        validate_map(doc(opening="hinge_left", opening_src="set", set_by="measurer"))   # D-159: who set it
        validate_map(doc(opening="hinge_left", opening_src="set", set_by="carpenter"))

    def test_schema_refuses(self):
        for bad in (dict(opening="sideways"), dict(opening_src="maybe"), dict(opening="hinge_left", set_by="boss"), dict(opening="hinge_left", hinges=7),
                    dict(opening="hinge_left", hinges=2.5), dict(opening="hinge_left", hinges=True), dict(opening="hinge_left", hinges=7.0),
                    dict(opening="hinge_left", hinges=-1), dict(handle={"type": "bar", "place": "left"}),
                    dict(handle={"place": "top"}),
                    dict(opening="hinge_left", hinges=1, hinge_cups=[{"edge": "middle", "mm": 1}]),
                    dict(opening="hinge_left", hinges=1, hinge_cups=[{"edge": "top", "mm": -1}])):
            with self.subTest(bad=bad), self.assertRaises(MapInvalid):
                validate_map(doc(**bad))
        with self.assertRaises(MapInvalid):
            validate_map({**doc(), "handle_default": {"type": "lever"}})

    def test_rules_the_schema_cant_say(self):
        with self.assertRaises(MapInvalid):                 # an appliance has no opening
            validate_map({"lines": LINES, "fronts": [{"id": "A", "type": "appliance", "sides": SIDES, "opening": "fixed"}]})
        with self.assertRaises(MapInvalid):                 # a drawer has no hinges
            validate_map(doc(opening="drawer", hinges=2))
        with self.assertRaises(MapInvalid):                 # one cup per hinge
            validate_map(doc(opening="hinge_left", hinges=2, hinge_cups=[{"edge": "top", "mm": 100}]))
        with self.assertRaises(MapInvalid):                 # cups need the count
            validate_map(doc(opening="hinge_left", hinge_cups=[{"edge": "top", "mm": 100}]))


if __name__ == "__main__":
    unittest.main()
