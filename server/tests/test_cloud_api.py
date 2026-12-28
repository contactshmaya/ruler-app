"""Cloud engine API v1 tests – all $0: fake login, fake map provider, fake / broken renderers, synthetic images only.

Run from server/:  .venv/Scripts/python -m unittest discover -s tests -v
"""
import copy
import io
import os
import sys
import tempfile
import threading
import time
import unittest
import uuid
from datetime import datetime, timedelta, timezone

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.api import create_app  # noqa: E402
from cloud.config import Settings  # noqa: E402
from cloud.edge_step import EdgeStep  # noqa: E402
from cloud.plinths import PlinthStep  # noqa: E402
from cloud.providers import FakeMapProvider, FakeRenderEngine, MapResult, ProviderError  # noqa: E402
from cloud.spend import InMemorySpendGuard, Limits  # noqa: E402
from tests.asgi_client import Client  # noqa: E402

UTC = timezone.utc


def synthetic_kitchen(w=1800, h=1200):
    """Drawn rectangles only (same idea as make_synthetic.py) – never a customer photo."""
    img = np.full((h, w, 3), (175, 185, 190), np.uint8)
    sx, sy = w / 1800, h / 1200
    boxes = [(200, 140, 500, 520), (503, 140, 800, 520), (803, 140, 1100, 520), (1103, 140, 1400, 520),
             (200, 680, 600, 1060), (603, 680, 1000, 860), (603, 863, 1000, 1060), (1003, 680, 1400, 1060)]
    for x0, y0, x1, y1 in boxes:
        img[int(y0 * sy):int(y1 * sy), int(x0 * sx):int(x1 * sx)] = (228, 230, 232)
    return img


def jpeg(img, exif=None):
    buf = io.BytesIO()
    Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)).save(buf, "JPEG", quality=92, **({"exif": exif} if exif else {}))
    return buf.getvalue()


def rid():
    return str(uuid.uuid4())


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class CountingProvider(FakeMapProvider):
    def __init__(self, fail=None, delay=0.0, cost=0.05):
        super().__init__(cost_usd=cost)
        self.calls, self.fail, self.delay = 0, fail, delay

    def auto_map(self, image_bgr, job_params=None):
        self.calls += 1
        self.last_params = job_params
        if self.delay:
            time.sleep(self.delay)
        if self.fail:
            raise self.fail
        return super().auto_map(image_bgr, job_params)


class BleedingRenderer(FakeRenderEngine):
    def render(self, image_bgr, map_doc, color_hex):
        out, mask, info = super().render(image_bgr, map_doc, color_hex)
        out[0, 0] = (0, 0, 255)                     # one pixel outside the fronts
        return out, mask, info


class FlakyRenderer(FakeRenderEngine):
    def __init__(self, fails):
        self.fails, self.calls = fails, 0

    def render(self, image_bgr, map_doc, color_hex):
        self.calls += 1
        if self.calls <= self.fails:
            raise OSError("transient")
        return super().render(image_bgr, map_doc, color_hex)


class BrokenGuard:
    def reserve(self, **kw):
        raise ConnectionError("db down")

    def settle(self, *a, **kw):
        raise ConnectionError("db down")

    def status(self, **kw):
        raise ConnectionError("db down")


class ApiCase(unittest.TestCase):
    SUPABASE = False
    # T-158: the pack's $0 map steps after the auto map (edge_refine, cloud/edge_step.py; plinth_rule + thin_panel +
    # seam_gap, cloud/plinths.py) are real engine work, about 95 % of a fake auto-map job's time. A test class that
    # checks those steps through the API sets this True (TestPlinthsInTheJob, TestEdgeStepInTheJob); every other API
    # test gets them switched off, so its jobs do not wait on engine work it does not check.
    ENGINE_STEPS = False
    A = str(uuid.UUID(int=1))
    B = str(uuid.UUID(int=2))

    def make(self, *, provider=None, renderer=None, spend=None, caps=(5, 10.0, 200.0), kill=False, est=1.0, env=None,
             **kw):
        """caps / kill = the guard's own limits (billing.limits in Supabase mode); env = the engine's env settings
        sent by SupabaseSpendGuard (T-030; default: the same as caps / kill)."""
        self.tmp = tempfile.mkdtemp(prefix="ruler-cloud-test-")
        self.clock = Clock(datetime(2026, 12, 13, 10, 0, tzinfo=UTC))
        s = Settings(app_tz="+02:00", default_user_tz="+02:00", local_storage_dir=self.tmp, auto_map_est_usd=est,
                     cap_user_daily_maps=caps[0], cap_daily_usd=caps[1], cap_monthly_usd=caps[2], kill_switch=kill,
                     job_retries=2, **kw)
        self.provider = provider if provider is not None else CountingProvider()
        self.renderer = renderer if renderer is not None else FakeRenderEngine()
        self.guard = spend if spend is not None else InMemorySpendGuard(Limits(kill, *caps), timezone(timedelta(hours=2)))
        adapters = {"spend": self.guard}
        if self.SUPABASE:                     # same tests through the Supabase adapters + a fake Supabase (tests/fake_supabase.py)
            from cloud.supabase import SupabaseClient, SupabaseRepo, SupabaseSpendGuard, SupabaseStorage
            from tests.fake_supabase import FakeSupabase
            self.fake = FakeSupabase(self.guard, self.clock)
            client = SupabaseClient("https://fake.supabase.test", self.fake.key, transport=self.fake.transport())
            adapters = {"repo": SupabaseRepo(client), "storage": SupabaseStorage(client),
                        "spend": self.guard if spend is not None else SupabaseSpendGuard(client, env or Limits(kill, *caps))}
        if not self.ENGINE_STEPS:                          # T-158: see ENGINE_STEPS
            adapters.update(edge_step=EdgeStep({"edge_refine": {"enabled": False}}),
                            plinth_step=PlinthStep({"plinth_rule": {"enabled": False}}))
        self.app = create_app(s, map_provider=self.provider, render_engine=self.renderer, clock=self.clock,
                              sleep=lambda s: None, **adapters)
        self.a = Client(self.app, {"Authorization": f"Bearer fake:{self.A}", "Accept-Language": "en"})
        self.b = Client(self.app, {"Authorization": f"Bearer fake:{self.B}", "Accept-Language": "en"})

    def tearDown(self):
        if hasattr(self, "app"):
            self.app.state.runner.drain(10)
            self.app.state.runner.shutdown()

    def drain(self):
        self.app.state.runner.drain(10)

    def project(self, c=None):
        r = (c or self.a).post("/api/v1/projects", json={"title": "test"})
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()["project_id"]

    def photo(self, c=None, img=None, **params):
        c = c or self.a
        pid = self.project(c)
        r = c.post(f"/api/v1/projects/{pid}/photos", content=jpeg(img if img is not None else synthetic_kitchen()),
                   params={"request_id": rid(), "homeowner_consent": True, **params},
                   headers={"content-type": "image/jpeg"})
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def auto_map(self, photo_id, c=None, request_id=None, consent=True):
        """T-039: the app sends the carpenter's tap on the provider notice; `consent=False` leaves it out."""
        body = {"photo_id": photo_id, "request_id": request_id or rid()}
        if consent:
            body.update(provider_consent=True, consent_version="2026-12-22")
        return (c or self.a).post("/api/v1/jobs/auto-map", json=body)

    def mapped_photo(self):
        ph = self.photo()
        r = self.auto_map(ph["photo_id"])
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        return ph, r.json()["job_id"]


