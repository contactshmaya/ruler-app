"""Unit tests for the local editor server's snap (synthetic image only, no customer photos).

Run from server/:  .venv/Scripts/python -m unittest discover -s tests -v
"""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tempfile
# never open the folder used last on this PC (it may be the owner's own data): an empty app-data folder, no RULER_SET
os.environ.pop("RULER_SET", None)
os.environ["RULER_APP_DATA"] = tempfile.mkdtemp(prefix="ruler-app-test-")

from app import snap_lines  # noqa: E402
from engine.quads import quads, intersect  # noqa: E402


def synthetic_kitchen():
    """Grey wall, two light doors side by side with a 3 px dark gap; door tops at y=100, bottoms at y=300."""
    img = np.full((400, 500, 3), 90, np.uint8)
    img[100:300, 50:248] = 200
    img[100:300, 251:450] = 200
    return img


def spec_with_top_at(y):
    return {
        "lines": {"T": [[0, y], [500, y]], "B": [[0, 300], [500, 300]],
                  "L": [[50, 0], [50, 400]], "M": [[249.5, 0], [249.5, 400]], "R": [[450, 0], [450, 400]]},
        "fronts": [{"id": "D1", "type": "front", "kind": "door", "sides": ["T", "M", "B", "L"]},
                   {"id": "D2", "type": "front", "kind": "door", "sides": ["T", "R", "B", "M"]}],
    }


class TestQuads(unittest.TestCase):
    def test_intersect(self):
        np.testing.assert_allclose(intersect([[0, 10], [10, 10]], [[3, 0], [3, 5]]), [3, 10])

    def test_quad_order(self):
        q = quads(spec_with_top_at(100))["D1"]
        np.testing.assert_allclose(q, [[50, 100], [249.5, 100], [249.5, 300], [50, 300]])


class TestSnap(unittest.TestCase):
    def test_rough_top_snaps_to_door_edge(self):
        img = synthetic_kitchen()
        out = snap_lines(spec_with_top_at(106), img, ["T"], 10)
        (x0, y0), (x1, y1) = out["T"]["line"]
        self.assertEqual(out["T"]["action"], "moved")
        # the edge is the step between rows 99 (wall) and 100 (door): within 1 px of y = 99.5
        self.assertLess(abs((y0 + y1) / 2 - 99.5), 1.0)

    def test_only_requested_lines_returned(self):
        out = snap_lines(spec_with_top_at(104), synthetic_kitchen(), ["T"], 10)
        self.assertEqual(set(out), {"T"})

    def test_fixed_line_not_moved(self):
        s = spec_with_top_at(106)
        s["fixed_lines"] = ["T"]
        out = snap_lines(s, synthetic_kitchen(), ["T"], 10)
        self.assertNotEqual(out["T"]["action"], "moved")


if __name__ == "__main__":
    unittest.main()
