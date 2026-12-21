"""T-033 (T-030 items 7, 8, 11, 12 + server QA point 8) – all $0, synthetic images only, fake login / fake Supabase.

  7  in-engine maintenance: lost jobs after a restart, stale reservations, retention; one run at a time; lifespan
  8  D-151 grace: delete + re-upload never gives the grace back (repro: fails on the old code)
  11 automatic maps: off by default everywhere; `agent` refused in staging / production until blur + consent check
  12 nits: non-UUID ids → 404 before the database, no docs / env name in production, CORS checked in production
  QA 8 DELETE /me: a render that lands mid-delete is swept too
Each API test runs twice: in memory and through the Supabase adapters (tests/fake_supabase.py).
"""
import asyncio
import os
import sys
import unittest
import uuid
from datetime import timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import config as C  # noqa: E402
from cloud.api import create_app  # noqa: E402
from cloud.config import ConfigError, Settings  # noqa: E402
from cloud.jobs import render_path  # noqa: E402
from cloud.repo import Job, new_id  # noqa: E402
from cloud.spend import InMemorySpendGuard, Limits  # noqa: E402
from tests.asgi_client import Client  # noqa: E402
from tests.test_cloud_api import ApiCase, jpeg, rid, synthetic_kitchen  # noqa: E402

PROD = {"RULER_ENV": "production", "AUTH_MODE": "supabase", "SUPABASE_URL": "https://x.supabase.test",
        "SUPABASE_SECRET_KEY": "sb_secret_test_only", "DATA_MODE": "supabase", "SPEND_MODE": "supabase",
        "STORAGE_MODE": "supabase", "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"}
WEB = "https://app.example.test"
STAGING = {"RULER_ENV": "staging", "AUTH_MODE": "supabase", "SUPABASE_URL": "https://x.supabase.test",
           "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"}
DEV = {"RULER_ENV": "development", "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"}
TEST = {"RULER_ENV": "test", "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"}


class OpsCase(ApiCase):
    def upload(self, pid, c=None):
        r = (c or self.a).post(f"/api/v1/projects/{pid}/photos", content=jpeg(synthetic_kitchen()),
                               params={"request_id": rid()}, headers={"content-type": "image/jpeg"})
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()["photo_id"]

    def map_rows(self):
        return [x for x in self.guard.rows() if x.kind == "map"]


# ---------------------------------------------------------------- 8: D-151 grace survives delete + re-upload
class TestGraceKeptOnDelete(OpsCase):
    def test_delete_and_reupload_gives_no_fresh_grace(self):
        """Repro (billing review 3): cap 2 photos. A's map (within the limit) starts the job; X takes the one grace
        try; deleting X and uploading the same photo again must NOT give a second grace map (old code: 202)."""
        self.make(caps=(1, 10.0, 200.0), est=0.5, max_photos_per_project=2)
        pid = self.project()
        a = self.upload(pid)
        self.assertEqual(self.auto_map(a).status_code, 202)                      # limit (1) reached
        self.drain()
        x = self.upload(pid)
        r = self.auto_map(x)
        self.assertEqual((r.status_code, r.json().get("over_daily_limit")), (202, True))
        self.drain()
        self.assertEqual(self.a.delete(f"/api/v1/photos/{x}").status_code, 204)
        again = self.upload(pid)                                                 # the same photo, uploaded again
        r = self.auto_map(again)
        self.assertEqual((r.status_code, r.json().get("reason")), (429, "USER_DAILY"))   # old code: (202, None)
        self.drain()
        self.assertEqual((self.provider.calls, len(self.map_rows())), (2, 2))
        self.assertEqual(self.app.state.repo.get_project(self.A, pid).map_tries_deleted, 1)

    def test_delete_reupload_loop_stays_under_the_job_cap(self):
        """The review's loop (12 grace maps with a 2/day limit): now at most cap - 1 grace maps per job, ever."""
        self.make(caps=(2, 100.0, 1000.0), est=0.5)
        pid = self.project()
        self.assertEqual(self.auto_map(self.upload(pid)).status_code, 202)      # starts the job
        self.assertEqual(self.auto_map(self._other_job_photo()).status_code, 202)   # the daily limit (2) is used
        self.drain()
        grace = 0
        for _ in range(12):
            y = self.upload(pid)
            r = self.auto_map(y)
            if r.status_code == 202:
                self.assertTrue(r.json()["over_daily_limit"])
                grace += 1
            else:
                self.assertEqual(r.json()["reason"], "USER_DAILY")
            self.drain()
            self.assertEqual(self.a.delete(f"/api/v1/photos/{y}").status_code, 204)
        self.assertEqual(grace, 7)                                               # 1 accepted + 7 grace = cap 8
        self.assertEqual(self.provider.calls, 2 + 7)

    def _other_job_photo(self):
        return self.upload(self.project())

    def test_photo_without_maps_adds_nothing_and_failed_maps_within_limit_do_not_count(self):
        self.make(caps=(5, 10.0, 200.0), est=0.5)
        pid = self.project()
        plain = self.upload(pid)
        self.assertEqual(self.a.delete(f"/api/v1/photos/{plain}").status_code, 204)
        self.assertEqual(self.app.state.repo.get_project(self.A, pid).map_tries_deleted, 0)
        self.provider.fail = RuntimeError("provider down")
        failed = self.upload(pid)
        self.assertEqual(self.auto_map(failed).status_code, 202)
        self.drain()
        self.assertEqual(self.a.delete(f"/api/v1/photos/{failed}").status_code, 204)
        self.assertEqual(self.app.state.repo.get_project(self.A, pid).map_tries_deleted, 0)   # as before the delete