class TestHealthAndLogin(ApiCase):
    def test_health_without_login(self):
        self.make()
        r = Client(self.app).get("/api/v1/health")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["auto_map"]["available"])
        self.assertTrue(r.json()["render"]["available"])

    def test_health_says_why_auto_map_is_off(self):
        self.make(provider=__import__("cloud.providers", fromlist=["x"]).OffMapProvider())
        h = Client(self.app).get("/api/v1/health").json()
        self.assertEqual(h["auto_map"], {"available": False, "reason": "AUTO_MAP_OFF", "paused_until": None})

    def test_health_reports_kill_switch(self):
        self.make(kill=True)
        self.assertEqual(Client(self.app).get("/api/v1/health").json()["auto_map"]["reason"], "KILL")

    def test_login_required_and_invalid(self):
        self.make()
        r = Client(self.app, {"Accept-Language": "he"}).get("/api/v1/me")
        self.assertEqual((r.status_code, r.json()["reason"]), (401, "AUTH_REQUIRED"))
        self.assertIn("להתחבר", r.json()["message"])
        r = Client(self.app, {"Authorization": "Bearer nope"}).get("/api/v1/me")
        self.assertEqual(r.json()["reason"], "AUTH_INVALID")

    def test_me_and_timezone(self):
        self.make()
        me = self.a.get("/api/v1/me").json()
        self.assertEqual((me["user_id"], me["limits"]["maps_left_today"], me["limits"]["maps_per_day"]), (self.A, 5, 5))   # D-196
        self.assertEqual(self.a.put("/api/v1/me", json={"tz": "Asia/Kolkata", "lang": "he"}).json()["tz"], "Asia/Kolkata")
        self.assertEqual(self.a.put("/api/v1/me", json={"tz": "+05:30"}).json()["reason"], "TZ_INVALID")
        r = self.a.put("/api/v1/me", json={"tz": "Mars/Base"})
        self.assertEqual((r.status_code, r.json()["reason"]), (422, "TZ_INVALID"))

    def test_bad_body_gets_reason(self):
        self.make()
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": "x"})
        self.assertEqual((r.status_code, r.json()["reason"]), (422, "REQUEST_INVALID"))


class TestPhotos(ApiCase):
    def test_upload_cleans_and_scales(self):
        self.make()
        exif = Image.Exif()
        exif[0x010F] = "SecretCamera"                          # Make
        exif[0x8825] = {2: (32.0, 5.0, 0.0)}                   # GPS
        pid = self.project()
        r = self.a.post(f"/api/v1/projects/{pid}/photos", content=jpeg(synthetic_kitchen(3024, 2016), exif=exif),
                        params={"request_id": rid(), "homeowner_consent": True}, headers={"content-type": "image/jpeg"})
        self.assertEqual(r.status_code, 201, r.content)
        ph = r.json()
        self.assertEqual((ph["width"], ph["height"], ph["small_override"]), (2016, 1344, False))
        data = self.a.get(f"/api/v1/photos/{ph['photo_id']}/image").content
        out = Image.open(io.BytesIO(data))
        self.assertEqual(len(out.getexif()), 0)
        self.assertNotIn(b"SecretCamera", data)
        self.assertNotIn(b"Exif", data)

    def test_upload_needs_no_homeowner_tick(self):
        # D-156: the upload screen's tick is the job's training consent, not an upload gate
        self.make()
        pid = self.project()
        r = self.a.post(f"/api/v1/projects/{pid}/photos", content=jpeg(synthetic_kitchen()), params={"request_id": rid()})
        self.assertEqual(r.status_code, 201, r.content)

    def test_small_photo_refused_unless_insisted(self):
        self.make()
        pid = self.project()
        small = jpeg(synthetic_kitchen(1200, 800))
        r = self.a.post(f"/api/v1/projects/{pid}/photos", content=small,
                        params={"request_id": rid(), "homeowner_consent": True})
        self.assertEqual((r.status_code, r.json()["reason"]), (422, "PHOTO_TOO_SMALL"))
        self.assertIn("1200 px", r.json()["message"])
        r = self.a.post(f"/api/v1/projects/{pid}/photos", content=small,
                        params={"request_id": rid(), "homeowner_consent": True, "allow_small": True})
        self.assertEqual(r.status_code, 201)
        self.assertTrue(r.json()["small_override"])

    def test_not_a_photo(self):
        self.make()
        pid = self.project()
        r = self.a.post(f"/api/v1/projects/{pid}/photos", content=b"%PDF-1.4 not an image",
                        params={"request_id": rid(), "homeowner_consent": True})
        self.assertEqual((r.status_code, r.json()["reason"]), (415, "PHOTO_TYPE"))

    def test_too_large(self):
        self.make(max_upload_mb=0.01)
        pid = self.project()
        r = self.a.post(f"/api/v1/projects/{pid}/photos", content=jpeg(synthetic_kitchen()),
                        params={"request_id": rid(), "homeowner_consent": True})
        self.assertEqual((r.status_code, r.json()["reason"]), (413, "PHOTO_TOO_LARGE"))

    def test_repeat_request_id_and_limit(self):
        self.make(max_photos_per_project=2)
        pid = self.project()
        same = rid()
        up = lambda r_id: self.a.post(f"/api/v1/projects/{pid}/photos", content=jpeg(synthetic_kitchen()),
                                      params={"request_id": r_id, "homeowner_consent": True})
        r1, r2 = up(same), up(same)
        self.assertEqual((r1.status_code, r2.status_code), (201, 200))
        self.assertEqual(r1.json()["photo_id"], r2.json()["photo_id"])
        self.assertEqual(up(rid()).status_code, 201)
        r = up(rid())
        self.assertEqual((r.status_code, r.json()["reason"], r.json()["params"]), (409, "PHOTO_LIMIT", {"max": 2}))


class TestMaps(ApiCase):
    def test_save_get_versions_conflict(self):
        self.make()
        ph, _ = self.mapped_photo()
        url = f"/api/v1/photos/{ph['photo_id']}/map"
        m = self.a.get(url).json()
        self.assertEqual((m["version"], m["source"]), (1, "auto"))
        doc = m["map"]
        doc["fronts"][0]["kind"] = "drawer"
        r = self.a.put(url, json={"map": doc, "base_version": 1})
        self.assertEqual((r.status_code, r.json()["version"], r.json()["source"]), (200, 2, "edit"))
        r = self.a.put(url, json={"map": doc, "base_version": 1})
        self.assertEqual((r.status_code, r.json()["reason"], r.json()["params"]["current"]), (409, "MAP_CONFLICT", 2))
        self.assertEqual(self.a.get(url, params={"version": 1}).json()["map"]["fronts"][0]["kind"], "door")

    def test_openings_need_the_signed_flag(self):
        """D-159 on the engine: setting an opening or a handle is refused without the signed flag; guesses and shape
        edits pass; with the flag it saves (Vera T-009c)."""
        self.make()
        ph, _ = self.mapped_photo()
        url = f"/api/v1/photos/{ph['photo_id']}/map"
        doc = self.a.get(url).json()["map"]
        doc["fronts"][0].update(opening="hinge_left", opening_src="guess")          # a guess: allowed
        r = self.a.put(url, json={"map": doc})
        self.assertEqual(r.status_code, 200)
        for change in ({"opening_src": "set", "set_by": "carpenter"}, {"handle": {"type": "knob"}}):
            d2 = copy.deepcopy(doc)
            d2["fronts"][0].update(change)
            r = self.a.put(url, json={"map": d2})
            self.assertEqual((r.status_code, r.json()["reason"]), (403, "OPENINGS_LOCKED"), change)
            self.assertIn("signed", r.json()["message"])
            self.assertEqual(self.a.put(url, json={"map": d2, "openings_signed": True}).status_code, 200, change)
        d3 = self.a.get(url).json()["map"]
        d3["fronts"][1]["kind"] = "drawer"                                        # shape edit of a signed map: fine
        self.assertEqual(self.a.put(url, json={"map": d3}).status_code, 200)
        d4 = copy.deepcopy(d3)
        d4["handle_default"] = {"type": "bar"}
        self.assertEqual(self.a.put(url, json={"map": d4}).json()["reason"], "OPENINGS_LOCKED")

    def test_invalid_maps(self):
        self.make()
        ph = self.photo()
        url = f"/api/v1/photos/{ph['photo_id']}/map"
        for bad in ({"lines": {}}, {"lines": {"A": [[0, 0]]}, "fronts": []},
                    {"lines": {}, "fronts": [{"id": "F", "sides": ["a", "b", "c", "d"]}]},
                    {"lines": {"a": [[0, 0], [1, "x"]]}, "fronts": []}):
            r = self.a.put(url, json={"map": bad})
            self.assertEqual((r.status_code, r.json()["reason"]), (422, "MAP_INVALID"), bad)
        self.assertEqual(self.a.put(url, json={"map": {"lines": {}, "fronts": [], "notes": "kept"}}).status_code, 200)
        self.assertEqual(self.a.get(url).json()["map"]["notes"], "kept")


