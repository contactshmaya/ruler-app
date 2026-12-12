"""I18 straighten to perspective (vp_correct) through the editor server. Synthetic image only, no customer photos."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tempfile
# never open the folder used last on this PC (it may be the owner's own data): an empty app-data folder, no RULER_SET
os.environ.pop("RULER_SET", None)
os.environ["RULER_APP_DATA"] = tempfile.mkdtemp(prefix="ruler-app-test-")

from app import straighten_lines  # noqa: E402


def kitchen():
    """Four light doors on a grey wall, all edges exactly vertical (x = 50, 150, 250, 350, 450)."""
    img = np.full((400, 520, 3), 90, np.uint8)
    for x0 in (50, 151, 251, 351):
        img[100:300, x0 + 1:x0 + 99] = 200
    return img


def spec(tilt):
    xs = [50, 150.5, 250.5, 350.5, 450]
    lines = {f"V{i}": [[x, 0], [x, 400]] for i, x in enumerate(xs)}
    lines["V2"] = [[250.5 - tilt, 0], [250.5 + tilt, 400]]                     # one edge drawn tilted
    lines.update({"T": [[0, 100], [520, 100]], "B": [[0, 300], [520, 300]]})
    fronts = [{"id": f"D{i}", "type": "front", "kind": "door", "sides": ["T", f"V{i + 1}", "B", f"V{i}"]} for i in range(4)]
    return {"lines": lines, "fronts": fronts}


class TestStraighten(unittest.TestCase):
    def test_tilted_edge_turned_upright(self):
        out = straighten_lines(spec(4), kitchen())
        v2 = out["V2"]
        self.assertTrue(v2["apply"], v2["action"])
        (x0, _), (x1, _) = v2["line"]
        self.assertLess(abs(x1 - x0), 8 - 3)                                    # much less tilted than before (8 px)

    def test_straight_map_left_alone(self):
        out = straighten_lines(spec(0), kitchen())
        self.assertFalse(any(e["apply"] and e["action"] != "ok" for e in out.values()))


if __name__ == "__main__":
    unittest.main()