class SupabaseGraceKeptOnDelete(TestGraceKeptOnDelete):
    SUPABASE = True

    def test_counter_is_in_the_projects_row(self):
        self.make(caps=(1, 10.0, 200.0), est=0.5, max_photos_per_project=2)
        pid = self.project()
        a = self.upload(pid)
        self.auto_map(a)
        self.drain()
        self.assertEqual(self.a.delete(f"/api/v1/photos/{a}").status_code, 204)
        row = next(r for r in self.fake.tables["projects"] if r["id"] == pid)
        self.assertEqual(row["map_tries_deleted"], 1)
        # T-035: the add and the row delete are one SQL function call (one transaction), filtered by the user; no
        # separate PATCH of the counter and no separate DELETE of the photo row any more
        calls = [p for (m, p, q) in self.fake.requests if m == "POST" and p == "/rest/v1/rpc/engine_delete_photo_keep_tries"]
        self.assertEqual(len(calls), 2)                  # QA F1: the check (changes nothing), then the real step
        self.assertEqual([x for f, x in self.fake.rpc_args if f == "engine_delete_photo_keep_tries"],
                         [{"p_user": self.A, "p_photo": a, "p_tries": 0, "p_check": True},
                          {"p_user": self.A, "p_photo": a, "p_tries": 1, "p_check": False}])
        self.assertFalse([1 for (m, p, q) in self.fake.requests if m == "PATCH" and p == "/rest/v1/projects"
                          and "map_tries_deleted" in q])
        self.assertFalse([1 for (m, p, q) in self.fake.requests if m == "DELETE" and p == "/rest/v1/photos"])
        self.assertFalse([r for r in self.fake.tables["photos"] if r["id"] == a])

    def test_column_missing_fails_closed(self):
        """Migration 20261221000001 not applied: the photo delete is refused (500), nothing is deleted from the rows."""
        self.make(caps=(1, 10.0, 200.0), est=0.5)
        pid = self.project()
        a = self.upload(pid)
        self.auto_map(a)
        self.drain()
        for r in self.fake.tables["projects"]:
            r.pop("map_tries_deleted", None)
        self.assertEqual(self.a.delete(f"/api/v1/photos/{a}").status_code, 500)
        self.assertEqual(self.a.get(f"/api/v1/photos/{a}").status_code, 200)


