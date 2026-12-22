"""Unit tests for the cloud engine's spend guard, messages, settings, login check and OpenAPI file ($0)."""
import json
import os
import re
import subprocess
import sys
import threading
import unittest
import uuid
from datetime import datetime, timedelta, timezone

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SERVER)

from cloud.auth import FakeVerifier, SupabaseHS256Verifier, make_hs256_token  # noqa: E402
from cloud.api import create_app  # noqa: E402
from cloud.config import ConfigError, Settings  # noqa: E402
from cloud.errors import LANGS, NO_TIME, REASONS, ApiError, _MESSAGES, pick_lang  # noqa: E402
from cloud.spend import InMemorySpendGuard, Limits, next_midnight  # noqa: E402

IL = timezone(timedelta(hours=2))
T0 = datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc)          # 22:00 in +02:00, the last day of the month


def guard(maps=20, daily=10.0, monthly=200.0, kill=False):
    return InMemorySpendGuard(Limits(kill, maps, daily, monthly), IL)


def reserve(g, user="u1", req=None, est=1.0, now=T0, tz=IL, kind="map"):
    return g.reserve(user_id=user, job_id="j", request_id=req or str(uuid.uuid4()), service="fake", kind=kind,
                     est_usd=est, user_tz=tz, now=now)


