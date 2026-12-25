"""T-030 items 5 + 6: request body limit before the login, photo pixel limit (decompression bomb), parallel uploads,
per-user rates (upload, render, straighten, PDF) and the job queue cap. All $0, synthetic images built in the test."""
import asyncio
import io
import json
import os
import struct
import sys
import threading
import unittest
import uuid
import zlib
from datetime import datetime
from unittest import mock

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import photos as P  # noqa: E402
from cloud.config import ConfigError, Settings  # noqa: E402
from cloud.errors import STATUS, ApiError  # noqa: E402
from cloud.limits import InFlight, RateLimiter  # noqa: E402
from cloud.providers import FakeRenderEngine  # noqa: E402
from cloud.supabase import SupabaseUnavailable  # noqa: E402
from tests.asgi_client import Client  # noqa: E402
from tests.test_cloud_api import ApiCase, CountingProvider, jpeg, rid, synthetic_kitchen  # noqa: E402

NEW_CODES = ("REQUEST_TOO_LARGE", "PHOTO_PIXELS", "UPLOADS_BUSY", "RATE_UPLOAD", "RATE_RENDER", "RATE_STRAIGHTEN",
             "RATE_PDF", "JOBS_BUSY", "QUEUE_FULL")
MSG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cloud", "messages")


def png_bomb(w: int, h: int, color_type: int = 6, bit_depth: int = 8) -> bytes:
    """A valid PNG of w x h zero pixels, compressed row by row (never held whole in memory). RGBA 7745 x 7745 is the
    billing review's 242 KB file that decoded to ~460 MB."""
    channels = {0: 1, 2: 3, 6: 4}[color_type]
    row = b"\x00" + bytes((w * channels * bit_depth + 7) // 8)
    z = zlib.compressobj(9)
    idat = b"".join(z.compress(row) for _ in range(h)) + z.flush()

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, bit_depth, color_type, 0, 0, 0))
            + chunk(b"IDAT", idat) + chunk(b"IEND", b""))


class FakeTime:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


# ---------------------------------------------------------------- units
class TestRateLimiter(unittest.TestCase):
    def test_minute_and_hour_windows(self):
        t = FakeTime()
        r = RateLimiter({"render": ((2, 60.0), (3, 3600.0))}, now=t)
        self.assertIsNone(r.wait("a", "render"))
        t.t += 10
        self.assertIsNone(r.wait("a", "render"))
        self.assertAlmostEqual(r.wait("a", "render"), 50.0)       # minute rule: the first hit leaves at +60
        self.assertIsNone(r.wait("b", "render"))                   # per user
        t.t += 51
        self.assertIsNone(r.wait("a", "render"))                   # 3rd in the hour
        t.t += 120
        self.assertAlmostEqual(r.wait("a", "render"), 3600 - 181)  # hour rule now: the first hit leaves at +3600
        t.t += 3600 - 181
        self.assertIsNone(r.wait("a", "render"))

    def test_refused_hit_is_not_counted(self):
        t = FakeTime()
        r = RateLimiter({"pdf": ((1, 60.0), (100, 3600.0))}, now=t)
        self.assertIsNone(r.wait("a", "pdf"))
        for _ in range(50):
            self.assertIsNotNone(r.wait("a", "pdf"))
        t.t += 60.5
        self.assertIsNone(r.wait("a", "pdf"))


class TestInFlight(unittest.TestCase):
    def test_enter_leave(self):
        f = InFlight(2)
        self.assertTrue(f.enter("a") and f.enter("a"))
        self.assertFalse(f.enter("a"))
        self.assertTrue(f.enter("b"))
        f.leave("a")
        self.assertTrue(f.enter("a"))
        f.leave("a"), f.leave("a"), f.leave("b")
        self.assertEqual((f.count("a"), f.count("b")), (0, 0))


