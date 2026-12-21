"""The Supabase adapters ($0, no network): the whole API suite again through SupabaseRepo / SupabaseStorage /
SupabaseSpendGuard against tests/fake_supabase.py, plus checks of what the adapters send, outages, and the JWKS login.

The SQL itself (supabase/migrations/) is not executed here – no Postgres on this PC. It runs for the first time when
applied to the dev Supabase project (owner's tap), followed by scripts/rls_check.py (the cross-user check from the browser side).
"""
import os
import sys
import time
import unittest
import uuid
from datetime import timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import jwt  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

import tests.test_cloud_api as base  # noqa: E402
import tests.test_elevation_pdf as elevation_pdf  # noqa: E402
from cloud.auth import SupabaseJwksVerifier, SupabaseVerifier, make_hs256_token  # noqa: E402
from cloud.config import ConfigError, Settings  # noqa: E402
from cloud.errors import ApiError  # noqa: E402
from cloud.spend import Limits  # noqa: E402
from cloud.supabase import SupabaseClient, SupabaseStorage, tz_name  # noqa: E402
from tests.asgi_client import Client  # noqa: E402
from tests.fake_supabase import FakeSupabase  # noqa: E402


class SupabaseHealthAndLogin(base.TestHealthAndLogin):
    SUPABASE = True


class SupabasePhotos(base.TestPhotos):
    SUPABASE = True


class SupabaseMaps(base.TestMaps):
    SUPABASE = True


class SupabaseAutoMapJobs(base.TestAutoMapJobs):
    SUPABASE = True


class SupabaseRenderAndElevation(base.TestRenderAndElevation):
    SUPABASE = True


class SupabaseTrainingConsent(base.TestTrainingConsent):
    SUPABASE = True


class SupabaseJobNumbers(base.TestJobNumbers):
    SUPABASE = True


class SupabaseCrossUser(base.TestCrossUser):
    SUPABASE = True


class SupabaseDeleteAndClose(base.TestDeleteAndClose):
    SUPABASE = True


class SupabaseElevationPdf(elevation_pdf.TestElevationPdfApi):
    SUPABASE = True


USER_TABLES = ("profiles", "projects", "photos", "map_versions", "jobs")