class TestAutoMapJobs(ApiCase):
    def test_job_runs_and_charges_once(self):
        self.make()
        ph = self.photo()
        same = rid()
        r1 = self.auto_map(ph["photo_id"], request_id=same)
        self.assertEqual(r1.status_code, 202, r1.content)
        self.assertEqual(r1.json()["maps_left_today"], 4)                    # 5 a day (D-196), one used
        r2 = self.auto_map(ph["photo_id"], request_id=same)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r1.json()["job_id"], r2.json()["job_id"])
        self.drain()
        j = self.a.get(f"/api/v1/jobs/{r1.json()['job_id']}").json()
        self.assertEqual((j["status"], j["result"]["map_version"], j["result"]["fronts"]), ("done", 1, 8))
        self.assertEqual(self.provider.calls, 1)
        rows = self.guard.rows()
        self.assertEqual([(r.status, r.actual_usd) for r in rows], [("settled", 0.05)])

    def test_request_id_reused_for_other_photo(self):
        self.make()
        p1, p2 = self.photo(), self.photo()
        same = rid()
        self.auto_map(p1["photo_id"], request_id=same)
        r = self.auto_map(p2["photo_id"], request_id=same)
        self.assertEqual((r.status_code, r.json()["reason"]), (409, "REQUEST_ID_REUSED"))
        r = self.a.post("/api/v1/jobs/auto-map", json={"photo_id": p1["photo_id"], "request_id": "not-a-uuid"})
        self.assertEqual(r.json()["reason"], "REQUEST_ID_INVALID")

    def test_request_id_reused_after_photo_delete_gets_no_new_paid_call(self):
        """T-030 / billing review B1 (repro: 6 provider calls, 1 ledger row): deleting the photo deletes its job, but
        the ledger row of that request id stays. Re-sending the same request id must not reuse that (settled)
        reservation for a new provider call: every paid call has its own ledger row."""
        self.make(provider=CountingProvider(cost=1.0), caps=(1, 3.0, 200.0), est=1.0)
        same = rid()
        pid = self.project()
        accepted = 0
        for _ in range(6):
            ph = self._photos_in(pid, 1)[0]
            r = self.auto_map(ph, request_id=same)
            if r.status_code == 202:
                accepted += 1
            else:
                self.assertEqual((r.status_code, r.json()["reason"]), (409, "REQUEST_ID_REUSED"))
            self.drain()
            self.assertEqual(self.a.delete(f"/api/v1/photos/{ph}").status_code, 204)
        rows = [x for x in self.guard.rows() if x.kind == "map"]
        self.assertEqual((accepted, self.provider.calls, len(rows)), (1, 1, 1))
        self.assertEqual([(x.status, x.actual_usd) for x in rows], [("settled", 1.0)])

    def test_user_daily_cap(self):
        self.make(caps=(2, 10.0, 200.0), est=0.5)
        ph = self.photo()
        self.assertEqual(self.auto_map(ph["photo_id"]).status_code, 202)
        self.drain()   # T-102: one open map per photo, so each map waits for the last
        self.assertEqual(self.auto_map(ph["photo_id"]).json()["maps_left_today"], 0)
        self.drain()
        r = self.auto_map(ph["photo_id"])
        self.assertEqual(r.status_code, 429)
        body = r.json()
        self.assertEqual(body["reason"], "USER_DAILY")
        # user tz +02:00, now 12:00 local → resets at local midnight, in 12 h 0 min
        self.assertEqual(body["resets_at"], "2026-12-14T00:00:00+02:00")
        self.assertIn("in 12 h 0 min", body["message"])
        self.assertIn("mark fronts by hand", body["message"])
        he = self.auto_map(ph["photo_id"], c=Client(self.app, {"Authorization": f"Bearer fake:{self.A}",
                                                                "Accept-Language": "he"})).json()
        self.assertIn("בעוד 12 שע' 0 דק'", he["message"])
        self.assertEqual(self.auto_map(self.photo(c=self.b)["photo_id"], c=self.b).status_code, 202)   # other user ok
        self.drain()
        self.assertEqual(self.provider.calls, 3)
        self.clock.t += timedelta(hours=12)                                    # next local day
        self.assertEqual(self.auto_map(ph["photo_id"]).status_code, 202)

    def _photos_in(self, pid, n, c=None):
        c = c or self.a
        out = []
        for _ in range(n):
            r = c.post(f"/api/v1/projects/{pid}/photos", content=jpeg(synthetic_kitchen()),
                       params={"request_id": rid(), "homeowner_consent": True}, headers={"content-type": "image/jpeg"})
            self.assertEqual(r.status_code, 201, r.content)
            out.append(r.json()["photo_id"])
        return out

    def test_started_job_finishes_past_the_daily_limit_new_job_waits(self):
        """D-151: a started job (one of its photos already has an accepted automatic map) may map its remaining
        photos past the user's daily limit, up to the per-job cap of 8; a new job keeps the USER_DAILY hard stop."""
        self.make(caps=(2, 10.0, 200.0), est=0.5)
        started = self.project()
        photos = self._photos_in(started, 8)
        r = self.auto_map(photos[0])
        self.assertEqual((r.status_code, r.json()["maps_left_today"], r.json().get("over_daily_limit")), (202, 1, None))
        self.assertEqual(self.auto_map(self._photos_in(self.project(), 1)[0]).json()["maps_left_today"], 0)  # limit reached
        # a new job (no accepted map yet) waits for the next day
        fresh = self.project()
        fp = self._photos_in(fresh, 2)
        r = self.auto_map(fp[0])
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "USER_DAILY"))
        # the started job: its other 7 photos are mapped past the limit, each flagged
        for ph in photos[1:]:
            r = self.auto_map(ph)
            self.assertEqual(r.status_code, 202, r.content)
            self.assertEqual((r.json()["over_daily_limit"], r.json()["maps_left_today"]), (True, 0))
        # no second map of a photo past the limit; the job is capped at 8 photos (upload refused)
        self.drain()                                     # T-102: while its first map is open it is handed back instead
        r = self.auto_map(photos[0])
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "USER_DAILY"))
        r = self.a.post(f"/api/v1/projects/{started}/photos", content=jpeg(synthetic_kitchen()),
                        params={"request_id": rid(), "homeowner_consent": True}, headers={"content-type": "image/jpeg"})
        self.assertEqual((r.status_code, r.json()["reason"]), (409, "PHOTO_LIMIT"))
        # the new job is still refused after the grace maps; a repeated request id is the same job (charged once)
        self.assertEqual(self.auto_map(fp[1]).json()["reason"], "USER_DAILY")
        self.drain()
        self.assertEqual(self.provider.calls, 9)
        self.assertEqual(len([x for x in self.guard.rows() if x.kind == "map"]), 9)
        self.clock.t += timedelta(hours=12)                                    # next local day: the new job runs
        self.assertEqual(self.auto_map(fp[0]).status_code, 202)

    def test_grace_keeps_the_app_caps_and_kill_switch(self):
        """D-151 grace skips only the user's daily count: the app's day cap still refuses."""
        self.make(caps=(1, 1.0, 200.0), est=0.5)
        pid = self.project()
        ph = self._photos_in(pid, 3)
        self.assertEqual(self.auto_map(ph[0]).status_code, 202)              # $0.5 of $1, user limit reached
        self.drain()                                                           # settled at the real (fake) cost
        r = self.auto_map(ph[1])
        self.assertEqual((r.status_code, r.json().get("over_daily_limit")), (202, True))
        self.guard.limits.daily_usd = 0.01                                     # the app's day cap is now spent
        r = self.auto_map(ph[2])
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "APP_DAILY"))
        self.guard.limits.kill_switch = True
        self.assertEqual(self.auto_map(ph[2]).json()["reason"], "KILL")

    def test_started_means_today_an_older_job_waits(self):
        """T-013d r2: started = an accepted map on another photo of the job TODAY (user's day); yesterday's does not count."""
        self.make(caps=(1, 10.0, 200.0), est=0.5)
        old = self._photos_in(self.project(), 2)
        self.assertEqual(self.auto_map(old[0]).status_code, 202)            # day 1, within the limit
        self.drain()
        self.clock.t += timedelta(days=1)                                      # day 2
        self.assertEqual(self.auto_map(self._photos_in(self.project(), 1)[0]).json()["maps_left_today"], 0)
        r = self.auto_map(old[1])
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "USER_DAILY"))
        # a job started today (map within today's limit) still gets the grace on day 2
        self.clock.t += timedelta(days=1)                                      # day 3
        today = self._photos_in(self.project(), 2)
        self.assertEqual(self.auto_map(today[0]).json()["maps_left_today"], 0)
        r = self.auto_map(today[1])
        self.assertEqual((r.status_code, r.json().get("over_daily_limit")), (202, True))

    def test_failed_grace_tries_count_against_the_job_cap(self):
        """T-013d r2: every grace try counts against the job's cap of 8, also failed (paid) ones."""
        self.make(caps=(1, 10.0, 200.0), est=0.5)
        ph = self._photos_in(self.project(), 3)
        self.assertEqual(self.auto_map(ph[0]).status_code, 202)              # 1 accepted map, limit reached
        self.drain()
        self.provider.fail = RuntimeError("provider down")
        tries = 0
        while True:
            r = self.auto_map(ph[1])
            if r.status_code != 202:
                break
            self.assertTrue(r.json()["over_daily_limit"])
            tries += 1
            self.drain()
            self.assertEqual(self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()["status"], "failed")
            self.assertLess(tries, 20)
        self.assertEqual(tries, 7)                                             # 1 accepted + 7 grace tries = 8
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "USER_DAILY"))
        self.provider.fail = None
        self.assertEqual(self.auto_map(ph[2]).json()["reason"], "USER_DAILY")  # the whole job is at its cap

    def test_grace_maps_do_not_start_a_job(self):
        """A grace map is never what makes a job started (only maps within the limit today do)."""
        self.make(caps=(1, 10.0, 200.0), est=0.5)
        a = self._photos_in(self.project(), 2)
        self.assertEqual(self.auto_map(a[0]).status_code, 202)
        self.assertTrue(self.auto_map(a[1]).json()["over_daily_limit"])
        self.drain()
        jobs = [j for x in a for j in self.app.state.repo.auto_map_jobs(self.A, x)]
        self.assertEqual(sorted(bool(j.params.get("grace")) for j in jobs), [False, True])
        # the job's other new photo, next day after the limit: yesterday's maps (incl. the grace one) start nothing
        b = self._photos_in(self.project(), 1)
        self.clock.t += timedelta(days=1)
        self.assertEqual(self.auto_map(b[0]).json()["maps_left_today"], 0)   # today's limit used on another job
        pid = self.a.get(f"/api/v1/photos/{a[0]}").json()["project_id"]
        c = self._photos_in(pid, 1)
        self.assertEqual(self.auto_map(c[0]).json()["reason"], "USER_DAILY")

    def test_failed_first_map_does_not_start_a_job(self):
        """A job whose only automatic map failed is not started (no accepted map): past the limit it waits."""
        self.make(caps=(1, 10.0, 200.0), est=0.5, provider=CountingProvider(fail=RuntimeError("provider down")))
        x = self._photos_in(self.project(), 2)
        self.assertEqual(self.auto_map(x[0]).status_code, 202)
        self.drain()
        self.assertEqual(self.a.get(f"/api/v1/photos/{x[0]}/map").status_code in (200, 404), True)
        self.provider.fail = None
        self.assertEqual(self.auto_map(self._photos_in(self.project(), 1)[0]).json()["maps_left_today"], 0)
        r = self.auto_map(x[1])
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "USER_DAILY"))

    def test_app_daily_and_monthly_caps(self):
        self.make(provider=CountingProvider(cost=1.0), caps=(20, 2.0, 3.0), est=1.0)
        ph = self.photo()
        for _ in range(2):
            self.assertEqual(self.auto_map(ph["photo_id"]).status_code, 202)
            self.drain()   # T-102: one open map per photo, so each map waits for the last
        # $2.00 spent today
        r = self.auto_map(ph["photo_id"])
        self.assertEqual((r.status_code, r.json()["reason"], r.json()["resets_at"]),
                         (429, "APP_DAILY", "2026-12-14T00:00:00+02:00"))
        self.assertIn("paused for everyone until 00:00", r.json()["message"])
        self.assertEqual(Client(self.app).get("/api/v1/health").json()["auto_map"]["reason"], "APP_DAILY")
        self.clock.t += timedelta(days=1)
        self.assertEqual(self.auto_map(ph["photo_id"]).status_code, 202)        # month: 2 + 1 = 3 <= 3
        self.drain()
        r = self.auto_map(ph["photo_id"])
        self.assertEqual((r.json()["reason"], r.json()["resets_at"]), ("APP_MONTHLY", "2027-01-01T00:00:00+02:00"))
        self.assertEqual(self.provider.calls, 3)
        self.assertEqual([a["level"] for a in self.guard.alerts], ["monthly_cap"])   # month reached its $3 cap

    def test_kill_switch(self):
        self.make(kill=True)
        r = self.auto_map(self.photo()["photo_id"])
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "KILL"))
        self.assertEqual(self.provider.calls, 0)

    def test_guard_down_fails_closed(self):
        self.make(spend=BrokenGuard())
        r = self.auto_map(self.photo()["photo_id"])
        self.assertEqual((r.status_code, r.json()["reason"]), (503, "ENGINE_DOWN"))
        self.assertIn("isn't answering", r.json()["message"])
        self.assertEqual(self.provider.calls, 0)
        self.assertFalse(Client(self.app).get("/api/v1/health").json()["ok"])

    def test_provider_error_not_retried(self):
        self.make(provider=CountingProvider(fail=ProviderError("503", cost_usd=0.01)))
        r = self.auto_map(self.photo()["photo_id"])
        self.drain()
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual((j["status"], j["error"]["reason"]), ("failed", "PROVIDER_DOWN"))
        self.assertEqual(self.provider.calls, 1)
        self.assertEqual([(x.status, x.actual_usd) for x in self.guard.rows()], [("failed", 0.01)])
        self.assertEqual(self.a.get("/api/v1/me").json()["limits"]["maps_left_today"], 5)    # not counted (all 5, D-196)

    def test_timeout_settles_at_estimate(self):
        self.make(provider=CountingProvider(delay=0.5), map_timeout_s=0.05, est=0.7)
        r = self.auto_map(self.photo()["photo_id"])
        self.drain()
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual((j["status"], j["error"]["reason"], j["error"]["params"]), ("failed", "TIMEOUT", {"seconds": 0}))
        self.assertEqual([(x.status, x.actual_usd) for x in self.guard.rows()], [("failed", 0.7)])

    def test_auto_map_off(self):
        from cloud.providers import AgentMapProvider
        self.make(provider=AgentMapProvider(env={}))          # no ANTHROPIC_API_KEY → not ready
        r = self.auto_map(self.photo()["photo_id"])
        self.assertEqual((r.status_code, r.json()["reason"]), (503, "AUTO_MAP_OFF"))
        self.assertEqual(self.guard.rows(), [])


