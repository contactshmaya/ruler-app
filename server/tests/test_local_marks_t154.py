"""T-154 r2 (rulebook a2) on the local editor server (server/app.py save_map), where the owner's checked maps are made:
the same carried-mark rule as the cloud put_map (one helper, cloud/mapdoc.stale_marks). Temp folders, synthetic maps."""
import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# never open the folder used last on this PC (it may be the owner's own data): an empty app-data folder, no RULER_SET
os.environ.pop("RULER_SET", None)
os.environ["RULER_APP_DATA"] = tempfile.mkdtemp(prefix="ruler-app-test-")

import app  # noqa: E402

BASE = {"lines": {"T": [[0, 100], [600, 100]], "B": [[0, 300], [600, 300]],
                  "L": [[0, 0], [0, 400]], "R": [[200, 0], [200, 400]]},
        "fronts": [{"id": "A", "type": "front", "kind": "door", "sides": ["T", "R", "B", "L"]}]}
OWNER = "2026-12-06T19:42:40.711Z"
CARP = "2026-12-06T19:45:00.000Z"


class TestLocalMarks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "ruler" / "bench_d42").mkdir(parents=True)
        (root / "ruler" / "bench_d42" / "k1.json").write_text("{}", encoding="utf-8")
        self.old = (app.RULER_DIR, app.DATA_DIR, app._set)
        app.RULER_DIR, app.DATA_DIR, app._set = root / "ruler", root / "data", None

    def tearDown(self):
        app.RULER_DIR, app.DATA_DIR, app._set = self.old
        self.tmp.cleanup()

    def put(self, m):
        app.save_map("k1", "hand", app.SaveBody(map=copy.deepcopy(m)))
        return json.loads(app._edit_paths("k1", "hand")[0].read_text(encoding="utf-8"))

    def test_check_on_an_unchanged_map_saves_and_stays(self):
        self.put(BASE)
        saved = self.put({**BASE, "owner_checked": OWNER, "carpenter_checked": CARP})
        self.assertEqual((saved.get("owner_checked"), saved.get("carpenter_checked")), (OWNER, CARP))
        again = self.put(saved)
        self.assertEqual((again.get("owner_checked"), again.get("carpenter_checked")), (OWNER, CARP))
        self.assertEqual(app.list_kitchens()["kitchens"][0]["checked"], ["hand"])

    def test_a_drag_with_the_old_mark_drops_it_file_and_history(self):
        checked = self.put({**BASE, "owner_checked": OWNER, "carpenter_checked": CARP})
        moved = copy.deepcopy(checked)
        moved["lines"]["B"] = [[0, 303.8], [600, 303.8]]                  # the hp04 case: DB moved 3.8 px, mark kept
        saved = self.put(moved)
        self.assertEqual(saved["lines"]["B"], [[0, 303.8], [600, 303.8]])
        self.assertNotIn("owner_checked", saved)
        self.assertNotIn("carpenter_checked", saved)
        last = app.get_history("k1", "hand")["versions"][-1]
        self.assertNotIn("owner_checked", last)
        self.assertEqual(app.list_kitchens()["kitchens"][0]["checked"], [])

    def test_a_new_mark_is_a_fresh_check(self):
        self.put({**BASE, "owner_checked": OWNER})
        moved = copy.deepcopy(BASE)
        moved["lines"]["B"] = [[0, 304], [600, 304]]
        saved = self.put({**moved, "owner_checked": "2026-12-07T10:00:00.000Z"})
        self.assertEqual(saved.get("owner_checked"), "2026-12-07T10:00:00.000Z")


if __name__ == "__main__":
    unittest.main()