class TestConfigAndTexts(unittest.TestCase):
    def test_defaults_and_env(self):
        s = Settings.from_env({"RULER_ENV": "test"})
        self.assertEqual((s.max_body_kb, s.max_photo_mp, s.uploads_per_user, s.user_open_jobs, s.job_queue_max),
                         (3072, 25.0, 2, 12, 40))
        self.assertEqual((s.rate_upload, s.rate_render, s.rate_straighten, s.rate_pdf),
                         ((20, 120), (20, 300), (10, 100), (10, 120)))
        s = Settings.from_env({"RULER_ENV": "test", "RATE_RENDER_PER_MIN": "5", "JOB_QUEUE_MAX": "7",
                               "MAX_PHOTO_MP": "12"})
        self.assertEqual((s.rate_render, s.job_queue_max, s.max_photo_mp), ((5, 300), 7, 12.0))

    def test_no_unlimited_value(self):
        for name in ("MAX_BODY_KB", "MAX_PHOTO_MP", "UPLOADS_PER_USER", "RATE_UPLOAD_PER_HOUR", "RATE_PDF_PER_MIN",
                     "USER_OPEN_JOBS", "JOB_QUEUE_MAX"):
            with self.assertRaises(ConfigError, msg=name) as e:
                Settings.from_env({"RULER_ENV": "test", name: "0"})
            self.assertIn(name, str(e.exception))

    def test_every_new_code_has_status_and_both_texts(self):
        texts = {}
        for lang in ("he", "en"):
            with open(os.path.join(MSG, f"{lang}.json"), encoding="utf-8") as f:
                texts[lang] = json.load(f)
        for c in NEW_CODES:
            self.assertIn(c, STATUS)
            for lang in ("he", "en"):
                self.assertTrue(texts[lang].get(c), f"{lang} {c}")
        self.assertEqual({c: STATUS[c] for c in NEW_CODES},
                         {"REQUEST_TOO_LARGE": 413, "PHOTO_PIXELS": 413, "UPLOADS_BUSY": 429, "RATE_UPLOAD": 429,
                          "RATE_RENDER": 429, "RATE_STRAIGHTEN": 429, "RATE_PDF": 429, "JOBS_BUSY": 429,
                          "QUEUE_FULL": 503})
        # the rate texts say when it ends and what still works; the minutes reach the app as a param
        b = ApiError("RATE_RENDER", datetime(2026, 12, 21, 10, 5), minutes=5).body("en")
        self.assertEqual((b["params"], b["resets_at"]), ({"minutes": 5}, "2026-12-21T10:05:00"))
        self.assertIn("5 min", b["message"])
        self.assertIn("still work", b["message"])


class TestPixelLimit(unittest.TestCase):
    def test_bomb_refused_from_the_header_without_decoding(self):
        bomb = png_bomb(7745, 7745)                                   # the review's file
        self.assertLess(len(bomb), 400_000)
        with mock.patch.object(P, "_work_jpeg", side_effect=AssertionError("decoded")) as dec:
            with self.assertRaises(ApiError) as e:
                P.clean_photo(bomb, True, 25)
        self.assertEqual((e.exception.reason, e.exception.status, e.exception.params), ("PHOTO_PIXELS", 413, {"max": 25}))
        dec.assert_not_called()

    def test_over_pillows_own_limit_same_reason(self):
        big = png_bomb(12000, 12000, color_type=0, bit_depth=1)       # 144 MP: Pillow's bomb check fires on open
        with self.assertRaises(ApiError) as e:
            P.clean_photo(big, True, 25)
        self.assertEqual(e.exception.reason, "PHOTO_PIXELS")

    def test_limit_is_on_pixels_exactly(self):
        data = jpeg(synthetic_kitchen(2000, 1500))                     # 3.0 MP
        with self.assertRaises(ApiError) as e:
            P.clean_photo(data, False, 25, max_pixels=2_999_999)
        self.assertEqual(e.exception.reason, "PHOTO_PIXELS")
        out, w, h, small = P.clean_photo(data, False, 25, max_pixels=3_000_000)
        self.assertEqual((w, h, small), (2000, 1500, False))

    def test_default_keeps_a_24_mp_phone_photo(self):
        self.assertGreaterEqual(P.MAX_PIXELS, 5712 * 4284)
        self.assertLess(P.MAX_PIXELS, 7745 * 7745)


# ---------------------------------------------------------------- API
class LimitsCase(ApiCase):
    def setUp(self):
        self.t = FakeTime()

    def make(self, **kw):
        super().make(**kw)
        self.app.state.rate.now = self.t

    def upload(self, pid, data=None, c=None, **headers):
        return (c or self.a).post(f"/api/v1/projects/{pid}/photos", content=data if data is not None else
                                  jpeg(synthetic_kitchen()), params={"request_id": rid()}, headers=headers or None)