# ---------------------------------------------------------------- 12: non-UUID ids, docs, health, CORS
class TestNonUuidIds(OpsCase):
    BAD = ("nope", "1", "x' or '1'='1", "00000000-0000-0000-0000-00000000000g")

    def test_bad_ids_are_404_before_the_database(self):
        self.make()
        pid = self.project()
        for bad in self.BAD:
            calls = [
                ("GET", f"/api/v1/projects/{bad}", None), ("PATCH", f"/api/v1/projects/{bad}", {"closed": True}),
                ("DELETE", f"/api/v1/projects/{bad}", None), ("GET", f"/api/v1/photos/{bad}", None),
                ("DELETE", f"/api/v1/photos/{bad}", None), ("GET", f"/api/v1/photos/{bad}/image", None),
                ("GET", f"/api/v1/photos/{bad}/map", None), ("POST", f"/api/v1/photos/{bad}/elevation", None),
                ("GET", f"/api/v1/jobs/{bad}", None), ("GET", f"/api/v1/jobs/{bad}/image", None),
                ("POST", "/api/v1/jobs/auto-map", {"photo_id": bad, "request_id": rid()}),
                ("POST", "/api/v1/jobs/render", {"photo_id": bad, "request_id": rid(), "color": "#112233"}),
            ]
            before = len(self.fake.requests) if self.SUPABASE else 0
            for method, path, body in calls:
                r = self.a.request(method, path, json=body)
                self.assertEqual((r.status_code, r.json()["reason"]), (404, "NOT_FOUND"), (method, path))
            r = self.a.post(f"/api/v1/projects/{bad}/photos", content=jpeg(synthetic_kitchen()),
                            params={"request_id": rid()}, headers={"content-type": "image/jpeg"})
            self.assertEqual((r.status_code, r.json()["reason"]), (404, "NOT_FOUND"))
            if self.SUPABASE:                                   # the bad id never reached PostgREST
                sent = self.fake.requests[before:]
                self.assertFalse([q for (_, _, q) in sent if f"eq.{bad}" in q.values()], bad)
        self.assertEqual(self.a.get(f"/api/v1/projects/{pid.upper()}").status_code, 200)   # any UUID spelling


class SupabaseNonUuidIds(TestNonUuidIds):
    SUPABASE = True


class ProdApp(unittest.TestCase):
    def prod_app(self, **env):
        from tests.fake_supabase import FakeSupabase
        clock = lambda: __import__("datetime").datetime(2026, 12, 21, 10, tzinfo=timezone.utc)   # noqa: E731
        self.fake = FakeSupabase(InMemorySpendGuard(Limits(False, 5, 15.0, 200.0), timezone.utc), clock)
        self.app = create_app(Settings.from_env({**PROD, "CORS_ORIGINS": WEB, **env}),
                              supabase_transport=self.fake.transport(), clock=clock)
        self.addCleanup(self.app.state.runner.shutdown)
        return Client(self.app)

    def test_production_has_no_docs_and_no_env_name(self):
        c = self.prod_app()
        for path in ("/docs", "/redoc", "/openapi.json"):
            self.assertEqual(c.get(path).status_code, 404, path)
        h = c.get("/api/v1/health")
        self.assertEqual(h.status_code, 200)
        self.assertIsNone(h.json()["env"])
        self.assertNotIn(b"production", h.content)

    def test_other_envs_keep_docs_and_label(self):
        app = create_app(Settings(env="test", app_tz="UTC", default_user_tz="UTC"))
        self.addCleanup(app.state.runner.shutdown)
        c = Client(app)
        self.assertEqual(c.get("/openapi.json").status_code, 200)
        self.assertEqual(c.get("/api/v1/health").json()["env"], "test")

    def test_cors_origins_checked_in_production(self):
        base = Settings.from_env(PROD)
        for bad in ((), ("*",), ("https://*.example.test",), ("http://app.example.test",),
                    ("https://app.example.test/path",), (WEB, "*")):
            base.cors_origins = bad
            with self.assertRaises(ConfigError) as e:
                create_app(base)
            self.assertIn("CORS_ORIGINS", str(e.exception))
            self.assertNotIn("example", str(e.exception))                  # names the variable, never the value
        st = Settings.from_env(STAGING)
        st.cors_origins = ("*",)
        with self.assertRaises(ConfigError):
            create_app(st)
        st.cors_origins = ()                                                  # staging: none set is fine
        create_app(st).state.runner.shutdown()
        c = self.prod_app()
        r = c.request("GET", "/api/v1/health", headers={"Origin": WEB})
        self.assertEqual(r.headers.get("access-control-allow-origin"), WEB)
        r = c.request("GET", "/api/v1/health", headers={"Origin": "https://evil.example.test"})
        self.assertIsNone(r.headers.get("access-control-allow-origin"))