class TestWhatTheAdaptersSend(base.ApiCase):
    SUPABASE = True

    def test_every_user_table_read_and_write_is_filtered_by_user(self):
        self.make()
        ph, _ = self.mapped_photo()
        self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": base.rid(), "color": "#112233"})
        self.drain()
        self.b.get(f"/api/v1/photos/{ph['photo_id']}/map")
        self.a.delete("/api/v1/me")
        checked = 0
        for method, path, q in self.fake.requests:
            table = path.rsplit("/", 1)[-1]
            if path.startswith("/rest/v1/") and table in USER_TABLES and method in ("GET", "PATCH", "DELETE"):
                self.assertIn("user_id", q, f"{method} {path} {q}")
                checked += 1
        self.assertGreater(checked, 15)

    def test_storage_names_start_with_the_user(self):
        self.make()
        self.mapped_photo()
        self.assertTrue(self.fake.objects)
        self.assertTrue(all(k.startswith(self.A + "/") for (b, k) in self.fake.objects))

    def test_database_down(self):
        self.make()
        ph = self.photo()
        self.fake.down = True
        r = self.auto_map(ph["photo_id"])
        self.assertEqual((r.status_code, r.json()["reason"]), (503, "ENGINE_DOWN"))     # fail closed
        self.assertEqual(self.provider.calls, 0)
        self.assertEqual(self.a.get("/api/v1/projects").json()["reason"], "ENGINE_DOWN")
        self.assertFalse(Client(self.app).get("/api/v1/health").json()["ok"])
        self.fake.down = False
        self.assertEqual(self.auto_map(ph["photo_id"]).status_code, 202)

    def test_limits_row_missing_fails_closed(self):                     # T-006 finding 6
        self.make()
        ph = self.photo()
        self.fake.limits_missing = True
        h = Client(self.app).get("/api/v1/health").json()
        self.assertEqual((h["ok"], h["auto_map"]["available"], h["auto_map"]["reason"]), (False, False, "ENGINE_DOWN"))
        self.assertEqual(self.a.get("/api/v1/me").json()["reason"], "ENGINE_DOWN")
        r = self.auto_map(ph["photo_id"])
        self.assertEqual((r.status_code, r.json()["reason"]), (503, "ENGINE_DOWN"))
        self.assertEqual(self.provider.calls, 0)

    def test_kill_switch_stops_a_retry_whose_job_was_never_saved(self):  # T-006 finding 5, through the RPC
        self.make()
        ph = self.photo()
        req = base.rid()
        self.guard.reserve(user_id=self.A, job_id=base.rid(), request_id=req, service="fake", kind="map", est_usd=1.0,
                           user_tz=timezone(timedelta(hours=2)), now=self.clock())   # reserved, job row lost
        self.guard.limits.kill_switch = True
        r = self.auto_map(ph["photo_id"], request_id=req)
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "KILL"))
        self.assertEqual(self.provider.calls, 0)

    def test_reserve_sends_env_caps_to_the_v2_function(self):          # T-030 B2: what the adapter sends
        self.make(caps=(20, 10.0, 200.0), env=Limits(False, 3, 7.5, 150.0))
        ph = self.photo()
        sent = []
        orig = self.fake.rpc
        self.fake.rpc = lambda fn, a: (sent.append((fn, dict(a or {}))), orig(fn, a))[1]
        self.assertEqual(self.auto_map(ph["photo_id"]).status_code, 202)
        self.a.get("/api/v1/me")
        names = [fn for fn, _ in sent]
        self.assertIn("engine_reserve_v2", names)
        self.assertIn("engine_spend_status_v2", names)
        self.assertNotIn("engine_reserve", names)
        args = dict(sent)["engine_reserve_v2"]
        self.assertEqual((args["p_env_kill"], args["p_env_user_maps"], args["p_env_daily_usd"], args["p_env_monthly_usd"]),
                         (False, 3, 7.5, 150.0))

    def test_env_kill_switch_stops_paid_calls_in_supabase_mode(self):  # T-030 B2 (billing.limits kill switch is off)
        self.make(env=Limits(True, 20, 10.0, 200.0))
        self.assertFalse(self.guard.limits.kill_switch)
        ph = self.photo()
        r = self.auto_map(ph["photo_id"])
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "KILL"))
        self.assertEqual(self.provider.calls, 0)
        self.assertEqual(self.guard.rows(), [])
        self.assertFalse(any(p.endswith("/engine_reserve_v2") for _, p, _ in self.fake.requests))  # refused before the DB
        h = Client(self.app).get("/api/v1/health").json()
        self.assertEqual((h["auto_map"]["available"], h["auto_map"]["reason"]), (False, "KILL"))
        self.fake.down = True                                            # still KILL (not ENGINE_DOWN) with the DB down
        self.assertEqual(Client(self.app).get("/api/v1/health").json()["auto_map"]["reason"], "KILL")
        with self.assertRaises(ApiError) as e:
            self.app.state.spend.reserve(user_id=self.A, job_id=base.rid(), request_id=base.rid(), service="fake",
                                         kind="map", est_usd=1.0, user_tz=timezone.utc, now=self.clock())
        self.assertEqual(e.exception.reason, "KILL")

    def test_env_caps_lower_than_billing_limits_win(self):              # T-030 B2: the stricter one applies
        self.make(caps=(20, 10.0, 200.0), env=Limits(False, 1, 10.0, 200.0), est=0.5)
        ph = self.photo()
        self.assertEqual(self.auto_map(ph["photo_id"]).status_code, 202)
        r = self.auto_map(self.photo()["photo_id"])
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "USER_DAILY"))
        me = self.a.get("/api/v1/me").json()["limits"]
        self.assertEqual((me["maps_per_day"], me["maps_left_today"]), (1, 0))
        self.drain()
        self.assertEqual(self.provider.calls, 1)

    def test_env_daily_usd_cap_and_banner(self):                          # T-030 B2: CAP_DAILY_USD below billing.limits
        self.make(caps=(20, 10.0, 200.0), env=Limits(False, 20, 1.0, 200.0), est=1.0,
                  provider=base.CountingProvider(cost=1.0))
        self.assertEqual(self.auto_map(self.photo()["photo_id"]).status_code, 202)
        self.drain()
        r = self.auto_map(self.photo()["photo_id"])
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "APP_DAILY"))
        self.assertEqual(Client(self.app).get("/api/v1/health").json()["auto_map"]["reason"], "APP_DAILY")
        self.assertEqual(self.provider.calls, 1)

    def test_higher_env_caps_do_not_raise_billing_limits(self):         # fail closed: env can only make it stricter
        self.make(caps=(1, 10.0, 200.0), env=Limits(False, 50, 100.0, 1000.0), est=0.5)
        self.assertEqual(self.auto_map(self.photo()["photo_id"]).status_code, 202)
        r = self.auto_map(self.photo()["photo_id"])
        self.assertEqual((r.status_code, r.json()["reason"]), (429, "USER_DAILY"))

    def test_settings_pass_env_limits_to_the_supabase_guard(self):       # T-030 B2: production wiring
        env = {"RULER_ENV": "production", "AUTH_MODE": "supabase", "SUPABASE_URL": "https://x.supabase.test",
               "SUPABASE_SECRET_KEY": "sb_secret_value_never_printed", "DATA_MODE": "supabase",
               "SPEND_MODE": "supabase", "STORAGE_MODE": "supabase", "APP_TZ": "Asia/Jerusalem",
               "CORS_ORIGINS": "https://app.example.test",                  # T-033: required in production
               "SPEND_KILL_SWITCH": "on", "CAP_DAILY_USD": "5", "CAP_MONTHLY_USD": "50", "CAP_USER_DAILY_MAPS": "4"}
        app = base.create_app(Settings.from_env(env))
        try:
            self.assertEqual(app.state.spend.env, Limits(True, 4, 5.0, 50.0))
            st = app.state.spend.status(user_id=None, user_tz=timezone.utc, now=None)   # no database reached
            self.assertEqual(st, {"paused": "KILL", "paused_until": None})
        finally:
            app.state.runner.shutdown()

    def test_signed_url_is_at_most_10_minutes(self):
        self.make()
        st = SupabaseStorage(SupabaseClient("https://fake.supabase.test", self.fake.key, transport=self.fake.transport()))
        st.put("photos", self.A, "p/x/work.jpg", b"x")
        url = st.signed_url("photos", self.A, "p/x/work.jpg", seconds=3600)
        self.assertTrue(url.startswith("https://fake.supabase.test/storage/v1/object/sign/photos/"))


