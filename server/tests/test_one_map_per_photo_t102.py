"""T-102: one map job per photo, enforced by the server (money rule, app-CLAUDE §5) – all $0: fake provider / renderer,
synthetic images only.

While an automatic-map job of a photo is queued or running, a new map request for that photo – with ANOTHER request
id (a second device, a new login, a lost reply) – starts nothing and reserves nothing: the server hands back the open
job (HTTP 200), so the app shows it as still working. Edges:
  - a stuck / dead job does not block the photo for ever: the existing lost-job rule (cloud/maintenance.py,
    `stale_after_s`: made before this process started AND quiet for longer than any live engine can work on it) is the
    timeout; such a job is not handed back, a new job starts;
  - a finished (done / failed) job never blocks a new map;
  - another user's photo stays 404, nothing handed back, nothing reserved.
The render route keeps the same rule per render fingerprint (photo + colour + map version + glass): an open identical
render is handed back; another colour is its own job.
"""
import os
import sys
import threading
import unittest
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.providers import FakeRenderEngine  # noqa: E402
from cloud.repo import Job, new_id  # noqa: E402
from tests.test_cloud_api import ApiCase, CountingProvider, rid  # noqa: E402


class HeldProvider(CountingProvider):
    """A map that keeps running until the test lets it go (so the first job is queued / running)."""

    def __init__(self):
        super().__init__()
        self.go, self.started = threading.Event(), threading.Event()

    def auto_map(self, image_bgr, job_params=None):
        self.started.set()
        self.go.wait(10)
        return super().auto_map(image_bgr, job_params)


class HeldRenderer(FakeRenderEngine):
    def __init__(self):
        super().__init__()
        self.go, self.calls = threading.Event(), 0

    def render(self, image_bgr, map_doc, color_hex):
        self.calls += 1
        self.go.wait(10)
        return super().render(image_bgr, map_doc, color_hex)