# ---------------------------------------------------------------- 11: automatic maps stay off
class TestAutoMapStaysOff(unittest.TestCase):
    ENVS = {"development": DEV, "test": TEST, "staging": STAGING, "production": PROD}

    def test_off_by_default_in_every_env(self):
        for name, env in self.ENVS.items():
            s = Settings.from_env(env)
            self.assertEqual((s.env, s.auto_map_provider), (name, "off"))
            self.assertFalse(__import__("cloud.providers", fromlist=["x"]).make_map_provider(s.auto_map_provider, s).ready)

    def test_preconditions_not_built(self):
        """Blur (D-184) and the consent check are not built: both flags are false in code (flip only with them)."""
        self.assertEqual(C.AUTO_MAP_PRECONDITIONS, {"blur": False, "consent_check": False})

    def test_agent_refused_on_real_data_until_blur_and_consent(self):
        for name in ("staging", "production"):
            with self.assertRaises(ConfigError) as e:
                Settings.from_env({**self.ENVS[name], "AUTO_MAP_PROVIDER": "agent"})
            self.assertIn("AUTO_MAP_PROVIDER=agent", str(e.exception))
            self.assertIn("blur", str(e.exception))
            self.assertIn("consent_check", str(e.exception))
            with self.assertRaises(ConfigError):                               # settings built in code too
                create_app(Settings(env=name, auth_mode="supabase", supabase_url="https://x.supabase.test",
                                    supabase_jwt_secret="s", auto_map_provider="agent", app_tz="UTC",
                                    default_user_tz="UTC", cors_origins=(WEB,)))
        for name in ("development", "test"):                                   # owner-approved paid dev runs (D-93)
            self.assertEqual(Settings.from_env({**self.ENVS[name], "AUTO_MAP_PROVIDER": "agent"}).auto_map_provider,
                             "agent")

    def test_refusal_needs_both(self):
        old = dict(C.AUTO_MAP_PRECONDITIONS)
        try:
            for blur, consent in ((True, False), (False, True)):
                C.AUTO_MAP_PRECONDITIONS.update(blur=blur, consent_check=consent)
                with self.assertRaises(ConfigError):
                    Settings.from_env({**PROD, "AUTO_MAP_PROVIDER": "agent"})
            C.AUTO_MAP_PRECONDITIONS.update(blur=True, consent_check=True)
            self.assertEqual(Settings.from_env({**PROD, "AUTO_MAP_PROVIDER": "agent"}).auto_map_provider, "agent")
        finally:
            C.AUTO_MAP_PRECONDITIONS.clear()
            C.AUTO_MAP_PRECONDITIONS.update(old)


# ---------------------------------------------------------------- 7: maintenance in the engine
class TestMaintenanceSettings(unittest.TestCase):
    def test_defaults_and_limits(self):
        self.assertEqual(Settings.from_env(TEST).maintenance_interval_s, 0)          # off in tests
        for env in (DEV, STAGING, PROD):
            self.assertEqual(Settings.from_env(env).maintenance_interval_s, C.DEFAULT_MAINTENANCE_INTERVAL_S)
        self.assertEqual(Settings.from_env({**TEST, "MAINTENANCE_INTERVAL_S": "120"}).maintenance_interval_s, 120)
        for bad in ("30", "-1", "x"):
            with self.assertRaises(ConfigError) as e:
                Settings.from_env({**TEST, "MAINTENANCE_INTERVAL_S": bad})
            self.assertIn("MAINTENANCE_INTERVAL_S", str(e.exception))
        with self.assertRaises(ConfigError):
            Settings.from_env({**PROD, "MAINTENANCE_INTERVAL_S": "0"})
        self.assertEqual(Settings.from_env({**DEV, "MAINTENANCE_INTERVAL_S": "0"}).maintenance_interval_s, 0)

    def test_started_with_the_app_only_when_on(self):
        async def life(app):
            async with app.router.lifespan_context(app):
                return app.state.maintenance._thread is not None
        off = create_app(Settings(env="test", app_tz="UTC", default_user_tz="UTC"))
        on = create_app(Settings(env="test", app_tz="UTC", default_user_tz="UTC", maintenance_interval_s=3600))
        try:
            self.assertFalse(asyncio.run(life(off)))
            self.assertTrue(asyncio.run(life(on)))
            self.assertIsNone(on.state.maintenance._thread)                        # stopped at shutdown
        finally:
            off.state.runner.shutdown()
            on.state.runner.shutdown()