class TestBodyLimit(LimitsCase):
    def raw(self, method, path, chunks, headers=()):
        """Send the body in pieces (no Content-Length, like a chunked upload); returns (status, json, pieces read)."""
        read, out = [0], {"status": None, "body": b""}

        async def receive():
            if read[0] < len(chunks):
                read[0] += 1
                return {"type": "http.request", "body": chunks[read[0] - 1], "more_body": read[0] < len(chunks)}
            await asyncio.sleep(3600)

        async def send(m):
            if m["type"] == "http.response.start":
                out["status"] = m["status"]
            elif m["type"] == "http.response.body":
                out["body"] += m.get("body", b"")

        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
                 "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
                 "server": ("test", 80), "client": ("127.0.0.1", 1), "headers": list(headers)}
        asyncio.run(self.app(scope, receive, send))
        return out["status"], json.loads(out["body"]), read[0]

    def test_declared_size_refused_before_login(self):
        self.make(max_body_kb=64)
        anon = Client(self.app, {"Accept-Language": "he"})
        r = anon.put("/api/v1/photos/x/map", content=b"{}", headers={"content-length": str(65 * 1024)})
        self.assertEqual((r.status_code, r.json()["reason"]), (413, "REQUEST_TOO_LARGE"))   # not 401: before the login
        self.assertIn("לא נשמר", r.json()["message"])
        r = Client(self.app, {"Accept-Language": "en"}).post("/api/v1/projects/x/photos", content=b"x",
                                                              headers={"content-length": str(26 * 1024 * 1024)})
        self.assertEqual((r.status_code, r.json()["reason"]), (413, "PHOTO_TOO_LARGE"))

    def test_streamed_body_counted_and_not_read_further(self):
        self.make(max_body_kb=64)
        piece = b"x" * (16 * 1024)
        st, body, read = self.raw("PUT", "/api/v1/photos/x/map", [piece] * 100)
        self.assertEqual((st, body["reason"]), (413, "REQUEST_TOO_LARGE"))
        self.assertEqual(read, 5)                     # 5 x 16 KB > 64 KB: the other 95 pieces were never read
        # under the limit the body reaches the route as before (then the login check answers)
        st, body, read = self.raw("PUT", "/api/v1/photos/x/map", [b'{"map":', b"{}}"],
                                  headers=[(b"content-type", b"application/json")])
        self.assertEqual((st, body["reason"], read), (401, "AUTH_REQUIRED", 2))

    def test_normal_requests_unchanged(self):
        self.make(max_body_kb=1)
        self.assertEqual(self.a.put("/api/v1/me", json={"lang": "en"}).status_code, 200)
        pid = self.project()
        data = jpeg(synthetic_kitchen())
        self.assertGreater(len(data), 1024)
        self.assertEqual(self.upload(pid, data).status_code, 201)      # the photo upload keeps MAX_UPLOAD_MB (25)


class TestPhotoPixelsApi(LimitsCase):
    def test_bomb_upload_refused_nothing_stored(self):
        self.make()
        pid = self.project()
        r = self.upload(pid, png_bomb(7745, 7745))
        self.assertEqual((r.status_code, r.json()["reason"], r.json()["params"]), (413, "PHOTO_PIXELS", {"max": 25}))
        self.assertIn("25 million pixels", r.json()["message"])
        self.assertEqual(self.a.get(f"/api/v1/projects/{pid}").json()["photos"], [])
        self.assertEqual(self.app.state.uploads.count(self.A), 0)