class TestRenderAndElevation(ApiCase):
    def render(self, ph, color="#3b536b", c=None):
        return (c or self.a).post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(), "color": color})

    def test_render_done(self):
        self.make()
        ph, _ = self.mapped_photo()
        r = self.render(ph)
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual((j["status"], j["result"]["color"], j["result"]["bleed_pct"]), ("done", "#3B536B", 0.0))
        self.assertGreater(j["result"]["painted_px"], 100000)
        img = self.a.get(f"/api/v1/jobs/{j['job_id']}/image")
        self.assertEqual((img.status_code, img.headers["content-type"]), (200, "image/jpeg"))
        self.assertEqual(img.headers["cache-control"], "private, no-store")
        self.assertEqual(self.guard.rows()[0].kind, "map")                   # render added no ledger row
        self.assertEqual(len(self.guard.rows()), 1)

    def test_render_refused_on_bleed(self):
        self.make(renderer=BleedingRenderer())
        ph, _ = self.mapped_photo()
        r = self.render(ph)
        self.drain()
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual((j["status"], j["error"]["reason"]), ("failed", "RENDER_QA_FAILED"))
        self.assertEqual(self.a.get(f"/api/v1/jobs/{j['job_id']}/image").status_code, 404)

    def test_render_retries_transient_errors(self):
        self.make(renderer=FlakyRenderer(2))
        ph, _ = self.mapped_photo()
        r = self.render(ph)
        self.drain()
        self.assertEqual(self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()["status"], "done")
        self.assertEqual(self.renderer.calls, 3)

    def test_render_gives_up_after_retries(self):
        self.make(renderer=FlakyRenderer(9))
        ph, _ = self.mapped_photo()
        r = self.render(ph)
        self.drain()
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual((j["error"]["reason"], j["error"]["params"]), ("JOB_FAILED", {"attempts": 3}))

    def test_render_input_checks(self):
        from cloud.providers import OffRenderEngine
        self.make()
        ph = self.photo()
        self.assertEqual(self.render(ph, color="blue").json()["reason"], "COLOR_INVALID")
        self.assertEqual(self.render(ph).json()["reason"], "NOT_FOUND")                 # no map yet
        self.make(renderer=OffRenderEngine())
        r = self.render(self.photo())
        self.assertEqual((r.status_code, r.json()["reason"]), (503, "RENDER_OFF"))

    def test_elevation_without_measurements(self):
        self.make()
        ph, _ = self.mapped_photo()
        r = self.a.post(f"/api/v1/photos/{ph['photo_id']}/elevation", json={})
        self.assertEqual(r.status_code, 200, r.content)
        e = r.json()
        self.assertEqual((e["measurements"], e["to_scale"], e["map_version"]), (False, False, 1))
        fronts = [f for w in e["walls"] if w["drawn"] for f in w["fronts"]]
        self.assertEqual(len(fronts), 8)
        self.assertTrue(all(f["label"] for f in fronts))

    def test_elevation_too_few(self):
        self.make()
        ph = self.photo()
        self.a.put(f"/api/v1/photos/{ph['photo_id']}/map", json={"map": {"lines": {}, "fronts": []}})
        r = self.a.post(f"/api/v1/photos/{ph['photo_id']}/elevation")
        self.assertEqual((r.status_code, r.json()["reason"]), (422, "ELEVATION_TOO_FEW"))