class TestMaintenance(OpsCase):
    def restart(self, hours=2):
        """A new engine process on the same database / files / ledger, `hours` later."""
        self.clock.t += timedelta(hours=hours)
        st = self.app.state
        new = create_app(Settings(app_tz="+02:00", default_user_tz="+02:00", local_storage_dir=self.tmp,
                                  job_retries=2), repo=st.repo, storage=st.storage, spend=st.spend,
                         map_provider=self.provider, render_engine=self.renderer, clock=self.clock, sleep=lambda s: None)
        self.addCleanup(new.state.runner.shutdown)
        return new

    def stuck(self, kind, status, photo_id, created, attempts=0, reserve=False, params=None):
        j = Job(new_id(), self.A, kind, rid(), f"fp-{new_id()}", photo_id, dict(params or {}), status=status,
                attempts=attempts, created_at=created, started_at=created if status == "running" else None)
        if reserve:
            j.params["est_usd"] = 0.5
            j.ledger_id = self.app.state.spend.reserve(user_id=self.A, job_id=j.id, request_id=j.request_id,
                                                       service="fake", kind="map", est_usd=0.5,
                                                       user_tz=timezone(timedelta(hours=2)), now=created).ledger_id
        self.app.state.repo.add_job_or_existing(j)
        return j

    def ledger(self, lid):
        return next(r for r in self.guard.rows() if r.id == lid)

    def test_lost_jobs_after_a_restart(self):
        self.make(est=0.5)
        ph, _ = self.mapped_photo()
        pid, t0 = ph["photo_id"], self.clock.t
        render = self.stuck("render", "queued", pid, t0, params={"color": "#112233"})
        tired = self.stuck("render", "running", pid, t0, attempts=3, params={"color": "#112233"})
        paid_running = self.stuck("auto_map", "running", pid, t0, attempts=1, reserve=True)
        paid_queued = self.stuck("auto_map", "queued", pid, t0, reserve=True)
        recent = self.stuck("render", "queued", pid, t0 + timedelta(hours=1, minutes=55), params={"color": "#112233"})
        new = self.restart(hours=2)
        rep = new.state.maintenance.run_once()
        new.state.runner.drain(10)
        self.assertEqual(rep.requeued, [render.id])
        self.assertEqual(sorted(rep.failed), sorted([tired.id, paid_running.id, paid_queued.id]))
        get = lambda j: self.a.get(f"/api/v1/jobs/{j.id}").json()             # noqa: E731
        self.assertEqual(get(render)["status"], "done")                       # requeued render ran on the new engine
        self.assertEqual((get(tired)["status"], get(tired)["error"]["reason"]), ("failed", "JOB_FAILED"))
        for j in (paid_running, paid_queued):
            self.assertEqual((get(j)["status"], get(j)["error"]["reason"]), ("failed", "ENGINE_DOWN"))
        self.assertEqual(get(recent)["status"], "queued")                     # may still be alive elsewhere
        # never retried: the provider was called once (the first, real map); ledger fail-closed for the running one
        self.assertEqual(self.provider.calls, 1)
        self.assertEqual((self.ledger(paid_running.ledger_id).status, self.ledger(paid_running.ledger_id).actual_usd),
                         ("failed", 0.5))
        self.assertEqual((self.ledger(paid_queued.ledger_id).status, self.ledger(paid_queued.ledger_id).actual_usd),
                         ("failed", 0.0))
        # the next tick takes nothing twice; later the recent one is lost too
        again = new.state.maintenance.run_once()
        self.assertEqual((again.requeued, again.failed), ([], []))
        self.clock.t += timedelta(hours=1)
        later = new.state.maintenance.run_once()
        new.state.runner.drain(10)
        self.assertEqual(later.requeued, [recent.id])
        self.assertEqual(get(recent)["status"], "done")

    def test_requeue_respects_the_queue_cap(self):
        """Join t033-limits + t033-ops: a lost render is requeued through runner.submit (so it counts in open_jobs)
        and waits while USER_OPEN_JOBS or JOB_QUEUE_MAX is reached, untouched, until a later tick."""
        self.make()
        ph, _ = self.mapped_photo()
        render = self.stuck("render", "queued", ph["photo_id"], self.clock.t, params={"color": "#112233"})
        new = self.restart(hours=2)
        m, runner, s = new.state.maintenance, new.state.runner, new.state.maintenance.s
        real = runner.open_jobs
        get = lambda: self.a.get(f"/api/v1/jobs/{render.id}").json()          # noqa: E731
        for full in (lambda user_id=None: s.user_open_jobs if user_id else 0,          # this user is full
                     lambda user_id=None: 0 if user_id else s.job_queue_max):          # the engine is full
            runner.open_jobs = full
            rep = m.run_once()
            self.assertEqual((rep.requeued, rep.deferred, rep.failed), ([], [render.id], []))
            self.assertEqual((get()["status"], get()["attempts"]), ("queued", 0))     # left as it was
        runner.open_jobs = real
        rep = m.run_once()
        self.assertEqual((rep.requeued, rep.deferred), ([render.id], []))
        runner.drain(10)
        self.assertEqual(get()["status"], "done")
        self.assertEqual(runner.open_jobs(self.A), 0)                          # counted while open, released after

    def test_own_jobs_are_never_touched(self):
        self.make()
        ph, _ = self.mapped_photo()
        new = self.restart(hours=0)
        own = Job(new_id(), self.A, "render", rid(), "fp", ph["photo_id"], {"color": "#112233"}, status="queued",
                  created_at=self.clock.t)
        new.state.repo.add_job_or_existing(own)
        self.clock.t += timedelta(days=1)
        rep = new.state.maintenance.run_once()
        self.assertEqual((rep.requeued, rep.failed), ([], []))

    def test_stale_reservations_expire(self):
        self.make(est=0.5)
        lid = self.guard.reserve(user_id=self.A, job_id=new_id(), request_id=rid(), service="fake", kind="map",
                                 est_usd=0.5, user_tz=timezone.utc, now=self.clock.t).ledger_id
        rep = self.app.state.maintenance.run_once()
        self.assertEqual((rep.expired, self.ledger(lid).status), (0, "reserved"))      # 1 h not yet over
        self.clock.t += timedelta(hours=2)
        rep = self.app.state.maintenance.run_once()
        self.assertEqual((rep.expired, self.ledger(lid).status, self.ledger(lid).actual_usd), (1, "failed", 0.5))
        self.assertEqual(rep.errors, [])

    def test_retention_runs_in_the_engine(self):
        self.make()
        ph = self.photo()
        pid = ph["project_id"]
        self.assertEqual(self.a.request("PATCH", f"/api/v1/projects/{pid}", json={"closed": True}).status_code, 200)
        self.clock.t += timedelta(days=91)
        rep = self.app.state.maintenance.run_once()
        self.assertEqual(rep.retention.purged, [pid])
        self.assertIsNotNone(self.a.get(f"/api/v1/projects/{pid}").json()["photos_deleted_at"])
        self.assertEqual(self.a.get(f"/api/v1/photos/{ph['photo_id']}/image").status_code, 404)
        self.assertEqual(self.app.state.maintenance.run_once().retention.purged, [])     # idempotent

    def test_one_run_at_a_time_and_steps_independent(self):
        self.make()
        m = self.app.state.maintenance
        m._lock.acquire()
        try:
            self.assertIsNone(m.run_once())                                    # a tick during a run is skipped
        finally:
            m._lock.release()
        orig = m.repo.open_jobs_created_before
        m.repo.open_jobs_created_before = lambda before: (_ for _ in ()).throw(ConnectionError("db down"))
        try:
            with self.assertLogs("ruler.engine.maintenance", "INFO") as logs:
                rep = m.run_once()
        finally:
            m.repo.open_jobs_created_before = orig
        self.assertEqual(rep.errors, ["jobs"])
        self.assertIsNotNone(rep.expired)                                      # the other steps still ran
        self.assertIsNotNone(rep.retention)
        text = "\n".join(logs.output)
        self.assertIn("ConnectionError", text)
        self.assertNotIn("db down", text)                                      # type only, never the message


