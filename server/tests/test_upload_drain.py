"""T-033 join: early answers on the photo upload read the rest of the body first (cloud/limits.py BodyLimit._upload).

The upload route answers some requests before it reads the body (UPLOAD_NOT_ALLOWED, AUTH_REQUIRED, RATE_UPLOAD,
UPLOADS_BUSY, NOT_FOUND, PHOTO_LIMIT, a repeated request id). Answering with body bytes unread made the vite preview
proxy give the browser 502 / a reset instead of the answer (T-030 hand-off "batch web", QA item 9). Now the rest is
read and dropped before the answer, up to the upload limit and BodyLimit.DRAIN_S; past either it is not read further
and the answer says Connection: close. The refusal still comes before anything is stored; the drained bytes are not
kept anywhere (storage, rows, logs). All $0, synthetic bytes only."""
import asyncio
import json
import os
import sys
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.limits import BodyLimit  # noqa: E402
from tests import test_limits as L  # noqa: E402  (module import: its tests are not collected twice)
from tests.test_cloud_api import jpeg, rid, synthetic_kitchen  # noqa: E402

A, B = L.LimitsCase.A, L.LimitsCase.B
MARK = b"DRAIN-MARK-7f3a"                         # in every body piece; must never show up in a file or a log line
PIECE = MARK + b"x" * (16 * 1024 - len(MARK))     # 16 KB


class DrainCase(L.LimitsCase):
    def post(self, path, pieces, *, user=A, query="", headers=(), stall=False):
        """POST the body in pieces (no Content-Length unless given). Returns status, json, response headers, pieces
        read before the answer started, all pieces read, and the user's upload-slot count seen at every read."""
        st = {"read": 0, "at_start": None, "status": None, "headers": [], "body": b"", "slots": []}

        async def receive():
            st["slots"].append(self.app.state.uploads.count(user))
            if st["read"] < len(pieces):
                st["read"] += 1
                more = st["read"] < len(pieces) or stall
                return {"type": "http.request", "body": pieces[st["read"] - 1], "more_body": more}
            await asyncio.sleep(3600)

        async def send(m):
            if m["type"] == "http.response.start":
                st["at_start"], st["status"], st["headers"] = st["read"], m["status"], m.get("headers", [])
            elif m["type"] == "http.response.body":
                st["body"] += m.get("body", b"")

        hdrs = [(b"authorization", f"Bearer fake:{user}".encode()), (b"accept-language", b"en"),
                (b"content-type", b"image/jpeg"), *headers] if user else [*headers]
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
                 "path": path, "raw_path": path.encode(), "query_string": (query or f"request_id={rid()}").encode(),
                 "root_path": "", "server": ("test", 80), "client": ("127.0.0.1", 1), "headers": hdrs}
        asyncio.run(self.app(scope, receive, send))
        st["json"] = json.loads(st["body"])
        st["close"] = (b"connection", b"close") in [(k.lower(), v) for k, v in st["headers"]]
        return st

    def files_with_mark(self):
        hits = []
        for root, _dirs, names in os.walk(self.tmp):
            for n in names:
                with open(os.path.join(root, n), "rb") as f:
                    if MARK in f.read():
                        hits.append(n)
        return hits

    def assert_drained(self, st, status, reason, n):
        self.assertEqual((st["status"], st["json"].get("reason")), (status, reason), st["json"])
        self.assertEqual((st["at_start"], st["read"]), (n, n))      # whole body read before the answer went out
        self.assertFalse(st["close"])                                # the connection may stay open
        self.assertEqual(self.app.state.uploads.count(A), 0)