class TestTrainingConsent(ApiCase):
    """D-156 / app-CLAUDE §3: the per-job tick (off by default) is the only way into the training library."""

    def _storage(self):
        return self.app.state.storage

    def _training_keys(self, owner):
        if self.SUPABASE:
            return sorted(k for (b, k) in self.fake.objects if b == "training" and k.startswith(owner))
        d = os.path.join(self.tmp, "training", owner)
        return sorted(os.path.relpath(os.path.join(r, f), d).replace(os.sep, "/")
                      for r, _, fs in os.walk(d) for f in fs) if os.path.isdir(d) else []

    def test_off_by_default_and_set_per_job(self):
        self.make()
        p1, p2 = self.project(), self.project()
        self.assertFalse(self.a.get(f"/api/v1/projects/{p1}").json()["training_consent"])
        r = self.a.request("PATCH", f"/api/v1/projects/{p1}", json={"training_consent": True})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["training_consent"])
        self.assertTrue(self.a.get(f"/api/v1/projects/{p1}").json()["training_consent"])
        self.assertFalse(self.a.get(f"/api/v1/projects/{p2}").json()["training_consent"])   # per job

    def test_bad_body_and_unknown_job(self):
        self.make()
        pid = self.project()
        r = self.a.request("PATCH", f"/api/v1/projects/{pid}", json={"training_consent": True, "title": "x"})
        self.assertEqual((r.status_code, r.json()["reason"]), (422, "REQUEST_INVALID"))
        r = self.a.request("PATCH", f"/api/v1/projects/{uuid.uuid4()}", json={"training_consent": True})
        self.assertEqual((r.status_code, r.json()["reason"]), (404, "NOT_FOUND"))

    def test_no_tick_no_training_copy(self):
        from cloud.repo import Project
        from cloud.training import NoTrainingConsent, put_training_copy
        self.make()
        ph = self.photo()
        pr = Project(ph["project_id"], self.A, "", False, self.clock())
        with self.assertRaises(NoTrainingConsent):
            put_training_copy(self._storage(), pr, ph["photo_id"], b"x")
        self.assertEqual(self._training_keys(self.A), [])

    def test_untick_deletes_training_copies_of_that_job_only(self):
        from cloud.training import put_training_copy, training_path
        self.make()
        keep, drop = self.photo(), self.photo()
        for ph in (keep, drop):
            r = self.a.request("PATCH", f"/api/v1/projects/{ph['project_id']}", json={"training_consent": True})
            self.assertEqual(r.status_code, 200, r.content)
            pr = self.app.state.repo.get_project(self.A, ph["project_id"])
            put_training_copy(self._storage(), pr, ph["photo_id"], b"copy")
        self.assertEqual(len(self._training_keys(self.A)), 2)
        r = self.a.request("PATCH", f"/api/v1/projects/{drop['project_id']}", json={"training_consent": False})
        self.assertEqual((r.status_code, r.json()["training_consent"]), (200, False))
        left = self._training_keys(self.A)
        self.assertEqual(len(left), 1)
        self.assertTrue(left[0].endswith(training_path(keep["project_id"], keep["photo_id"])))
        # the work photos themselves stay (only the training copy goes)
        self.assertEqual(self.a.get(f"/api/v1/photos/{drop['photo_id']}/image").status_code, 200)
        # un-ticking again (nothing left) is fine
        r = self.a.request("PATCH", f"/api/v1/projects/{drop['project_id']}", json={"training_consent": False})
        self.assertEqual(r.status_code, 200)

    def test_delete_account_deletes_training_copies(self):
        from cloud.training import put_training_copy
        self.make()
        ph = self.photo()
        self.a.request("PATCH", f"/api/v1/projects/{ph['project_id']}", json={"training_consent": True})
        put_training_copy(self._storage(), self.app.state.repo.get_project(self.A, ph["project_id"]), ph["photo_id"], b"c")
        self.assertEqual(self.a.delete("/api/v1/me").status_code, 204)
        self.assertEqual(self._training_keys(self.A), [])