class SupabaseMaintenance(TestMaintenance):
    SUPABASE = True

    def test_expire_goes_through_the_engine_function(self):
        self.make()
        self.app.state.maintenance.run_once()
        self.assertIn(("POST", "/rest/v1/rpc/engine_expire_stale"), [(m, p) for (m, p, _) in self.fake.requests])


# ---------------------------------------------------------------- server QA 8: render landing mid-delete
class TestDeleteMeSweepsLateRender(OpsCase):
    def test_render_written_during_delete_is_removed(self):
        self.make()
        ph, _ = self.mapped_photo()
        st = self.app.state.storage
        late = render_path(ph["project_id"], ph["photo_id"], str(uuid.uuid4()))
        orig, calls = st.delete_owner, []

        def racing(owner):                     # a render job's file lands right after the first sweep
            n = orig(owner)
            if not calls:
                calls.append(owner)
                st.put("renders", owner, late, b"late render")
            return n
        st.delete_owner = racing
        self.assertEqual(self.a.delete("/api/v1/me").status_code, 204)
        self.assertEqual(calls, [self.A])
        self.assertIsNone(st.get("renders", self.A, late))


class SupabaseDeleteMeSweepsLateRender(TestDeleteMeSweepsLateRender):
    SUPABASE = True


if __name__ == "__main__":
    unittest.main()