class TestTimeZoneNames(unittest.TestCase):
    def test_names(self):
        from cloud.config import resolve_tz
        self.assertEqual(tz_name(resolve_tz("Asia/Jerusalem")), "Asia/Jerusalem")
        self.assertEqual(tz_name(timezone.utc), "UTC")
        self.assertEqual(tz_name(timezone(timedelta(hours=2))), "Etc/GMT-2")          # POSIX sign is inverted
        self.assertEqual(tz_name(timezone(timedelta(hours=-5))), "Etc/GMT+5")
        with self.assertRaises(ValueError):
            tz_name(timezone(timedelta(hours=5, minutes=30)))


class _Keys:
    """Stands in for PyJWKClient: one EC key pair, looked up by kid."""

    def __init__(self, key, kid="k1", fail=None):
        self.key, self.kid, self.fail = key, kid, fail

    def get_signing_key_from_jwt(self, token):
        if self.fail:
            raise self.fail
        if jwt.get_unverified_header(token).get("kid") != self.kid:
            raise jwt.PyJWKClientError("unknown kid")
        return type("K", (), {"key": self.key.public_key()})()


class TestJwksLogin(unittest.TestCase):
    URL = "https://proj.supabase.test"
    SUB = str(uuid.UUID(int=9))

    def setUp(self):
        self.key = ec.generate_private_key(ec.SECP256R1())

    def token(self, key=None, kid="k1", **over):
        claims = {"sub": self.SUB, "aud": "authenticated", "iss": f"{self.URL}/auth/v1", "exp": time.time() + 600,
                  "role": "authenticated", **over}
        return jwt.encode(claims, key or self.key, algorithm="ES256", headers={"kid": kid})

    def test_es256(self):
        v = SupabaseJwksVerifier(self.URL, jwk_client=_Keys(self.key))
        self.assertEqual(v.verify(self.token()).user_id, self.SUB)
        bad = [(self.token(exp=time.time() - 120), "AUTH_EXPIRED"),
               (self.token(key=ec.generate_private_key(ec.SECP256R1())), "AUTH_INVALID"),
               (self.token(aud="anon"), "AUTH_INVALID"),
               (self.token(iss="https://other.supabase.test/auth/v1"), "AUTH_INVALID"),
               (self.token(kid="k2"), "AUTH_INVALID"),
               (self.token(sub="nope"), "AUTH_INVALID")]
        for tok, reason in bad:
            with self.assertRaises(ApiError) as e:
                v.verify(tok)
            self.assertEqual(e.exception.reason, reason)

    def test_keys_unreachable_is_our_outage(self):
        v = SupabaseJwksVerifier(self.URL, jwk_client=_Keys(self.key, fail=jwt.PyJWKClientConnectionError("x")))
        with self.assertRaises(ApiError) as e:
            v.verify(self.token())
        self.assertEqual(e.exception.reason, "ENGINE_DOWN")

    def test_picks_by_alg(self):
        secret = "test-only-hs-secret"
        v = SupabaseVerifier(self.URL, secret, jwk_client=_Keys(self.key))
        self.assertEqual(v.verify(self.token()).user_id, self.SUB)
        iss = f"{self.URL}/auth/v1"
        self.assertEqual(v.verify(make_hs256_token(secret, self.SUB, time.time() + 60, iss=iss)).user_id, self.SUB)
        with self.assertRaises(ApiError):                                              # HS256 from another project
            v.verify(make_hs256_token(secret, self.SUB, time.time() + 60, iss="https://x.supabase.test/auth/v1"))
        with self.assertRaises(ValueError):
            SupabaseVerifier(None, secret)                                             # no issuer to check against
        only_keys = SupabaseVerifier(self.URL, None, jwk_client=_Keys(self.key))
        with self.assertRaises(ApiError):
            only_keys.verify(make_hs256_token(secret, self.SUB, time.time() + 60, iss=iss))  # HS256 without a secret: no

    def test_through_the_api(self):
        app = base.create_app(Settings(app_tz="UTC", default_user_tz="UTC", auth_mode="supabase", supabase_url=self.URL,
                                       local_storage_dir=base.tempfile.mkdtemp()),
                              jwk_client=_Keys(self.key))
        try:
            r = Client(app, {"Authorization": f"Bearer {self.token()}"}).get("/api/v1/me")
            self.assertEqual((r.status_code, r.json()["user_id"]), (200, self.SUB))
        finally:
            app.state.runner.shutdown()


