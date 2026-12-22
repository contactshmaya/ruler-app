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
import time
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


class TestDrainCapByLogin(DrainCase):
    """T-035 (T-034 follow-up 5): the full drain (upload limit, DRAIN_S) only after the route accepted the login;
    otherwise at most ANON_DRAIN_BYTES (4 MiB) / ANON_DRAIN_S (10 s), then Connection: close (QA: a whole work image
    fits, worst case measured 3.47 MiB)."""
    ANON_PIECES = 4 * 1024 * 1024 // len(PIECE) + 1     # 257: the first piece past 4 MiB

    def test_anonymous_big_body_capped_and_closed(self):
        self.assertEqual((BodyLimit.ANON_DRAIN_BYTES, BodyLimit.ANON_DRAIN_S), (4 * 1024 * 1024, 10.0))
        self.make()                                                  # upload limit 25 MB
        pid = self.project()
        with self.assertLogs("ruler", level="DEBUG") as logs:
            st = self.post(f"/api/v1/projects/{pid}/photos", [PIECE] * 400, user=None)    # 6.4 MB, no token
        self.assertEqual((st["status"], st["json"]["reason"]), (401, "AUTH_REQUIRED"))
        self.assertEqual(st["read"], self.ANON_PIECES)              # 4 MiB in, the next piece is past it: stop
        self.assertEqual(st["at_start"], self.ANON_PIECES)
        self.assertTrue(st["close"])
        self.assertTrue(any("login accepted: False" in m for m in logs.output))
        self.assertFalse(any("DRAIN-MARK" in m for m in logs.output))
        self.assertEqual(self.files_with_mark(), [])

    def test_bad_or_expired_token_capped_too(self):
        self.make()
        pid = self.project()
        for token in ("fake:not-a-uuid", "nonsense", "a.b.c"):
            st = self.post(f"/api/v1/projects/{pid}/photos", [PIECE] * 400, user=None,
                           headers=[(b"authorization", f"Bearer {token}".encode())])
            self.assertEqual(st["status"], 401, token)
            self.assertEqual((st["read"], st["close"]), (self.ANON_PIECES, True), token)

    def test_not_invited_capped(self):
        self.make(invites="list", invite_allowlist=(B,))
        st = self.post(f"/api/v1/projects/{uuid.uuid4()}/photos", [PIECE] * 400)    # A: valid token, not invited
        self.assertEqual((st["status"], st["json"]["reason"]), (403, "NOT_INVITED"))
        self.assertEqual((st["read"], st["close"]), (self.ANON_PIECES, True))

    def test_anonymous_small_body_still_drained_cleanly(self):
        self.make()
        pid = self.project()
        st = self.post(f"/api/v1/projects/{pid}/photos", [PIECE] * 250, user=None)      # 4.0 MB < 4 MiB
        self.assert_drained(st, 401, "AUTH_REQUIRED", 250)

    def test_expired_login_full_work_image_answered_cleanly(self):
        """QA: a carpenter whose login ran out mid-upload sends a whole work image (3 MB here; worst case measured
        3.47 MiB): it is read whole (no close), and the answer is the clean 401 AUTH_EXPIRED."""
        from cloud.auth import SupabaseHS256Verifier, make_hs256_token
        secret, iss = "test-only-hs256-secret", "https://x.supabase.test/auth/v1"
        with mock.patch("cloud.api.FakeVerifier", lambda: SupabaseHS256Verifier(secret, iss)):
            self.make()
        token = make_hs256_token(secret, A, time.time() - 3600, iss=iss)
        st = self.post(f"/api/v1/projects/{uuid.uuid4()}/photos", [PIECE] * 192, user=None,       # 3 MB
                       headers=[(b"authorization", f"Bearer {token}".encode())])
        self.assert_drained(st, 401, "AUTH_EXPIRED", 192)
        st = self.post(f"/api/v1/projects/{uuid.uuid4()}/photos", [PIECE] * 400, user=None,       # 6.4 MB: capped
                       headers=[(b"authorization", f"Bearer {token}".encode())])
        self.assertEqual((st["status"], st["read"], st["close"]), (401, self.ANON_PIECES, True))

    def test_anonymous_stall_waits_at_most_anon_drain_s(self):
        with mock.patch.object(BodyLimit, "ANON_DRAIN_S", 0.3):
            self.make()                                              # DRAIN_S stays 30 s
            pid = self.project()
            t0 = time.monotonic()
            st = self.post(f"/api/v1/projects/{pid}/photos", [PIECE] * 2, user=None, stall=True)
            took = time.monotonic() - t0
        self.assertEqual((st["status"], st["read"], st["close"]), (401, 2, True))
        self.assertLess(took, 5.0)

    def test_logged_in_refusal_still_drains_in_full(self):
        """An accepted login keeps the T-033 join behaviour: a 6.4 MB body is read whole, no close."""
        self.make(invites="list", invite_allowlist=(A,), raw_upload_allowlist=())
        pid = self.project()
        with self.assertLogs("ruler", level="DEBUG") as logs:
            st = self.post(f"/api/v1/projects/{pid}/photos", [PIECE] * 400)
        self.assert_drained(st, 403, "UPLOAD_NOT_ALLOWED", 400)
        self.assertFalse(any("connection closed" in m for m in logs.output))
        self.assertEqual(self.files_with_mark(), [])

    def test_middleware_without_trusted_hook_caps_everyone(self):
        """The safe default: a BodyLimit built without `trusted` gives every early answer the small cap."""
        seen = []

        async def app(scope, receive, send):                         # answers at once, body unread
            await send({"type": "http.response.start", "status": 403, "headers": []})
            await send({"type": "http.response.body", "body": b"{}"})

        mw = BodyLimit(app, max_bytes=1024, upload_max_bytes=25 * 1024 * 1024, upload=lambda sc: True)
        n = {"i": 0}

        async def receive():
            n["i"] += 1
            return {"type": "http.request", "body": PIECE, "more_body": n["i"] < 400}

        async def send(m):
            seen.append(m)
        asyncio.run(mw({"type": "http", "method": "POST", "path": "/x", "headers": []}, receive, send))
        self.assertEqual(n["i"], self.ANON_PIECES)
        self.assertIn((b"connection", b"close"), seen[0]["headers"])


class TestEarlyAnswersDrainSupabase(TestEarlyAnswersDrainTheBody):
    SUPABASE = True

    def files_with_mark(self):
        return [k for (_b, k), v in self.fake.objects.items() if MARK in v]


class TestDrainCapByLoginSupabase(TestDrainCapByLogin):
    SUPABASE = True

    def files_with_mark(self):
        return [k for (_b, k), v in self.fake.objects.items() if MARK in v]


if __name__ == "__main__":
    unittest.main()
