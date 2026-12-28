"""T-154 r2 (rulebook a2) on the local editor server (server/app.py save_map), where the owner's checked maps are made:
the same carried-mark rule as the cloud put_map (one helper, cloud/mapdoc.stale_marks). Temp folders, synthetic maps."""
import copy
import json
import os
import sys
import tempfile
import time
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

    # ---- r4 (Vera): a mark is fresh only if its value was never saved before; else only on the map it was set on ----
    @staticmethod
    def _moved(m, dy):
        m = copy.deepcopy(m)
        m["lines"]["B"] = [[0, 300 + dy], [600, 300 + dy]]
        return m

    def test_r4_dropped_mark_resent_on_the_next_save_is_refused(self):
        checked = self.put({**BASE, "owner_checked": OWNER})
        self.assertNotIn("owner_checked", self.put(self._moved(checked, 4)))
        again = self.put({**self._moved(checked, 8), "owner_checked": OWNER})
        self.assertNotIn("owner_checked", again)

    def test_r4_dropped_mark_resent_after_a_markless_version_is_refused(self):
        self.put({**BASE, "owner_checked": OWNER})
        self.put(self._moved(BASE, 4))
        again = self.put({**self._moved(BASE, 6), "owner_checked": OWNER})
        self.assertNotIn("owner_checked", again)

    def test_r4_dropped_mark_resent_after_a_restart_is_refused(self):
        """The seen-marks index is rebuilt once from the history when its file is missing (older edit folders)."""
        self.put({**BASE, "owner_checked": OWNER})
        self.put(self._moved(BASE, 4))
        idx = app._marks_index_path("k1", "hand") if hasattr(app, "_marks_index_path") else None
        if idx is not None and idx.exists():
            idx.unlink()
        again = self.put({**self._moved(BASE, 6), "owner_checked": OWNER})
        self.assertNotIn("owner_checked", again)

    def test_r4_new_owner_check_after_an_edit_is_saved(self):
        self.put({**BASE, "owner_checked": OWNER})
        self.put(self._moved(BASE, 4))
        saved = self.put({**self._moved(BASE, 4), "owner_checked": "2026-12-08T09:00:00.000Z"})
        self.assertEqual(saved.get("owner_checked"), "2026-12-08T09:00:00.000Z")

    def test_r4_unchanged_map_keeps_the_mark_also_after_an_unmark_and_redo(self):
        self.put({**BASE, "owner_checked": OWNER})
        self.put(BASE)                                                   # undo of the check
        self.assertEqual(self.put({**BASE, "owner_checked": OWNER}).get("owner_checked"), OWNER)


    # ---- r5 (Vera): an index that lacks a value (crash between the two writes, an old editor) is rebuilt ----
    def test_r5_index_missing_the_value_is_rebuilt_and_the_mark_stays_dropped(self):
        self.put({**BASE, "owner_checked": OWNER})
        self.put(self._moved(BASE, 4))
        idx = app._marks_index_path("k1", "hand")
        idx.write_text(json.dumps({"owner_checked": {}}), encoding="utf-8")        # the value lost from the index
        again = self.put({**self._moved(BASE, 6), "owner_checked": OWNER})
        self.assertNotIn("owner_checked", again)

    def test_r5_history_written_by_an_old_editor_after_the_index_is_read(self):
        self.put(BASE)
        h = app._history_path("k1", "hand")
        with h.open("a", encoding="utf-8", newline="\n") as f:                 # an old editor saved a check, no index
            f.write(json.dumps({**BASE, "owner_checked": OWNER}, separators=(",", ":")) + "\n")
        os.utime(h, (time.time() + 5, time.time() + 5))
        again = self.put({**self._moved(BASE, 6), "owner_checked": OWNER})      # stale tab re-sends it on another map
        self.assertNotIn("owner_checked", again)

if __name__ == "__main__":
    unittest.main()