class TestJobNumbers(ApiCase):
    """CTO 12-17: an unnamed job shows a per-account number from 1; unique, stable, never reused."""

    def _drop_project(self, owner, project_id):          # T-025: through the delete-job route
        c = {self.A: self.a, self.B: self.b}[owner]
        self.assertEqual(c.delete(f"/api/v1/projects/{project_id}").status_code, 204)

    def test_two_accounts_each_start_at_1(self):
        self.make()
        a1, a2 = self.project(), self.project()
        b1 = self.project(self.b)
        num = lambda c, pid: c.get(f"/api/v1/projects/{pid}").json()["job_number"]
        self.assertEqual((num(self.a, a1), num(self.a, a2), num(self.b, b1)), (1, 2, 1))
        r = self.a.post("/api/v1/projects", json={"title": ""})
        self.assertEqual(r.json()["job_number"], 3)                      # in the create answer too

    def test_numbers_survive_a_reload(self):
        self.make()
        pids = [self.project() for _ in range(3)]
        first = {p["project_id"]: p["job_number"] for p in self.a.get("/api/v1/projects").json()}
        again = {p["project_id"]: p["job_number"] for p in self.a.get("/api/v1/projects").json()}
        self.assertEqual(first, again)
        self.assertEqual([first[p] for p in pids], [1, 2, 3])
        self.a.request("PATCH", f"/api/v1/projects/{pids[0]}", json={"training_consent": True})
        self.assertEqual(self.a.get(f"/api/v1/projects/{pids[0]}").json()["job_number"], 1)   # an update keeps it

    def test_a_deleted_jobs_number_is_not_reused(self):
        self.make()
        self.project()
        last = self.project()
        self._drop_project(self.A, last)                                 # job 2 deleted
        r = self.a.post("/api/v1/projects", json={"title": ""})
        self.assertEqual(r.json()["job_number"], 3)
        self.assertEqual(sorted(p["job_number"] for p in self.a.get("/api/v1/projects").json()), [1, 3])

    def test_untick_whose_deletion_fails_is_still_stored_and_reported(self):
        # Vera: the un-tick is saved first (no new copies can go in), then a failed delete answers with an error;
        # the app re-reads the job and shows the stored (unticked) state with the error
        self.make()
        pid = self.project()
        self.a.request("PATCH", f"/api/v1/projects/{pid}", json={"training_consent": True})
        st = self.app.state.storage
        def broken(*a, **k):
            raise OSError("storage down")
        st.delete_prefix = broken
        r = self.a.request("PATCH", f"/api/v1/projects/{pid}", json={"training_consent": False})
        self.assertEqual((r.status_code, r.json()["reason"]), (500, "SERVER_ERROR"))
        self.assertFalse(self.a.get(f"/api/v1/projects/{pid}").json()["training_consent"])