class TestSpendGuard(unittest.TestCase):
    def test_order_kill_user_daily_monthly(self):
        g = guard(maps=1, daily=1.5, monthly=2.0, kill=True)
        with self.assertRaises(ApiError) as e:
            reserve(g)
        self.assertEqual(e.exception.reason, "KILL")
        g.limits.kill_switch = False
        reserve(g)
        with self.assertRaises(ApiError) as e:
            reserve(g)
        self.assertEqual(e.exception.reason, "USER_DAILY")
        with self.assertRaises(ApiError) as e:
            reserve(g, user="u2")
        self.assertEqual((e.exception.reason, e.exception.resets_at.isoformat()), ("APP_DAILY", "2027-01-01T00:00:00+02:00"))

    def test_user_quota_resets_at_their_midnight(self):
        g = guard(maps=1)
        tokyo = timezone(timedelta(hours=9))                     # 05:00 on Jan 1st there
        reserve(g, tz=tokyo)
        with self.assertRaises(ApiError) as e:
            reserve(g, tz=tokyo)
        self.assertEqual(e.exception.resets_at, datetime(2027, 1, 2, tzinfo=tokyo))
        self.assertEqual(next_midnight(T0, IL), datetime(2027, 1, 1, tzinfo=IL))

    def test_same_request_id_one_reservation(self):
        g = guard()
        r1 = reserve(g, req="same")
        r2 = reserve(g, req="same")
        self.assertEqual((r1.ledger_id, r2.repeated, len(g.rows())), (r2.ledger_id, True, 1))

    def test_request_id_never_covers_a_second_paid_call(self):            # T-030 billing B1
        g = guard()
        r1 = g.reserve(user_id="u1", job_id="j1", request_id="same", service="fake", kind="map", est_usd=1.0,
                       user_tz=IL, now=T0)
        # a different job (the first was deleted with its photo) – even while the first row is still open
        with self.assertRaises(ApiError) as e:
            g.reserve(user_id="u1", job_id="j2", request_id="same", service="fake", kind="map", est_usd=1.0,
                      user_tz=IL, now=T0)
        self.assertEqual(e.exception.reason, "REQUEST_ID_REUSED")
        g.settle(r1.ledger_id, 1.0, True, T0)
        for job in ("j1", "j3"):                                            # settled: not even the same job again
            with self.assertRaises(ApiError) as e:
                g.reserve(user_id="u1", job_id=job, request_id="same", service="fake", kind="map", est_usd=1.0,
                          user_tz=IL, now=T0)
            self.assertEqual(e.exception.reason, "REQUEST_ID_REUSED")
        self.assertEqual(len(g.rows()), 1)
        reserve(g, user="u2", req="same")                                   # another user's id space is separate
        self.assertEqual(len(g.rows()), 2)

    def test_ceiling_is_the_stricter_limit(self):                         # T-030 billing B2 (env caps in Supabase mode)
        g = guard(maps=20, daily=10.0, monthly=200.0)
        tight = Limits(False, 1, None, None)
        g.reserve(user_id="u1", job_id="j", request_id="a", service="fake", kind="map", est_usd=1.0, user_tz=IL,
                  now=T0, ceiling=tight)
        with self.assertRaises(ApiError) as e:
            g.reserve(user_id="u1", job_id="j", request_id="b", service="fake", kind="map", est_usd=1.0, user_tz=IL,
                      now=T0, ceiling=tight)
        self.assertEqual(e.exception.reason, "USER_DAILY")
        self.assertEqual(g.status(user_id="u1", user_tz=IL, now=T0, ceiling=tight)["maps_per_day"], 1)
        with self.assertRaises(ApiError) as e:                              # a looser ceiling never raises the limit
            g.reserve(user_id="u2", job_id="j", request_id="c", service="fake", kind="map", est_usd=9.5, user_tz=IL,
                      now=T0, ceiling=Limits(False, 99, 999.0, 9999.0))
        self.assertEqual(e.exception.reason, "APP_DAILY")
        with self.assertRaises(ApiError) as e:                              # kill from the ceiling, before the repeat
            g.reserve(user_id="u1", job_id="j", request_id="a", service="fake", kind="map", est_usd=1.0, user_tz=IL,
                      now=T0, ceiling=Limits(True, None, None, None))
        self.assertEqual(e.exception.reason, "KILL")
        self.assertEqual(g.status(user_id=None, user_tz=IL, now=T0, ceiling=Limits(True, None, None, None))["paused"],
                         "KILL")

    def test_kill_switch_stops_a_repeated_request_id_too(self):          # T-006 finding 5
        g = guard()
        reserve(g, req="same")
        g.limits.kill_switch = True
        with self.assertRaises(ApiError) as e:
            reserve(g, req="same")
        self.assertEqual(e.exception.reason, "KILL")

    def test_time_zone_change_frees_no_quota(self):                       # T-006 finding 7
        g = guard(maps=1)
        plus5 = timezone(timedelta(hours=5))
        made = T0 - timedelta(hours=4)          # 16:00 UTC = 18:00 Dec 31 in +02:00 = 21:00 Dec 31 in +05:00
        reserve(g, tz=IL, now=made)
        # 20:00 UTC: still Dec 31 in +02:00, but already Jan 1 in +05:00 – switching zones must not free the map
        with self.assertRaises(ApiError) as e:
            reserve(g, tz=plus5)
        self.assertEqual((e.exception.reason, e.exception.resets_at), ("USER_DAILY", datetime(2027, 1, 1, tzinfo=IL)))
        st = g.status(user_id="u1", user_tz=plus5, now=T0)
        self.assertEqual((st["maps_left_today"], st["maps_reset_at"]), (0, "2027-01-01T00:00:00+02:00"))
        after = datetime(2027, 1, 1, tzinfo=IL) + timedelta(minutes=1)       # the original day is over: free again
        reserve(g, tz=plus5, now=after)
        # ... and moving to a zone where the new map is "yesterday" doesn't free it either
        minus10 = timezone(timedelta(hours=-10))                              # 12:01 Dec 31 there
        with self.assertRaises(ApiError):
            reserve(g, tz=minus10, now=after + timedelta(minutes=1))

    def test_same_zone_reset_unchanged(self):
        g = guard(maps=1)
        reserve(g, tz=IL)
        with self.assertRaises(ApiError) as e:
            reserve(g, tz=IL)
        self.assertEqual(e.exception.resets_at, datetime(2027, 1, 1, tzinfo=IL))

    def test_parallel_same_request_id(self):
        g = guard()
        out = []
        ts = [threading.Thread(target=lambda: out.append(reserve(g, req="dup").ledger_id)) for _ in range(30)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual((len(set(out)), len(g.rows())), (1, 1))

    def test_parallel_reserves_never_pass_the_cap(self):
        g = guard(maps=1000, daily=10.0)
        ok, no = [], []

        def go(i):
            try:
                ok.append(reserve(g, user=f"u{i}", est=0.3))
            except ApiError as e:
                no.append(e.reason)
        ts = [threading.Thread(target=go, args=(i,)) for i in range(50)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(ok), 33)                            # 33 × 0.30 = 9.90 ≤ 10 < 34 × 0.30
        self.assertTrue(all(r == "APP_DAILY" for r in no))
        self.assertLessEqual(sum(r.est_usd for r in g.rows()), 10.0)

    def test_settle_uses_real_cost_and_failed_does_not_count_for_user(self):
        g = guard(maps=1)
        r = reserve(g, est=1.0)
        g.settle(r.ledger_id, 0.2, False, T0)
        self.assertEqual(g.status(user_id="u1", user_tz=IL, now=T0)["maps_left_today"], 1)
        reserve(g)                                               # failed call: quota not used up

    def test_alerts_each_100_and_monthly_cap(self):
        g = guard(maps=1000, daily=1000, monthly=200)
        for i in range(4):                                       # 4 × 45 = 180: crosses $100 once
            r = reserve(g, user=f"u{i}", est=45.0)
            g.settle(r.ledger_id, 45.0, True, T0)
        self.assertEqual([(a["level"], a["amount_usd"]) for a in g.alerts], [("usage_100", 100.0)])
        r = reserve(g, user="x", est=0.0)
        g.settle(r.ledger_id, 30.0, True, T0)                    # real cost above the estimate: 210 crosses $200 + cap
        self.assertEqual([a["level"] for a in g.alerts], ["usage_100", "usage_100", "monthly_cap"])
        with self.assertRaises(ApiError) as e:
            reserve(g, user="y", est=0.01)
        self.assertEqual(e.exception.reason, "APP_MONTHLY")

    def test_stale_reservation_stays_counted(self):
        g = guard(daily=1.0)
        reserve(g, est=1.0)
        self.assertEqual(g.expire_stale(T0 + timedelta(hours=2)), 1)
        self.assertEqual((g.rows()[0].status, g.rows()[0].actual_usd), ("failed", 1.0))
        with self.assertRaises(ApiError) as e:
            reserve(g, user="u2", est=0.5, now=T0 + timedelta(minutes=30))
        self.assertEqual(e.exception.reason, "APP_DAILY")

    def test_status_banner(self):
        g = guard(daily=1.0)
        r = reserve(g, est=1.0)
        g.settle(r.ledger_id, 1.0, True, T0)
        st = g.status(user_id=None, user_tz=IL, now=T0)
        self.assertEqual((st["paused"], st["paused_until"]), ("APP_DAILY", "2027-01-01T00:00:00+02:00"))


class TestMessages(unittest.TestCase):
    def test_every_reason_has_he_and_en_with_same_placeholders(self):
        ph = lambda t: sorted(re.findall(r"\{(\w+)\}", t))
        for lang in LANGS:   # T-034: plus exactly the daily limits' texts without a time (errors.NO_TIME)
            self.assertEqual(set(_MESSAGES[lang]), set(REASONS) | set(NO_TIME.values()), lang)
        for r in (*REASONS, *NO_TIME.values()):
            self.assertEqual(ph(_MESSAGES["he"][r]), ph(_MESSAGES["en"][r]), r)
            self.assertTrue(_MESSAGES["he"][r].strip() and _MESSAGES["en"][r].strip())

    def test_no_bare_try_again_later(self):
        for lang in LANGS:
            for r, t in _MESSAGES[lang].items():
                self.assertNotRegex(t.lower(), r"^try again later\.?$", r)

    def test_language_pick(self):
        self.assertEqual(pick_lang(None), "he")
        self.assertEqual(pick_lang("en-US,en;q=0.9"), "en")
        self.assertEqual(pick_lang("fr, he;q=0.5"), "he")
        self.assertEqual(pick_lang("en", "he"), "he")


class TestSettings(unittest.TestCase):
    def test_production_refuses_fakes(self):
        env = {"RULER_ENV": "production", "AUTH_MODE": "fake", "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"}
        with self.assertRaises(ConfigError) as e:
            Settings.from_env(env)
        self.assertIn("AUTH_MODE", str(e.exception))

    def test_ruler_env_missing_or_empty_is_refused(self):           # T-027 audit fix 1: no default, fail closed
        for env in ({"APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"}, {"RULER_ENV": "", "APP_TZ": "UTC"},
                    {"RULER_ENV": "", "AUTH_MODE": "supabase", "SUPABASE_URL": "https://x.supabase.test"}):
            with self.assertRaises(ConfigError) as e:
                Settings.from_env(env)
            self.assertIn("RULER_ENV is not set", str(e.exception))

    def test_ruler_env_unknown_is_refused_without_echoing_it(self):
        for bad in ("prod", "Production", "dev", "local", "staging-2"):
            with self.assertRaises(ConfigError) as e:
                Settings.from_env({"RULER_ENV": bad, "AUTH_MODE": "fake"})
            self.assertIn("RULER_ENV must be one of", str(e.exception))
            self.assertNotIn(f"={bad}", str(e.exception))
        with self.assertRaises(ConfigError):                                # settings built in code: create_app checks
            create_app(Settings(env="prod", app_tz="UTC", default_user_tz="UTC"))

    def test_fake_login_only_in_development_or_test(self):
        for env in ("production", "staging"):
            with self.assertRaises(ConfigError) as e:
                Settings.from_env({"RULER_ENV": env, "AUTH_MODE": "fake", "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"})
            self.assertIn("AUTH_MODE=fake is not allowed", str(e.exception))
            with self.assertRaises(ConfigError):                            # create_app refuses it too
                create_app(Settings(env=env, auth_mode="fake", app_tz="UTC", default_user_tz="UTC"))
        for env in ("development", "test"):
            s = Settings.from_env({"RULER_ENV": env, "AUTH_MODE": "fake", "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"})
            self.assertEqual((s.env, s.auth_mode), (env, "fake"))
        s = Settings.from_env({"RULER_ENV": "development", "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"})
        self.assertEqual(s.auth_mode, "fake")                               # development's default stays the fake

    def test_engine_entry_point_refuses_to_start_without_ruler_env(self):
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
        r = subprocess.run([sys.executable, "-c", "import cloud_app"], cwd=SERVER, env={**env, "AUTH_MODE": "fake"},
                           capture_output=True, text=True, timeout=120)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("RULER_ENV is not set", r.stderr)

    def test_fake_login_never_with_a_supabase_adapter(self):
        base = {"RULER_ENV": "development", "AUTH_MODE": "fake", "SUPABASE_URL": "https://x.supabase.test",
                "SUPABASE_SECRET_KEY": "sb_secret_test_only", "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"}
        for mode in ("DATA_MODE", "SPEND_MODE", "STORAGE_MODE"):
            with self.assertRaises(ConfigError) as e:
                Settings.from_env({**base, mode: "supabase"})
            self.assertIn("AUTH_MODE=fake is not allowed with", str(e.exception))
            self.assertNotIn("sb_secret_test_only", str(e.exception))

    def test_supabase_auth_needs_secret_and_never_echoes_values(self):
        with self.assertRaises(ConfigError) as e:
            Settings.from_env({"RULER_ENV": "test", "AUTH_MODE": "supabase", "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"})
        self.assertIn("SUPABASE_JWT_SECRET", str(e.exception))
        with self.assertRaises(ConfigError) as e:                # HS256 checks the issuer: needs the URL too
            Settings.from_env({"RULER_ENV": "test", "AUTH_MODE": "supabase", "SUPABASE_JWT_SECRET": "abc-secret-value",
                               "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"})
        self.assertIn("SUPABASE_URL", str(e.exception))
        self.assertNotIn("abc-secret-value", str(e.exception))
        s = Settings.from_env({"RULER_ENV": "test", "AUTH_MODE": "supabase", "SUPABASE_JWT_SECRET": "abc-secret-value",
                               "SUPABASE_URL": "https://x.supabase.test", "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"})
        self.assertNotIn("abc-secret-value", repr(s))

    def test_defaults_are_d11(self):
        s = Settings.from_env({"RULER_ENV": "test", "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"})
        self.assertEqual((s.cap_daily_usd, s.cap_monthly_usd, s.cap_user_daily_maps), (30.0, 300.0, 1000))   # D-213: $30/$300, no per-user cap
        self.assertEqual((s.auto_map_provider, s.render_engine), ("off", "off"))

    def test_photos_per_project_default_is_8(self):                     # D-98: 5-8 photos per job (D-140)
        self.assertEqual(Settings().max_photos_per_project, 8)
        self.assertEqual(Settings.from_env({"RULER_ENV": "test", "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"}).max_photos_per_project, 8)
        self.assertEqual(Settings.from_env({"RULER_ENV": "test", "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC",
                                            "MAX_PHOTOS_PER_PROJECT": "5"}).max_photos_per_project, 5)

    def test_bad_numbers(self):
        with self.assertRaises(ConfigError):
            Settings.from_env({"RULER_ENV": "test", "CAP_DAILY_USD": "ten", "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"})


class TestLogin(unittest.TestCase):
    SECRET = "test-only-secret-not-a-real-key"
    SUB = str(uuid.UUID(int=7))
    ISS = "https://proj.supabase.test/auth/v1"

    def test_hs256(self):
        v = SupabaseHS256Verifier(self.SECRET, self.ISS, clock=lambda: 1000)
        tok = lambda secret=self.SECRET, sub=self.SUB, exp=2000, **kw: make_hs256_token(secret, sub, exp,
                                                                                       **{"iss": self.ISS, **kw})
        self.assertEqual(v.verify(tok()).user_id, self.SUB)
        cases = [(tok(exp=900), "AUTH_EXPIRED"),
                 (tok(secret="other-secret"), "AUTH_INVALID"),
                 (tok(aud="anon"), "AUTH_INVALID"),
                 (tok(sub="not-a-uuid"), "AUTH_INVALID"),
                 (tok(iss="https://other.supabase.test/auth/v1"), "AUTH_INVALID"),     # T-006 finding 8
                 (tok(iss=None), "AUTH_INVALID"),                                         # no issuer at all
                 ("a.b", "AUTH_INVALID"), ("x.y.z", "AUTH_INVALID")]
        for tok, reason in cases:
            with self.assertRaises(ApiError) as e:
                v.verify(tok)
            self.assertEqual(e.exception.reason, reason)

    def test_alg_none_refused(self):
        import base64
        enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
        tok = f"{enc({'alg': 'none'})}.{enc({'sub': self.SUB, 'exp': 9e9, 'aud': 'authenticated'})}."
        with self.assertRaises(ApiError):
            SupabaseHS256Verifier(self.SECRET, self.ISS).verify(tok)

    def test_fake(self):
        self.assertEqual(FakeVerifier().verify(f"fake:{self.SUB}").user_id, self.SUB)
        with self.assertRaises(ApiError):
            FakeVerifier().verify("fake:nope")


class TestOpenApiFile(unittest.TestCase):
    def test_committed_file_matches_the_engine(self):
        r = subprocess.run([sys.executable, os.path.join(SERVER, "scripts", "export_openapi.py"), "--check"],
                           cwd=SERVER, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