class OneMapCase(ApiCase):
    def setUp(self):
        self.held = HeldProvider()

    def tearDown(self):
        self.held.go.set()
        if getattr(self, "held_r", None) is not None:
            self.held_r.go.set()
        super().tearDown()

    def maps(self):
        return [x for x in self.guard.rows() if x.kind == "map"]

    def test_second_request_id_while_running_gets_the_same_job_and_no_reservation(self):
        """Requirement 4 (fail-first on live code: 2 jobs, 2 reservations)."""
        self.make(provider=self.held, est=0.5)
        ph = self.photo()["photo_id"]
        r1 = self.auto_map(ph)
        self.assertEqual(r1.status_code, 202, r1.content)
        self.assertTrue(self.held.started.wait(5))                   # the first job is running
        r2 = self.auto_map(ph)                                       # another device: a new request id
        self.assertEqual(r2.status_code, 200, r2.content)
        self.assertEqual(r2.json()["job_id"], r1.json()["job_id"])
        self.assertIn(r2.json()["status"], ("queued", "running"))
        self.assertEqual(len(self.maps()), 1)                        # one reservation in the spend ledger
        self.held.go.set()
        self.drain()
        self.assertEqual(self.provider.calls, 1)
        self.assertEqual([(x.status, x.actual_usd) for x in self.maps()], [("settled", 0.05)])

    def test_while_queued_too(self):
        """A job still waiting for a worker (queued) blocks the same way."""
        self.make(provider=self.held, est=0.5, job_workers=1)
        p1, p2 = self.photo()["photo_id"], self.photo()["photo_id"]
        self.assertEqual(self.auto_map(p1).status_code, 202)
        self.assertTrue(self.held.started.wait(5))                   # p1 takes the only worker
        r1 = self.auto_map(p2)
        self.assertEqual((r1.status_code, r1.json()["status"]), (202, "queued"))
        r2 = self.auto_map(p2)
        self.assertEqual((r2.status_code, r2.json()["job_id"]), (200, r1.json()["job_id"]))
        self.assertEqual(len(self.maps()), 2)                        # p1 + p2, nothing for the repeat
        self.held.go.set()
        self.drain()
        self.assertEqual(self.provider.calls, 2)

    def test_finished_job_does_not_block_a_new_map(self):
        self.make(provider=self.held, est=0.5)
        self.held.go.set()
        ph = self.photo()["photo_id"]
        self.assertEqual(self.auto_map(ph).status_code, 202)
        self.drain()
        r = self.auto_map(ph)                                        # done → a new map may be asked for
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        self.assertEqual((self.provider.calls, len(self.maps())), (2, 2))

    def test_failed_job_does_not_block_a_new_map(self):
        self.make(provider=CountingProvider(fail=RuntimeError("boom")), est=0.5)
        ph = self.photo()["photo_id"]
        self.assertEqual(self.auto_map(ph).status_code, 202)
        self.drain()
        self.assertEqual(self.auto_map(ph).status_code, 202)

    def _stuck(self, ph, created, status="running"):
        """A job row another (earlier) engine process left open."""
        j = Job(new_id(), self.A, "auto_map", rid(), ph, ph, {"est_usd": 0.5}, status=status, attempts=1,
                created_at=created, started_at=created if status == "running" else None)
        self.app.state.repo.add_job_or_existing(j)
        return j

    def test_dead_job_past_the_lost_job_timeout_does_not_block(self):
        """The existing timeout: maintenance's lost-job rule (made before this process, quiet > stale_after_s)."""
        self.make(provider=self.held, est=0.5)
        self.held.go.set()
        ph = self.photo()["photo_id"]
        quiet = timedelta(seconds=self.app.state.maintenance.stale_after_s)
        start = self.app.state.maintenance.started_at
        dead = self._stuck(ph, start - quiet - timedelta(seconds=1))
        r = self.auto_map(ph)
        self.assertEqual(r.status_code, 202, r.content)
        self.assertNotEqual(r.json()["job_id"], dead.id)
        self.drain()
        self.assertEqual((self.provider.calls, len(self.maps())), (1, 1))

    def test_recent_job_of_an_earlier_process_still_blocks(self):
        """Within stale_after_s it may still be alive on the old instance (deploy overlap): handed back."""
        self.make(provider=self.held, est=0.5)
        ph = self.photo()["photo_id"]
        start = self.app.state.maintenance.started_at
        alive = self._stuck(ph, start - timedelta(seconds=60), status="queued")
        r = self.auto_map(ph)
        self.assertEqual((r.status_code, r.json()["job_id"], r.json()["status"]), (200, alive.id, "queued"))
        self.assertEqual((self.provider.calls, len(self.maps())), (0, 0))

    def test_own_long_running_job_still_blocks(self):
        """A job of THIS process is never lost (every step has a time limit), however long it waits."""
        self.make(provider=self.held, est=0.5)
        ph = self.photo()["photo_id"]
        r1 = self.auto_map(ph)
        self.assertTrue(self.held.started.wait(5))
        self.clock.t += timedelta(hours=3)
        r2 = self.auto_map(ph)
        self.assertEqual((r2.status_code, r2.json()["job_id"]), (200, r1.json()["job_id"]))
        self.assertEqual(len(self.maps()), 1)

    def test_other_users_photo_is_404_while_its_map_runs(self):
        self.make(provider=self.held, est=0.5)
        ph = self.photo()["photo_id"]
        self.assertEqual(self.auto_map(ph).status_code, 202)
        self.assertTrue(self.held.started.wait(5))
        r = self.auto_map(ph, c=self.b)
        self.assertEqual((r.status_code, r.json()["reason"]), (404, "NOT_FOUND"))
        self.assertNotIn("job_id", r.json())
        self.assertEqual(len(self.maps()), 1)
        self.assertEqual([x.user_id for x in self.maps()], [self.A])

    def test_render_same_fingerprint_while_running_is_handed_back(self):
        """Requirement 5: the render route ($0) keeps the same rule per fingerprint; another colour is its own job."""
        self.held_r = HeldRenderer()
        self.make(provider=self.held, renderer=self.held_r, est=0.5)
        self.held.go.set()
        ph = self.photo()["photo_id"]
        self.auto_map(ph)
        self.drain()
        body = lambda c: {"photo_id": ph, "request_id": rid(), "color": c}      # noqa: E731
        r1 = self.a.post("/api/v1/jobs/render", json=body("#112233"))
        self.assertEqual(r1.status_code, 202, r1.content)
        r2 = self.a.post("/api/v1/jobs/render", json=body("#112233"))
        self.assertEqual((r2.status_code, r2.json()["job_id"]), (200, r1.json()["job_id"]))
        r3 = self.a.post("/api/v1/jobs/render", json=body("#445566"))
        self.assertEqual(r3.status_code, 202, r3.content)
        self.assertNotEqual(r3.json()["job_id"], r1.json()["job_id"])
        self.held_r.go.set()
        self.drain()
        self.assertEqual(self.held_r.calls, 2)
        r4 = self.a.post("/api/v1/jobs/render", json=body("#112233"))            # finished → a new render may run
        self.assertEqual(r4.status_code, 202, r4.content)

    def test_handed_back_render_uses_no_rate_token(self):
        """T-107 (Vera's T-102 note): a render handed back (an open job, same fingerprint) starts nothing, so it spends
        no render rate token; a new, different render still counts. Limit 2 a minute: r1 + r3 fill it, r4 is refused."""
        self.held_r = HeldRenderer()
        self.make(provider=self.held, renderer=self.held_r, est=0.5, rate_render=(2, 100))
        self.held.go.set()
        ph = self.photo()["photo_id"]
        self.auto_map(ph)
        self.drain()
        body = lambda c: {"photo_id": ph, "request_id": rid(), "color": c}      # noqa: E731
        r1 = self.a.post("/api/v1/jobs/render", json=body("#112233"))
        self.assertEqual(r1.status_code, 202, r1.content)
        r2 = self.a.post("/api/v1/jobs/render", json=body("#112233"))                # handed back while r1 runs
        self.assertEqual((r2.status_code, r2.json()["job_id"]), (200, r1.json()["job_id"]))
        self.assertEqual(len(self.app.state.rate._hits[(self.A, "render")]), 1)    # one use, not two
        r3 = self.a.post("/api/v1/jobs/render", json=body("#445566"))                # new render: counts (2nd use)
        self.assertEqual(r3.status_code, 202, r3.content)
        r4 = self.a.post("/api/v1/jobs/render", json=body("#778899"))
        self.assertEqual((r4.status_code, r4.json()["reason"]), (429, "RATE_RENDER"))

    def test_handed_back_straighten_uses_no_rate_token(self):
        """The same on the "align fronts" route."""
        self.held_r = HeldRenderer()
        self.make(provider=self.held, renderer=self.held_r, est=0.5, straighten_preview="stub", rate_straighten=(2, 100))
        self.held.go.set()
        ph = self.photo()["photo_id"]
        self.auto_map(ph)
        self.drain()
        self._save_map(ph, owner_checked="2026-12-19T10:00:00Z")                       # checked (D-177)
        body = lambda c: {"photo_id": ph, "request_id": rid(), "color": c}      # noqa: E731
        r1 = self.a.post("/api/v1/jobs/straighten", json=body("#112233"))
        self.assertEqual(r1.status_code, 202, r1.content)
        r1b = self.a.post("/api/v1/jobs/straighten", json=body("#112233"))
        self.assertEqual((r1b.status_code, r1b.json()["job_id"]), (200, r1.json()["job_id"]))
        self.assertEqual(len(self.app.state.rate._hits[(self.A, "straighten")]), 1)
        r2 = self.a.post("/api/v1/jobs/straighten", json=body("#445566"))
        self.assertEqual(r2.status_code, 202, r2.content)
        r3 = self.a.post("/api/v1/jobs/straighten", json=body("#778899"))
        self.assertEqual((r3.status_code, r3.json()["reason"]), (429, "RATE_STRAIGHTEN"))

    def _save_map(self, ph, **extra):
        """Another device saves the map: a new version (same fronts, optional extra fields)."""
        cur = self.a.get(f"/api/v1/photos/{ph}/map").json()
        r = self.a.put(f"/api/v1/photos/{ph}/map", json={"map": {**cur["map"], **extra}, "base_version": cur["version"]})
        self.assertEqual(r.status_code, 200, r.content)
        return cur["version"], r.json()["version"]

    def test_render_of_an_older_map_is_not_handed_back(self):
        """T-102 r2 (Vera's probe, failed on b301135: 200, the same job, map_version 1). The app's preview sends no
        map_version: after another device saved map v2, the same colour must render v2, not get the open v1 render."""
        self.held_r = HeldRenderer()
        self.make(provider=self.held, renderer=self.held_r, est=0.5)
        self.held.go.set()
        ph = self.photo()["photo_id"]
        self.auto_map(ph)
        self.drain()
        body = lambda: {"photo_id": ph, "request_id": rid(), "color": "#112233"}      # noqa: E731 – as the app: no version
        r1 = self.a.post("/api/v1/jobs/render", json=body())
        self.assertEqual(r1.status_code, 202, r1.content)
        v_old, v_new = self._save_map(ph)
        r2 = self.a.post("/api/v1/jobs/render", json=body())
        self.assertEqual(r2.status_code, 202, r2.content)
        self.assertNotEqual(r2.json()["job_id"], r1.json()["job_id"])
        r3 = self.a.post("/api/v1/jobs/render", json=body())                       # v2's render is open: handed back
        self.assertEqual((r3.status_code, r3.json()["job_id"]), (200, r2.json()["job_id"]))
        self.held_r.go.set()
        self.drain()
        got = lambda r: self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()["result"]["map_version"]  # noqa: E731
        self.assertEqual((v_old, v_new, got(r1), got(r2)), (1, 2, 1, 2))
        self.assertEqual(self.held_r.calls, 2)

    def test_straighten_of_an_older_map_is_not_handed_back(self):
        """The same on the "align fronts" route (it allows no map_version too)."""
        self.held_r = HeldRenderer()
        self.make(provider=self.held, renderer=self.held_r, est=0.5, straighten_preview="stub")
        self.held.go.set()
        ph = self.photo()["photo_id"]
        self.auto_map(ph)
        self.drain()
        self._save_map(ph, owner_checked="2026-12-19T10:00:00Z")                       # v2, checked (D-177)
        body = lambda: {"photo_id": ph, "request_id": rid(), "color": "#112233"}      # noqa: E731
        r1 = self.a.post("/api/v1/jobs/straighten", json=body())
        self.assertEqual(r1.status_code, 202, r1.content)
        r1b = self.a.post("/api/v1/jobs/straighten", json=body())                  # same map version: handed back
        self.assertEqual((r1b.status_code, r1b.json()["job_id"]), (200, r1.json()["job_id"]))
        r0 = self.a.post("/api/v1/jobs/render", json=body())                       # a plain preview is its own job
        self.assertEqual(r0.status_code, 202, r0.content)
        _, v3 = self._save_map(ph)                                                   # v3, still checked
        r2 = self.a.post("/api/v1/jobs/straighten", json=body())
        self.assertEqual(r2.status_code, 202, r2.content)
        self.assertNotEqual(r2.json()["job_id"], r1.json()["job_id"])
        self.held_r.go.set()
        self.drain()
        got = lambda r: self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()["result"]["map_version"]  # noqa: E731
        self.assertEqual((got(r1), got(r2), v3), (2, 3, 3))


class OneMapSupabase(OneMapCase):
    """The same rules through the Supabase adapters (tests/fake_supabase.py)."""
    SUPABASE = True


if __name__ == "__main__":
    unittest.main()
