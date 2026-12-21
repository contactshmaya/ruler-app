"""Saved-version history (undo after a reload) and the error log. Temp folders only, no customer data."""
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


class TestHistory(unittest.TestCase):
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

    def save(self, n):
        app.save_map("k1", "agent", app.SaveBody(map={"lines": {}, "fronts": [], "n": n}))

    def test_versions_kept_in_order_without_repeats(self):
        for n in (1, 2, 2, 3):
            self.save(n)
        v = app.get_history("k1", "agent")["versions"]
        self.assertEqual([x["n"] for x in v], [1, 2, 3])
        self.assertEqual(json.loads(app._edit_paths("k1", "agent")[0].read_text(encoding="utf-8"))["n"], 3)

    def test_limit(self):
        for n in range(10):
            self.save(n)
        self.assertEqual([x["n"] for x in app.get_history("k1", "agent", limit=3)["versions"]], [7, 8, 9])

    def test_owner_checked_listed(self):
        # D-77: the kitchen list says which edited maps the owner marked as checked
        app.save_map("k1", "hand", app.SaveBody(map={"lines": {}, "fronts": [], "owner_checked": "2026-12-06T10:00:00Z"}))
        self.save(1)                                                    # agent edit, not checked
        k = app.list_kitchens()["kitchens"][0]
        self.assertEqual(k["checked"], ["hand"])
        self.assertEqual(sorted(k["edits"]), ["agent", "hand"])

    def test_no_history_yet(self):
        self.assertEqual(app.get_history("k1", "best")["versions"], [])

    def test_error_log_written(self):
        try:
            raise RuntimeError("boom")
        except RuntimeError as e:
            app.log_error("test", e)
        text = (app.DATA_DIR / "server-errors.log").read_text(encoding="utf-8")
        self.assertIn("RuntimeError: boom", text)

    def test_snap_failure_is_reported_not_crashing(self):
        body = app.SnapBody(kitchen="k1", map={"lines": {}, "fronts": []}, names=["X"], search_px=10)
        with self.assertRaises(app.HTTPException) as cm:
            app.snap(body)          # no photo for k1 -> PHOTO_MISSING (404), server stays up
        self.assertIn(cm.exception.status_code, (404, 422))

    def test_feedback_without_kitchen(self):
        # D-101: feedback works with no kitchen open; with one it also lands in that kitchen's edit log
        app.feedback(app.FeedbackBody(screen="editor", text="no kitchen yet"))
        app.feedback(app.FeedbackBody(screen="editor", text="on k1", kitchen="k1", base="agent"))
        rows = [json.loads(x) for x in (app.DATA_DIR / "feedback.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["text"] for r in rows], ["no kitchen yet", "on k1"])
        self.assertNotIn("k", rows[0])
        self.assertEqual(rows[1]["k"], "k1")
        log = app._edit_paths("k1", "agent")[1].read_text(encoding="utf-8")
        self.assertIn("on k1", log)
        self.assertNotIn("no kitchen yet", log)
        with self.assertRaises(app.HTTPException):
            app.feedback(app.FeedbackBody(screen="editor", text="x", kitchen="nope", base="agent"))

    def test_feedback_size_limits(self):
        # QA T-015: every free-text field is capped; an oversized body is refused (422 over HTTP) and nothing is written
        from fastapi.testclient import TestClient
        c = TestClient(app.app)
        ok = {"screen": "editor", "text": "fine"}
        self.assertEqual(c.post("/api/v1/feedback", json=ok).status_code, 200)
        for field, n in (("text", 5001), ("screen", 41), ("t", 41), ("kitchen", 201), ("base", 21)):
            r = c.post("/api/v1/feedback", json={**ok, field: "x" * n})
            self.assertEqual(r.status_code, 422, field)
        rows = (app.DATA_DIR / "feedback.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(rows), 1)


if __name__ == "__main__":
    unittest.main()