class TestDeleteAndClose(ApiCase):
    """T-025 (D-181 item 3): delete a photo / a job (rows AND files: photo, renders, training copy); close a job."""

    def _keys(self, bucket, owner):
        if self.SUPABASE:
            return sorted(k[len(owner) + 1:] for (b, k) in self.fake.objects if b == bucket and k.startswith(owner + "/"))
        d = os.path.join(self.tmp, bucket, owner)
        return sorted(os.path.relpath(os.path.join(r, f), d).replace(os.sep, "/")
                      for r, _, fs in os.walk(d) for f in fs) if os.path.isdir(d) else []

    def _job_with_two_photos(self, consent=True):
        """One job: two mapped photos, a finished render of the first, training copies of both (tick on)."""
        from cloud.training import put_training_copy
        pid = self.project()
        photos = []
        for _ in range(2):
            r = self.a.post(f"/api/v1/projects/{pid}/photos", content=jpeg(synthetic_kitchen()),
                            params={"request_id": rid()}, headers={"content-type": "image/jpeg"})
            self.assertEqual(r.status_code, 201, r.content)
            photos.append(r.json()["photo_id"])
            self.assertEqual(self.auto_map(photos[-1]).status_code, 202)
        self.drain()
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": photos[0], "request_id": rid(), "color": "#112233"})
        self.drain()
        render_job = r.json()["job_id"]
        self.assertEqual(self.a.get(f"/api/v1/jobs/{render_job}").json()["status"], "done")
        if consent:
            self.a.request("PATCH", f"/api/v1/projects/{pid}", json={"training_consent": True})
            pr = self.app.state.repo.get_project(self.A, pid)
            for ph in photos:
                put_training_copy(self.app.state.storage, pr, ph, b"copy")
        return pid, photos, render_job

    def test_delete_photo_removes_rows_and_files_of_that_photo_only(self):
        self.make()
        pid, (gone, kept), render_job = self._job_with_two_photos()
        other = self.photo()                                              # another job of A: untouched
        self.assertEqual(len(self._keys("renders", self.A)), 1)
        self.assertEqual(len(self._keys("training", self.A)), 2)
        r = self.a.delete(f"/api/v1/photos/{gone}")
        self.assertEqual(r.status_code, 204, r.content)
        # rows: the photo, its maps and its jobs
        for path in (f"/api/v1/photos/{gone}", f"/api/v1/photos/{gone}/map", f"/api/v1/photos/{gone}/image",
                     f"/api/v1/jobs/{render_job}", f"/api/v1/jobs/{render_job}/image"):
            self.assertEqual(self.a.get(path).status_code, 404, path)
        self.assertEqual([x["photo_id"] for x in self.a.get(f"/api/v1/projects/{pid}").json()["photos"]], [kept])
        # files: its work image, its render, its training copy; the other photo's and the other job's stay
        self.assertEqual(self._keys("photos", self.A), sorted([f"{pid}/{kept}/work.jpg",
                                                                f"{other['project_id']}/{other['photo_id']}/work.jpg"]))
        self.assertEqual(self._keys("renders", self.A), [])
        self.assertEqual(self._keys("training", self.A), [f"{pid}/{kept}.jpg"])
        self.assertEqual(self.a.get(f"/api/v1/photos/{kept}/map").status_code, 200)
        self.assertEqual(self.a.delete(f"/api/v1/photos/{gone}").status_code, 404)     # once
        # the job can take a new photo in the freed place
        r = self.a.post(f"/api/v1/projects/{pid}/photos", content=jpeg(synthetic_kitchen()),
                        params={"request_id": rid()}, headers={"content-type": "image/jpeg"})
        self.assertEqual(r.status_code, 201)

    def test_delete_job_removes_everything_of_that_job_only(self):
        self.make()
        pid, photos, render_job = self._job_with_two_photos()
        other = self.photo()
        r = self.a.delete(f"/api/v1/projects/{pid}")
        self.assertEqual(r.status_code, 204, r.content)
        self.assertEqual(self.a.get(f"/api/v1/projects/{pid}").status_code, 404)
        self.assertEqual([p["project_id"] for p in self.a.get("/api/v1/projects").json()], [other["project_id"]])
        for ph in photos:
            self.assertEqual(self.a.get(f"/api/v1/photos/{ph}").status_code, 404)
        self.assertEqual(self.a.get(f"/api/v1/jobs/{render_job}").status_code, 404)
        self.assertEqual(self._keys("photos", self.A), [f"{other['project_id']}/{other['photo_id']}/work.jpg"])
        self.assertEqual(self._keys("renders", self.A), [])
        self.assertEqual(self._keys("training", self.A), [])
        self.assertEqual(self.a.delete(f"/api/v1/projects/{pid}").status_code, 404)
        if self.SUPABASE:                                                 # no row of the job is left
            for t in ("projects", "photos", "map_versions", "jobs"):
                self.assertFalse([r for r in self.fake.tables[t] if r.get("project_id", r.get("id")) == pid
                                  or r.get("photo_id") in photos], t)

    def test_failed_file_delete_keeps_the_rows_and_says_so(self):
        self.make()
        ph = self.photo()
        def broken(*a, **k):
            raise OSError("storage down")
        self.app.state.storage.delete_prefix = broken
        for path in (f"/api/v1/photos/{ph['photo_id']}", f"/api/v1/projects/{ph['project_id']}"):
            r = self.a.delete(path)
            self.assertEqual((r.status_code, r.json()["reason"]), (500, "SERVER_ERROR"))
        self.assertEqual(self.a.get(f"/api/v1/photos/{ph['photo_id']}").status_code, 200)    # nothing half-gone

    def test_render_finishing_after_its_photo_was_deleted_leaves_no_file(self):
        self.make()
        ph, _ = self.mapped_photo()
        repo = self.app.state.repo
        real = repo.get_photo
        calls = {"n": 0}
        def vanishing(user_id, photo_id):                 # the photo is there when the render starts, gone after
            calls["n"] += 1
            return real(user_id, photo_id) if calls["n"] <= 2 else None
        repo.get_photo = vanishing
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(), "color": "#112233"})
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        repo.get_photo = real
        self.assertEqual(self._keys("renders", self.A), [])
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual((j["status"], j["error"]["reason"]), ("failed", "NOT_FOUND"))

    def test_close_and_open_again(self):
        self.make()
        ph = self.photo()
        pid = ph["project_id"]
        got = self.a.get(f"/api/v1/projects/{pid}").json()
        self.assertEqual((got["closed_at"], got["photos_delete_at"], got["photos_deleted_at"]), (None, None, None))
        r = self.a.request("PATCH", f"/api/v1/projects/{pid}", json={"closed": True})
        self.assertEqual(r.status_code, 200, r.content)
        closed = datetime.fromisoformat(r.json()["closed_at"])
        self.assertEqual(closed, self.clock())
        self.assertEqual(datetime.fromisoformat(r.json()["photos_delete_at"]), self.clock() + timedelta(days=90))
        self.assertFalse(r.json()["training_consent"])                   # untouched
        # closing again keeps the first date
        self.clock.t += timedelta(days=3)
        r = self.a.request("PATCH", f"/api/v1/projects/{pid}", json={"closed": True})
        self.assertEqual(datetime.fromisoformat(r.json()["closed_at"]), closed)
        # with the training tick nothing is planned for deletion
        r = self.a.request("PATCH", f"/api/v1/projects/{pid}", json={"training_consent": True})
        self.assertEqual((r.json()["closed_at"] is not None, r.json()["photos_delete_at"]), (True, None))
        r = self.a.request("PATCH", f"/api/v1/projects/{pid}", json={"closed": False, "training_consent": False})
        self.assertEqual((r.json()["closed_at"], r.json()["photos_delete_at"], r.json()["training_consent"]),
                         (None, None, False))
        listed = self.a.get("/api/v1/projects").json()[0]
        self.assertIn("closed_at", listed)
        # an empty body says what is wrong
        r = self.a.request("PATCH", f"/api/v1/projects/{pid}", json={})
        self.assertEqual((r.status_code, r.json()["reason"]), (422, "REQUEST_INVALID"))

    def test_a_purged_job_opened_again_gets_the_same_retention_for_new_photos(self):
        from cloud import retention
        self.make()
        ph = self.photo()
        pid = ph["project_id"]
        self.a.request("PATCH", f"/api/v1/projects/{pid}", json={"closed": True})
        self.clock.t += timedelta(days=91)
        rep = retention.run(self.app.state.repo, self.app.state.storage, self.clock())
        self.assertEqual(rep.purged, [pid])
        got = self.a.get(f"/api/v1/projects/{pid}").json()
        self.assertEqual((got["photos_deleted_at"] is not None, got["photos_delete_at"]), (True, None))
        self.assertEqual(self.a.get(f"/api/v1/photos/{ph['photo_id']}/image").status_code, 404)   # the file is gone
        self.assertEqual(len(got["photos"]), 1)                                                   # the row stays
        # a new photo opens it again and makes it a purge candidate again at its next close
        r = self.a.post(f"/api/v1/projects/{pid}/photos", content=jpeg(synthetic_kitchen()),
                        params={"request_id": rid()}, headers={"content-type": "image/jpeg"})
        self.assertEqual(r.status_code, 201)
        got = self.a.get(f"/api/v1/projects/{pid}").json()
        self.assertEqual((got["closed_at"], got["photos_deleted_at"]), (None, None))
        self.a.request("PATCH", f"/api/v1/projects/{pid}", json={"closed": True})
        self.clock.t += timedelta(days=90)
        self.assertEqual(retention.run(self.app.state.repo, self.app.state.storage, self.clock()).purged, [pid])
        self.assertEqual(self.a.get(f"/api/v1/photos/{r.json()['photo_id']}/image").status_code, 404)

    def test_reopen_clears_a_mark_the_purge_set_between_its_read_and_write(self):       # QA M1
        self.make()
        ph = self.photo()
        pid = ph["project_id"]
        self.a.request("PATCH", f"/api/v1/projects/{pid}", json={"closed": True})
        repo = self.app.state.repo
        closed = repo.get_project(self.A, pid).closed_at
        real = repo.set_closed
        def purge_slips_in(user_id, project_id, when, **kw):
            if when is None and not kw.get("reset_purge"):        # the purge marks right before our write lands
                self.assertTrue(repo.mark_photos_purged(user_id, project_id, self.clock(), closed_at=closed))
            return real(user_id, project_id, when, **kw)
        repo.set_closed = purge_slips_in
        r = self.a.post(f"/api/v1/projects/{pid}/photos", content=jpeg(synthetic_kitchen()),
                        params={"request_id": rid()}, headers={"content-type": "image/jpeg"})
        repo.set_closed = real
        self.assertEqual(r.status_code, 201)
        got = self.a.get(f"/api/v1/projects/{pid}").json()
        self.assertEqual((got["closed_at"], got["photos_deleted_at"]), (None, None))     # open, not marked

    def test_upload_overlapping_its_job_delete_leaves_no_file(self):                   # QA L4
        self.make()
        pid = self.project()
        st, repo = self.app.state.storage, self.app.state.repo
        real = st.put
        def job_deleted_meanwhile(bucket, owner, path, data):
            real(bucket, owner, path, data)
            self.assertEqual(self.a.delete(f"/api/v1/projects/{pid}").status_code, 204)   # the other tap lands now
        st.put = job_deleted_meanwhile
        r = self.a.post(f"/api/v1/projects/{pid}/photos", content=jpeg(synthetic_kitchen()),
                        params={"request_id": rid()}, headers={"content-type": "image/jpeg"})
        st.put = real
        self.assertEqual((r.status_code, r.json()["reason"]), (404, "NOT_FOUND"))
        self.assertEqual(self._keys("photos", self.A), [])
        self.assertEqual(self.a.get("/api/v1/projects").json(), [])
        if self.SUPABASE:
            self.assertEqual(self.fake.tables["photos"], [])

    def test_new_work_opens_a_closed_job_again(self):
        self.make()
        ph, _ = self.mapped_photo()
        pid, phid = ph["project_id"], ph["photo_id"]
        close = lambda: self.a.request("PATCH", f"/api/v1/projects/{pid}", json={"closed": True})
        is_open = lambda: self.a.get(f"/api/v1/projects/{pid}").json()["closed_at"] is None
        close()
        self.assertFalse(is_open())
        self.assertEqual(self.a.get(f"/api/v1/photos/{phid}/map").status_code, 200)   # reading keeps it closed
        self.a.post(f"/api/v1/photos/{phid}/elevation")
        self.assertFalse(is_open())
        mv = self.a.get(f"/api/v1/photos/{phid}/map").json()
        r = self.a.put(f"/api/v1/photos/{phid}/map", json={"map": mv["map"], "base_version": mv["version"]})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(is_open())                                                    # a map save
        close()
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": phid, "request_id": rid(), "color": "#445566"})
        self.drain()
        self.assertTrue(is_open())                                                    # a preview
        close()
        r = self.a.post(f"/api/v1/projects/{pid}/photos", content=jpeg(synthetic_kitchen()),
                        params={"request_id": rid()}, headers={"content-type": "image/jpeg"})
        self.assertEqual(r.status_code, 201)
        self.assertTrue(is_open())                                                    # a new photo


