"""T-023 – the "align fronts" preview step (D-176 step 2, D-177 checked maps only): server STUB behind
STRAIGHTEN_PREVIEW. $0: fake login, fake renderer, synthetic kitchen only. No engine code is tested here.

Run from server/:  .venv/Scripts/python -m unittest tests.test_straighten_preview -v
"""
import os
import sys
import unittest
from unittest import mock

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.config import ConfigError, Settings  # noqa: E402
from cloud.straighten import (REASON_CODES, REASON_PREFIXES, EngineStraightener, reason_code,  # noqa: E402
                               straighten_stub)
from tests.test_cloud_api import ApiCase, rid  # noqa: E402


class TestStraightenPreview(ApiCase):
    def straighten(self, ph, color="#3b536b", request_id=None, map_version=None):
        body = {"photo_id": ph["photo_id"], "request_id": request_id or rid(), "color": color}
        if map_version:
            body["map_version"] = map_version
        return self.a.post("/api/v1/jobs/straighten", json=body)

    def check_map(self, ph, on=True):
        """The owner's "mark as checked" (D-77): owner_checked on the map, saved as a new version."""
        cur = self.a.get(f"/api/v1/photos/{ph['photo_id']}/map").json()
        m = dict(cur["map"])
        if on:
            m["owner_checked"] = "2026-12-19T10:00:00Z"
        else:
            m.pop("owner_checked", None)
        r = self.a.put(f"/api/v1/photos/{ph['photo_id']}/map", json={"map": m, "base_version": cur["version"]})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["version"]

    def test_off_by_default(self):
        self.make()
        ph, _ = self.mapped_photo()
        self.check_map(ph)
        r = self.straighten(ph)
        self.assertEqual((r.status_code, r.json()["reason"]), (501, "STRAIGHTEN_OFF"))
        h = self.a.get("/api/v1/health").json()
        self.assertEqual(h["straighten"], {"available": False, "reason": "STRAIGHTEN_OFF", "paused_until": None})

    def test_unchecked_map_refused(self):
        self.make(straighten_preview="stub")
        ph, _ = self.mapped_photo()
        r = self.straighten(ph)
        self.assertEqual((r.status_code, r.json()["reason"]), (409, "MAP_NOT_CHECKED"))
        self.assertTrue(self.a.get("/api/v1/health").json()["straighten"]["available"])

    def test_stub_returns_marked_as_is_render(self):
        self.make(straighten_preview="stub")
        ph, _ = self.mapped_photo()
        v = self.check_map(ph)
        asis = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(),
                                                         "color": "#3b536b", "map_version": v})
        r = self.straighten(ph, map_version=v)
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual((j["kind"], j["status"]), ("render", "done"), j.get("error"))
        self.assertEqual((j["result"]["mode"], j["result"]["stub"], j["result"]["map_version"], j["result"]["color"]),
                         ("straighten", True, v, "#3B536B"))
        # D-176: the step-2 image is not held to the step-1 bleed rule, so no 0.0 is claimed for it (T-023 r3)
        self.assertEqual((j["result"]["bleed_pct"], j["result"]["step1_bleed_pct"]), (None, 0.0))
        self.assertEqual(self.a.get(f"/api/v1/jobs/{asis.json()['job_id']}").json()["result"]["bleed_pct"], 0.0)
        a = self.a.get(f"/api/v1/jobs/{asis.json()['job_id']}/image")
        b = self.a.get(f"/api/v1/jobs/{j['job_id']}/image")
        self.assertEqual((b.status_code, b.headers["content-type"]), (200, "image/jpeg"))
        ia = cv2.imdecode(np.frombuffer(a.content, np.uint8), cv2.IMREAD_COLOR).astype(int)
        ib = cv2.imdecode(np.frombuffer(b.content, np.uint8), cv2.IMREAD_COLOR).astype(int)
        h, w = ia.shape[:2]
        # the middle is the as-is render (JPEG noise only); the edge carries the stub's frame
        self.assertLess(np.abs(ia[h // 4:3 * h // 4, w // 4:3 * w // 4] - ib[h // 4:3 * h // 4, w // 4:3 * w // 4]).max(), 12)
        changed = (np.abs(ia[:4] - ib[:4]).max(axis=2) > 40).mean()          # dashes: about half the top edge
        self.assertGreater(changed, 0.35)
        self.assertEqual(len(self.guard.rows()), 1)                          # only the map's ledger row: $0

    def test_same_request_id_same_job_and_reuse_refused(self):
        self.make(straighten_preview="stub")
        ph, _ = self.mapped_photo()
        self.check_map(ph)
        r_id = rid()
        first = self.straighten(ph, request_id=r_id)
        again = self.straighten(ph, request_id=r_id)
        self.assertEqual((first.status_code, again.status_code), (202, 200))
        self.assertEqual(first.json()["job_id"], again.json()["job_id"])
        other = self.straighten(ph, color="#112233", request_id=r_id)
        self.assertEqual((other.status_code, other.json()["reason"]), (409, "REQUEST_ID_REUSED"))
        # an as-is render may not reuse a straighten request id either (same job kind, other fingerprint)
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": r_id, "color": "#3b536b"})
        self.assertEqual((r.status_code, r.json()["reason"]), (409, "REQUEST_ID_REUSED"))

    def test_edit_clears_check_and_old_version_stays_checked(self):
        self.make(straighten_preview="stub")
        ph, _ = self.mapped_photo()
        v_checked = self.check_map(ph)
        v_edited = self.check_map(ph, on=False)                               # an edit drops the mark (D-77)
        self.assertEqual(self.straighten(ph).json()["reason"], "MAP_NOT_CHECKED")
        self.assertEqual(self.straighten(ph, map_version=v_edited).json()["reason"], "MAP_NOT_CHECKED")
        self.assertEqual(self.straighten(ph, map_version=v_checked).status_code, 202)

    def test_carpenter_checked_map_counts(self):
        """D-177 (T-023 r2): the carpenter's "finish" (carpenter_checked) counts like the owner's mark."""
        self.make(straighten_preview="stub")
        ph, _ = self.mapped_photo()
        cur = self.a.get(f"/api/v1/photos/{ph['photo_id']}/map").json()
        m = {**cur["map"], "carpenter_checked": "2026-12-19T10:00:00Z"}
        r = self.a.put(f"/api/v1/photos/{ph['photo_id']}/map", json={"map": m, "base_version": cur["version"]})
        self.assertEqual(r.status_code, 200, r.content)                       # the schema takes the new field
        saved = self.a.get(f"/api/v1/photos/{ph['photo_id']}/map").json()["map"]
        self.assertEqual(saved["carpenter_checked"], "2026-12-19T10:00:00Z")
        self.assertEqual(self.straighten(ph).status_code, 202)

    def test_glass_option_reaches_the_job_its_key_and_step_two(self):
        """T-023 x T-024 join: paint_included_glass works on the straighten route as on the render route: it goes into
        the job (step 1 paints included glass), into the request-id key, and step 2 gets the same glass-painted map."""
        self.make(straighten_preview="stub")
        ph, _ = self.mapped_photo()
        cur = self.a.get(f"/api/v1/photos/{ph['photo_id']}/map").json()
        m = dict(cur["map"])
        door = next(f for f in m["fronts"] if f.get("type", "front") == "front" and f.get("kind") != "drawer")
        door.update(type="glass", quote=True)                                 # included glass
        m["owner_checked"] = "2026-12-19T10:00:00Z"
        r = self.a.put(f"/api/v1/photos/{ph['photo_id']}/map", json={"map": m, "base_version": cur["version"]})
        self.assertEqual(r.status_code, 200, r.content)
        seen = []
        real = straighten_stub

        def spy(self_, photo, map_doc, asis):
            seen.append(next(f for f in map_doc["fronts"] if f["id"] == door["id"])["type"])
            return real(asis), {"shown": True, "reason_code": None, "reason": None, "stub": True}

        def run(**extra):
            body = {"photo_id": ph["photo_id"], "request_id": rid(), "color": "#3b536b", **extra}
            r = self.a.post("/api/v1/jobs/straighten", json=body)
            self.assertEqual(r.status_code, 202, r.content)
            self.drain()
            j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
            self.assertEqual(j["status"], "done", j.get("error"))
            return body, j["result"]["painted_px"]

        with mock.patch("cloud.straighten.StubStraightener.straighten", spy):
            body, off = run()
            _, on = run(paint_included_glass=True)
        self.assertLess(off, on)                                              # step 1 painted the included glass
        self.assertEqual(seen, ["glass", "front"])                            # step 2 got the same map as step 1
        again = self.a.post("/api/v1/jobs/straighten", json={**body, "paint_included_glass": True})
        self.assertEqual((again.status_code, again.json()["reason"]), (409, "REQUEST_ID_REUSED"))

    def test_input_checks_and_cross_user(self):
        self.make(straighten_preview="stub")
        ph, _ = self.mapped_photo()
        self.check_map(ph)
        self.assertEqual(self.straighten(ph, color="blue").json()["reason"], "COLOR_INVALID")
        self.assertEqual(self.straighten(ph, request_id="x").json()["reason"], "REQUEST_ID_INVALID")
        r = self.b.post("/api/v1/jobs/straighten", json={"photo_id": ph["photo_id"], "request_id": rid(), "color": "#112233"})
        self.assertEqual((r.status_code, r.json()["reason"]), (404, "NOT_FOUND"))

    def test_stub_not_allowed_in_production(self):
        with self.assertRaises(ConfigError):
            Settings.from_env({"RULER_ENV": "production", "STRAIGHTEN_PREVIEW": "stub", "AUTH_MODE": "supabase",
                               "SUPABASE_URL": "https://x.test", "SUPABASE_SECRET_KEY": "placeholder",
                               "DATA_MODE": "supabase", "SPEND_MODE": "supabase", "STORAGE_MODE": "supabase",
                               "RENDER_ENGINE": "off", "AUTO_MAP_PROVIDER": "off"})
        self.assertEqual(Settings.from_env({"RULER_ENV": "test"}).straighten_preview, "off")
        self.assertEqual(Settings.from_env({"RULER_ENV": "test", "STRAIGHTEN_PREVIEW": "stub"}).straighten_preview, "stub")

    def test_stub_frame_only_at_the_edge(self):
        img = np.full((300, 400, 3), 128, np.uint8)
        out = straighten_stub(img)
        self.assertTrue((out[10:-10, 10:-10] == 128).all())
        self.assertFalse((out[:4] == 128).all())
        self.assertTrue((img == 128).all())                                   # input untouched


class TestStraightenReopens(ApiCase):
    """T-028 (Vera QA join F1 on T-023): an Align fronts job on a closed job opens it again, exactly like the render
    route (T-025 reopen_on_work): same place in the flow, the purge mark cleared, refusals leave it closed."""
    ROUTES = ("/api/v1/jobs/render", "/api/v1/jobs/straighten")

    def checked_photo(self):
        self.make(straighten_preview="stub")
        ph, _ = self.mapped_photo()
        cur = self.a.get(f"/api/v1/photos/{ph['photo_id']}/map").json()
        r = self.a.put(f"/api/v1/photos/{ph['photo_id']}/map",
                       json={"map": {**cur["map"], "owner_checked": "2026-12-19T10:00:00Z"}, "base_version": cur["version"]})
        self.assertEqual(r.status_code, 200, r.content)
        return ph

    def job(self, route, ph, c=None, color="#3b536b"):
        return (c or self.a).post(route, json={"photo_id": ph["photo_id"], "request_id": rid(), "color": color})

    def state(self, ph):
        got = self.a.get(f"/api/v1/projects/{ph['project_id']}").json()
        return got["closed_at"], got["photos_deleted_at"]

    def close(self, ph):
        r = self.a.request("PATCH", f"/api/v1/projects/{ph['project_id']}", json={"closed": True})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNotNone(self.state(ph)[0])

    def test_closed_job_opened_again_by_each_job_route(self):
        ph = self.checked_photo()
        for route in self.ROUTES:
            with self.subTest(route=route):
                self.close(ph)
                r = self.job(route, ph)
                self.assertEqual(r.status_code, 202, r.content)
                self.assertEqual(self.state(ph), (None, None))       # open again at submit, before the job runs
                self.drain()
                self.assertEqual(self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()["status"], "done")
                self.assertEqual(self.state(ph), (None, None))

    def test_open_job_unchanged(self):
        ph = self.checked_photo()
        repo = self.app.state.repo
        before = repo.get_project(self.A, ph["project_id"])
        calls = []
        real = repo.set_closed
        repo.set_closed = lambda *a, **kw: calls.append((a, kw)) or real(*a, **kw)
        r = self.job("/api/v1/jobs/straighten", ph)
        self.drain()
        repo.set_closed = real
        self.assertEqual(r.status_code, 202, r.content)
        self.assertEqual(calls, [])                                   # no write at all for an open job
        after = repo.get_project(self.A, ph["project_id"])
        self.assertEqual((after.closed_at, after.photos_purged_at, after.training_consent),
                         (before.closed_at, before.photos_purged_at, before.training_consent))

    def test_refused_jobs_leave_it_closed(self):
        ph = self.checked_photo()
        self.close(ph)
        closed = self.state(ph)
        for route in self.ROUTES:
            with self.subTest(route=route):
                r = self.job(route, ph, c=self.b)                     # another user's job: refused, A's stays closed
                self.assertEqual((r.status_code, r.json()["reason"]), (404, "NOT_FOUND"))
                self.assertEqual(self.job(route, ph, color="blue").json()["reason"], "COLOR_INVALID")
                self.assertEqual(self.state(ph), closed)
        # an unchecked map is refused before any work, so it stays closed too (check cleared by a save that reopens)
        cur = self.a.get(f"/api/v1/photos/{ph['photo_id']}/map").json()
        m = {k: v for k, v in cur["map"].items() if k != "owner_checked"}
        self.assertEqual(self.a.put(f"/api/v1/photos/{ph['photo_id']}/map",
                                    json={"map": m, "base_version": cur["version"]}).status_code, 200)
        self.close(ph)
        closed = self.state(ph)
        r = self.job("/api/v1/jobs/straighten", ph)
        self.assertEqual((r.status_code, r.json()["reason"]), (409, "MAP_NOT_CHECKED"))
        self.assertEqual(self.state(ph), closed)

    def test_purge_mark_cleared_like_the_render_route(self):
        from datetime import timedelta
        from cloud import retention
        ph = self.checked_photo()
        for route in self.ROUTES:
            with self.subTest(route=route):
                self.close(ph)
                self.clock.t += timedelta(days=91)
                self.assertEqual(retention.run(self.app.state.repo, self.app.state.storage, self.clock()).purged,
                                 [ph["project_id"]])
                self.assertIsNotNone(self.state(ph)[1])
                r = self.job(route, ph)
                self.assertEqual(r.status_code, 202, r.content)
                self.drain()                                          # the file is gone: the job itself may fail
                self.assertEqual(self.state(ph), (None, None))       # open and not marked

    def test_reopen_clears_a_mark_the_purge_set_between_its_read_and_write(self):    # as T-025 QA M1
        ph = self.checked_photo()
        repo = self.app.state.repo
        for route in self.ROUTES:
            with self.subTest(route=route):
                self.close(ph)
                closed = repo.get_project(self.A, ph["project_id"]).closed_at
                real = repo.set_closed

                def purge_slips_in(user_id, project_id, when, **kw):
                    if when is None and not kw.get("reset_purge"):
                        self.assertTrue(repo.mark_photos_purged(user_id, project_id, self.clock(), closed_at=closed))
                    return real(user_id, project_id, when, **kw)
                repo.set_closed = purge_slips_in
                r = self.job(route, ph)
                repo.set_closed = real
                self.assertEqual(r.status_code, 202, r.content)
                self.drain()
                self.assertEqual(self.state(ph), (None, None))


class TestStraightenReopensSupabase(TestStraightenReopens):
    SUPABASE = True


class TestStraightenEngine(ApiCase):
    """The real engine call (engine/straighten.py, Ruler t10-straighten 5f7706e) on the synthetic kitchen only."""

    def make(self, straightener=None, **kw):
        if straightener is None:
            return super().make(**kw)
        with mock.patch("cloud.api.make_straightener", lambda kind: straightener):
            return super().make(**kw)

    def run_job(self, ph, v):
        r = self.a.post("/api/v1/jobs/straighten", json={"photo_id": ph["photo_id"], "request_id": rid(),
                                                         "color": "#3b536b", "map_version": v})
        self.assertEqual(r.status_code, 202, r.content)
        asis = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(),
                                                         "color": "#3b536b", "map_version": v})
        self.app.state.runner.drain(120)             # the engine takes ~10 s on the 1800 px synthetic kitchen
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual(j["status"], "done", j.get("error"))
        dec = lambda jid: cv2.imdecode(np.frombuffer(self.a.get(f"/api/v1/jobs/{jid}/image").content, np.uint8),
                                       cv2.IMREAD_COLOR).astype(int)
        return j, dec(asis.json()["job_id"]), dec(j["job_id"])

    def checked(self, ph, edit=None):
        cur = self.a.get(f"/api/v1/photos/{ph['photo_id']}/map").json()
        m = {**cur["map"], "carpenter_checked": "2026-12-19T10:00:00Z"}
        if edit:
            m = edit(m)
        r = self.a.put(f"/api/v1/photos/{ph['photo_id']}/map", json={"map": m, "base_version": cur["version"]})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["version"]

    def test_pack_off_keeps_the_route_off(self):
        """The kitchens pack has straighten off until the owner reviews the sheets: engine mode is then not ready."""
        self.assertFalse(EngineStraightener().ready)
        self.make(straighten_preview="engine")
        ph, _ = self.mapped_photo()
        self.checked(ph)
        r = self.a.post("/api/v1/jobs/straighten", json={"photo_id": ph["photo_id"], "request_id": rid(), "color": "#3b536b"})
        self.assertEqual((r.status_code, r.json()["reason"]), (501, "STRAIGHTEN_OFF"))
        self.assertFalse(self.a.get("/api/v1/health").json()["straighten"]["available"])

    def test_engine_aligns_a_carpenter_checked_map(self):
        self.make(straightener=EngineStraightener({"straighten": {"enabled": True}}))
        self.assertTrue(self.a.get("/api/v1/health").json()["straighten"]["available"])
        ph, _ = self.mapped_photo()
        j, asis, out = self.run_job(ph, self.checked(ph))
        self.assertEqual((j["result"]["mode"], j["result"]["shown"], j["result"]["reason_code"]), ("straighten", True, None))
        self.assertNotIn("stub", j["result"])
        self.assertGreater((np.abs(asis - out).max(axis=2) > 40).sum(), 500)      # fronts moved (not the stub frame)
        h, w = asis.shape[:2]
        self.assertLess(np.abs(asis[:6, w // 3:2 * w // 3] - out[:6, w // 3:2 * w // 3]).max(), 12)   # no stub frame

    def test_engine_not_shown_gives_the_as_is_image_and_a_reason_code(self):
        """One front only: < 3 vertical lines on the vanishing point → not shown, the step-1 image, reason weak_vp."""
        self.make(straightener=EngineStraightener({"straighten": {"enabled": True}}))
        ph, _ = self.mapped_photo()

        def one_front(m):
            f = m["fronts"][0]
            return {**m, "fronts": [f], "lines": {k: m["lines"][k] for k in f["sides"]}}
        j, asis, out = self.run_job(ph, self.checked(ph, one_front))
        self.assertEqual((j["result"]["shown"], j["result"]["reason_code"]), (False, "weak_vp"))
        self.assertLess(np.abs(asis - out).max(), 12)                              # the as-is image (JPEG noise only)

    def test_reason_codes_follow_the_engine_texts(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "engine", "straighten.py"),
                  encoding="utf-8") as fh:
            src = fh.read()
        for prefix, code in REASON_PREFIXES:
            self.assertIn(prefix, src, f"engine reason text changed: {prefix}")       # mirror kept in step
            self.assertEqual(reason_code(prefix + " (details)"), code)
        self.assertEqual(reason_code("hard QA failed: S1_outside_allowed_px"), "qa_failed")
        self.assertEqual(reason_code("something new"), "other")
        self.assertIsNone(reason_code(None))
        self.assertEqual(len(set(REASON_CODES)), 6)


if __name__ == "__main__":
    unittest.main()