class TestParallelUploads(LimitsCase):
    def test_third_upload_at_once_refused_slots_given_back(self):
        self.make()
        pid = self.project()
        gate, inside, n = threading.Event(), threading.Semaphore(0), [0]
        real = P.clean_photo

        def slow(*a):
            n[0] += 1
            if n[0] <= 2:                                 # A's first two uploads wait here, inside their slots
                inside.release()
                gate.wait(10)
            return real(*a)

        results = []
        with mock.patch("cloud.api.clean_photo", side_effect=slow):
            ts = [threading.Thread(target=lambda: results.append(self.upload(pid))) for _ in range(2)]
            for t in ts:
                t.start()
            self.assertTrue(inside.acquire(timeout=10) and inside.acquire(timeout=10))   # both are decoding now
            r = self.upload(pid)
            self.assertEqual((r.status_code, r.json()["reason"], r.json()["params"]), (429, "UPLOADS_BUSY", {"max": 2}))
            self.assertIn("2 of your photos", r.json()["message"])
            other = self.upload(self.project(self.b), c=self.b)          # another user is not held up
            gate.set()
            for t in ts:
                t.join(10)
        self.assertEqual(other.status_code, 201, other.content)
        self.assertEqual(sorted(x.status_code for x in results), [201, 201])
        self.assertEqual(self.app.state.uploads.count(self.A), 0)
        self.assertEqual(self.upload(pid).status_code, 201)

    def test_slot_given_back_on_every_refusal_and_error(self):
        self.make(uploads_per_user=1, max_photos_per_project=1, max_upload_mb=1)
        pid = self.project()
        cases = [(self.upload(pid, b"%PDF-1.4 nope"), "PHOTO_TYPE"),
                 (self.upload(pid, png_bomb(7745, 7745)), "PHOTO_PIXELS"),
                 (self.upload(pid, b"x" * (1024 * 1024 + 1)), "PHOTO_TOO_LARGE"),
                 (self.upload(pid, jpeg(synthetic_kitchen(1200, 800))), "PHOTO_TOO_SMALL"),
                 (self.upload(str(uuid.uuid4())), "NOT_FOUND")]
        for r, reason in cases:
            self.assertEqual(r.json().get("reason"), reason)
            self.assertEqual(self.app.state.uploads.count(self.A), 0, reason)
        with mock.patch.object(self.app.state.storage, "put", side_effect=SupabaseUnavailable("storage down")):
            r = self.upload(pid)
        self.assertEqual((r.status_code, r.json()["reason"]), (503, "ENGINE_DOWN"))
        self.assertEqual(self.app.state.uploads.count(self.A), 0)
        self.assertEqual(self.upload(pid).status_code, 201)
        self.assertEqual(self.upload(pid).json()["reason"], "PHOTO_LIMIT")
        self.assertEqual(self.app.state.uploads.count(self.A), 0)


class TestRates(LimitsCase):
    def test_render_per_minute_with_reset_and_text(self):
        self.make(rate_render=(2, 100))
        ph, _ = self.mapped_photo()
        colours = iter(f"#1122{i:02X}" for i in range(99))   # T-102: an open identical render is handed back
        go = lambda c=None: (c or self.a).post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"],  # noqa: E731
                                                                             "request_id": rid(), "color": next(colours)})
        self.assertEqual([go().status_code, go().status_code], [202, 202])
        r = go()
        self.assertEqual((r.status_code, r.json()["reason"], r.json()["params"]), (429, "RATE_RENDER", {"minutes": 1}))
        self.assertEqual(r.json()["resets_at"], (self.clock() + __import__("datetime").timedelta(seconds=60)).isoformat())
        self.assertIn("1 min", r.json()["message"])
        self.assertEqual(go(self.b).json()["reason"], "NOT_FOUND")     # B is counted on its own (and has no photo)
        self.t.t += 60.5
        self.drain()
        self.assertEqual(go().status_code, 202)

    def test_hour_rule_says_minutes_left(self):
        self.make(rate_pdf=(10, 3))
        for _ in range(3):
            self.assertEqual(self.a.post("/api/v1/photos/nope/elevation/pdf", json={}).json()["reason"], "NOT_FOUND")
        self.t.t += 600
        r = self.a.post("/api/v1/photos/nope/elevation/pdf", json={})
        self.assertEqual((r.status_code, r.json()["reason"], r.json()["params"]), (429, "RATE_PDF", {"minutes": 50}))
        r = self.a.post("/api/v1/photos/nope/elevation/pdf-mm", json={})       # both PDF kinds share the count
        self.assertEqual(r.json()["reason"], "RATE_PDF")

    def test_straighten_and_upload_counts(self):
        self.make(rate_straighten=(1, 10), rate_upload=(2, 10))
        body = {"photo_id": "nope", "request_id": rid(), "color": "#112233"}
        self.assertEqual(self.a.post("/api/v1/jobs/straighten", json=body).json()["reason"], "STRAIGHTEN_OFF")
        r = self.a.post("/api/v1/jobs/straighten", json=body)
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "RATE_STRAIGHTEN"))
        pid = self.project()
        self.assertEqual([self.upload(pid).status_code, self.upload(pid).status_code], [201, 201])
        r = self.upload(pid)
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "RATE_UPLOAD"))
        self.assertEqual(len(self.a.get(f"/api/v1/projects/{pid}").json()["photos"]), 2)