class TestCrossUser(ApiCase):
    """app-CLAUDE §4: user B tries to read / write user A's rows and files – every call must fail."""

    def test_b_cannot_touch_a(self):
        self.make(straighten_preview="stub")                 # T-027 note 6: the straighten route is in the list too
        ph, map_job = self.mapped_photo()
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(), "color": "#112233"})
        self.drain()
        render_job = r.json()["job_id"]
        pid, phid = ph["project_id"], ph["photo_id"]
        calls = [
            ("GET", f"/api/v1/projects/{pid}", None),
            ("PATCH", f"/api/v1/projects/{pid}", {"training_consent": True}),
            ("PATCH", f"/api/v1/projects/{pid}", {"training_consent": False}),
            ("POST", f"/api/v1/projects/{pid}/photos", None),
            ("GET", f"/api/v1/photos/{phid}", None),
            ("GET", f"/api/v1/photos/{phid}/image", None),
            ("GET", f"/api/v1/photos/{phid}/map", None),
            ("PUT", f"/api/v1/photos/{phid}/map", {"map": {"lines": {}, "fronts": []}}),
            ("POST", f"/api/v1/photos/{phid}/elevation", {}),
            ("POST", f"/api/v1/photos/{phid}/elevation/pdf", {"lang": "en"}),
            ("POST", f"/api/v1/photos/{phid}/elevation/pdf-mm",
             {"lang": "en", "final_quote_signed": True, "scale": {"front_id": "F1", "width_mm": 600}}),
            ("GET", f"/api/v1/jobs/{map_job}", None),
            ("GET", f"/api/v1/jobs/{render_job}", None),
            ("GET", f"/api/v1/jobs/{render_job}/image", None),
            ("POST", "/api/v1/jobs/auto-map", {"photo_id": phid, "request_id": rid()}),
            ("POST", "/api/v1/jobs/render", {"photo_id": phid, "request_id": rid(), "color": "#112233"}),
            ("POST", "/api/v1/jobs/straighten", {"photo_id": phid, "request_id": rid(), "color": "#112233"}),  # T-023
            ("PATCH", f"/api/v1/projects/{pid}", {"closed": True}),              # T-025
            ("POST", f"/api/v1/photos/{phid}/map/checked", None),               # T-094
            ("DELETE", f"/api/v1/photos/{phid}", None),                         # T-025
            ("DELETE", f"/api/v1/projects/{pid}", None),                        # T-025
        ]
        for method, path, body in calls:
            kw = {"json": body} if body is not None else {}
            if path.endswith("/photos"):
                kw = {"content": jpeg(synthetic_kitchen()), "params": {"request_id": rid(), "homeowner_consent": True}}
            r = self.b.request(method, path, **kw)
            self.assertEqual((r.status_code, r.json()["reason"]), (404, "NOT_FOUND"), f"{method} {path}")
        self.assertEqual(self.b.get("/api/v1/projects").json(), [])
        self.assertEqual(self.b.post("/api/v1/projects", json={"title": ""}).json()["job_number"], 1)   # B's own count
        self.assertEqual(self.a.get(f"/api/v1/photos/{phid}/map").json()["version"], 1)   # A's map untouched
        self.assertFalse(self.a.get(f"/api/v1/projects/{pid}").json()["training_consent"])  # A's tick untouched
        self.assertEqual(self.provider.calls, 1)                                           # B started nothing
        # T-025: B's deletes and close changed nothing of A's: the job, its photo, the image and the render are there
        got = self.a.get(f"/api/v1/projects/{pid}").json()
        self.assertEqual(([x["photo_id"] for x in got["photos"]], got["closed_at"]), ([phid], None))
        self.assertEqual(self.a.get(f"/api/v1/photos/{phid}/image").status_code, 200)
        self.assertEqual(self.a.get(f"/api/v1/jobs/{render_job}/image").status_code, 200)

    def test_storage_paths_are_per_user(self):
        from cloud.storage import LocalDiskStorage
        st = LocalDiskStorage(tempfile.mkdtemp())
        st.put("photos", self.A, "p/x/work.jpg", b"a")
        self.assertIsNone(st.get("photos", self.B, "p/x/work.jpg"))
        for bad in ("../x", "/abs", "p/../../x", "", "p//x"):
            with self.assertRaises(ValueError):
                st.put("photos", self.A, bad, b"x")
        with self.assertRaises(ValueError):
            st.put("photos", "not-a-user", "p/x", b"x")

    def test_delete_account(self):
        self.make()
        ph, _ = self.mapped_photo()
        self.assertEqual(self.a.delete("/api/v1/me").status_code, 204)
        self.assertEqual(self.a.get(f"/api/v1/photos/{ph['photo_id']}").status_code, 404)
        self.assertEqual(self.a.get("/api/v1/projects").json(), [])
        if self.SUPABASE:
            self.assertEqual([k for (b, k) in self.fake.objects if k.startswith(self.A)], [])
        else:
            self.assertFalse(os.path.exists(os.path.join(self.tmp, "photos", self.A)))


if __name__ == "__main__":
    unittest.main()