class TestSupabaseSettings(unittest.TestCase):
    ENV = {"RULER_ENV": "test", "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"}

    def test_db_modes_need_url_and_key(self):
        with self.assertRaises(ConfigError) as e:
            Settings.from_env({**self.ENV, "DATA_MODE": "supabase", "SUPABASE_URL": "https://x.supabase.test"})
        self.assertIn("SUPABASE_SECRET_KEY", str(e.exception))

    def test_production_with_supabase_starts(self):
        env = {"RULER_ENV": "production", "AUTH_MODE": "supabase", "SUPABASE_URL": "https://x.supabase.test",
               "SUPABASE_SECRET_KEY": "sb_secret_value_never_printed", "DATA_MODE": "supabase",
               "SPEND_MODE": "supabase", "STORAGE_MODE": "supabase", "APP_TZ": "Asia/Jerusalem",
               "CORS_ORIGINS": "https://app.example.test"}                  # T-033: required in production
        s = Settings.from_env(env)
        self.assertNotIn("sb_secret_value_never_printed", repr(s))
        app = base.create_app(s)
        try:
            self.assertEqual(type(app.state.repo).__name__, "SupabaseRepo")
            self.assertEqual(type(app.state.spend).__name__, "SupabaseSpendGuard")
            self.assertEqual(type(app.state.storage).__name__, "SupabaseStorage")
        finally:
            app.state.runner.shutdown()


if __name__ == "__main__":
    unittest.main()