class BlockingRenderer(FakeRenderEngine):
    def __init__(self):
        self.gate = threading.Event()

    def render(self, image_bgr, map_doc, color_hex):
        self.gate.wait(10)
        return super().render(image_bgr, map_doc, color_hex)


class BlockingProvider(CountingProvider):
    def __init__(self):
        super().__init__()
        self.gate = threading.Event()
        self.gate.set()

    def auto_map(self, image_bgr, job_params=None):
        self.gate.wait(10)
        return super().auto_map(image_bgr, job_params)


class TestQueueCap(LimitsCase):
    def tearDown(self):
        for x in (getattr(self, "renderer", None), getattr(self, "provider", None)):
            if x is not None and hasattr(x, "gate"):
                x.gate.set()
        super().tearDown()

    def render(self, ph, c=None, color="#112233"):
        return (c or self.a).post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(),
                                                               "color": color})

    def test_user_open_jobs_and_global_cap(self):
        self.make(renderer=BlockingRenderer(), provider=BlockingProvider(), user_open_jobs=2, job_queue_max=3)
        pa, _ = self.mapped_photo()
        pbm = self.photo(self.b)                                          # B: one photo with a map, for a render
        self.assertEqual(self.auto_map(pbm["photo_id"], c=self.b).status_code, 202)
        self.drain()
        pb = self.photo(self.b)
        self.provider.gate.clear()
        self.assertEqual(self.auto_map(pb["photo_id"], c=self.b).status_code, 202)          # B: 1 open
        # T-102: an open identical render is handed back, so A's open renders are of different colours
        self.assertEqual([self.render(pa).status_code, self.render(pa, color="#445566").status_code], [202, 202])   # A: 2 open
        r = self.render(pa, color="#778899")
        self.assertEqual((r.status_code, r.json()["reason"], r.json()["params"]), (429, "JOBS_BUSY", {"max": 2}))
        self.assertIn("2 maps or previews", r.json()["message"])
        # 3 open in the engine: B's next job is refused although B has only one; a paid map reserves nothing
        left = self.b.get("/api/v1/me").json()["limits"]["maps_left_today"]
        pb2 = self.photo(self.b)
        r = self.auto_map(pb2["photo_id"], c=self.b)
        self.assertEqual((r.status_code, r.json()["reason"]), (503, "QUEUE_FULL"))
        self.assertIn("nothing was charged", r.json()["message"])
        self.assertEqual(self.b.get("/api/v1/me").json()["limits"]["maps_left_today"], left)
        self.assertEqual(self.render(pbm, c=self.b).json()["reason"], "QUEUE_FULL")
        self.renderer.gate.set()
        self.provider.gate.set()
        self.drain()
        self.assertEqual(self.app.state.runner.open_jobs(), 0)
        self.assertEqual(self.render(pa).status_code, 202)
        self.assertEqual(self.auto_map(pb2["photo_id"], c=self.b).status_code, 202)

    def test_repeat_of_an_open_job_is_not_refused(self):
        self.make(renderer=BlockingRenderer(), user_open_jobs=1)
        ph, _ = self.mapped_photo()
        same = rid()
        body = {"photo_id": ph["photo_id"], "request_id": same, "color": "#112233"}
        self.assertEqual(self.a.post("/api/v1/jobs/render", json=body).status_code, 202)
        r = self.a.post("/api/v1/jobs/render", json=body)
        self.assertEqual(r.status_code, 200)                         # the same job back, not JOBS_BUSY


class TestLimitsSupabase(TestQueueCap):
    SUPABASE = True


if __name__ == "__main__":
    unittest.main()