class TestEarlyAnswersDrainTheBody(DrainCase):
    def test_upload_not_allowed_drained_nothing_stored_nothing_logged(self):
        self.make(invites="list", invite_allowlist=(A, B), raw_upload_allowlist=(B,))
        pid = self.project()
        with self.assertLogs("ruler", level="DEBUG") as logs:
            st = self.post(f"/api/v1/projects/{pid}/photos", [PIECE] * 40)        # 640 KB, under the 25 MB limit
        self.assert_drained(st, 403, "UPLOAD_NOT_ALLOWED", 40)
        self.assertTrue(any("no raw-upload flag" in m for m in logs.output))      # refused before the body (D-196)
        self.assertFalse(any("DRAIN-MARK" in m for m in logs.output))
        self.assertEqual(self.app.state.repo.list_photos(A, pid), [])
        self.assertEqual(self.files_with_mark(), [])
        self.assertEqual(self.a.get(f"/api/v1/projects/{pid}").json()["photos"], [])

    def test_every_early_refusal_and_the_repeat_drained(self):
        self.make(max_photos_per_project=1, rate_upload=(2, 100), uploads_per_user=1)
        pid = self.project()
        path = f"/api/v1/projects/{pid}/photos"
        st = self.post(path, [PIECE] * 8, user=None)
        self.assert_drained(st, 401, "AUTH_REQUIRED", 8)
        st = self.post(f"/api/v1/projects/{uuid.uuid4()}/photos", [PIECE] * 8)
        self.assert_drained(st, 404, "NOT_FOUND", 8)
        self.assertEqual(st["slots"], [0] * 8)                  # the slot was back before the drain began
        again = rid()
        self.assertEqual(self.a.post(path, content=jpeg(synthetic_kitchen()), params={"request_id": again}).status_code,
                         201)                                       # rate 2 of 2 used from here on
        st = self.post(path, [PIECE] * 8, query=f"request_id={again}")
        self.assertEqual((st["status"], st["at_start"], st["read"], st["close"]), (429, 8, 8, False))
        self.assertEqual(st["json"]["reason"], "RATE_UPLOAD")
        self.app.state.rate.rules["upload"] = ((100, 60.0), (100, 3600.0))
        st = self.post(path, [PIECE] * 8, query=f"request_id={again}")    # the repeat answers 200, body unread
        self.assertEqual((st["status"], st["at_start"], st["read"], st["close"]), (200, 8, 8, False))
        self.assertEqual(st["slots"], [0] * 8)
        st = self.post(path, [PIECE] * 8)
        self.assert_drained(st, L.STATUS["PHOTO_LIMIT"], "PHOTO_LIMIT", 8)
        self.assertTrue(self.app.state.uploads.enter(A))            # another upload of A is in its slot
        try:
            st = self.post(path, [PIECE] * 8)
        finally:
            self.app.state.uploads.leave(A)
        self.assert_drained(st, 429, "UPLOADS_BUSY", 8)
        self.assertEqual(len(self.app.state.repo.list_photos(A, pid)), 1)
        self.assertEqual(self.files_with_mark(), [])

    def test_drain_stops_at_the_upload_limit_and_closes(self):
        self.make(max_upload_mb=1, invites="list", invite_allowlist=(A,), raw_upload_allowlist=())
        pid = self.project()
        st = self.post(f"/api/v1/projects/{pid}/photos", [PIECE] * 200)             # 3.2 MB sent, limit 1 MB
        self.assertEqual((st["status"], st["json"]["reason"]), (403, "UPLOAD_NOT_ALLOWED"))
        self.assertEqual(st["read"], 65)               # 64 x 16 KB = 1 MB is still in; the 65th is past it: stop
        self.assertTrue(st["close"])
        self.assertEqual(self.files_with_mark(), [])

    def test_stalled_body_waits_at_most_drain_s_then_closes(self):
        with mock.patch.object(BodyLimit, "DRAIN_S", 0.3):
            self.make(invites="list", invite_allowlist=(A,), raw_upload_allowlist=())   # middleware built with 0.3 s
            pid = self.project()
            st = self.post(f"/api/v1/projects/{pid}/photos", [PIECE] * 2, stall=True)   # more_body, then nothing
        self.assertEqual((st["status"], st["json"]["reason"], st["read"], st["close"]), (403, "UPLOAD_NOT_ALLOWED", 2,
                                                                                         True))

    def test_too_large_is_not_drained(self):
        self.make(max_upload_mb=1)
        pid = self.project()
        path = f"/api/v1/projects/{pid}/photos"
        st = self.post(path, [PIECE] * 200, headers=[(b"content-length", str(200 * len(PIECE)).encode())])
        self.assertEqual((st["status"], st["json"]["reason"], st["read"]), (413, "PHOTO_TOO_LARGE", 0))
        st = self.post(path, [PIECE] * 200)            # no Content-Length: the route counts and stops past 1 MB
        self.assertEqual((st["status"], st["json"]["reason"]), (413, "PHOTO_TOO_LARGE"))
        self.assertEqual(st["read"], 65)
        self.assertTrue(st["close"])
        self.assertEqual(self.app.state.repo.list_photos(A, pid), [])
        self.assertEqual(self.files_with_mark(), [])

    def test_normal_upload_unchanged(self):
        self.make()
        pid = self.project()
        data = jpeg(synthetic_kitchen())
        half = len(data) // 2
        st = self.post(f"/api/v1/projects/{pid}/photos", [data[:half], data[half:]])
        self.assertEqual((st["status"], st["read"], st["close"]), (201, 2, False))
        self.assertEqual(len(self.app.state.repo.list_photos(A, pid)), 1)
        self.assertEqual(self.app.state.uploads.count(A), 0)


class TestEarlyAnswersDrainSupabase(TestEarlyAnswersDrainTheBody):
    SUPABASE = True

    def files_with_mark(self):
        return [k for (_b, k), v in self.fake.objects.items() if MARK in v]


if __name__ == "__main__":
    unittest.main()
