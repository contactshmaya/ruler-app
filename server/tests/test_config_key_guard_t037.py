"""T-037 – the Supabase key and URL are checked before any client is made (incident 2026-12-22, deploy be528f1: a
garbled SUPABASE_SECRET_KEY with a '→' crashed start-up inside httpx with a traceback that never named the variable).

All $0, fake values only (no real key, no network). Errors name the variable and the rule, never the value.
"""
import os
import subprocess
import sys
import unittest

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SERVER)

from cloud.api import create_app  # noqa: E402
from cloud.config import ConfigError, Settings, secret_key_problem, url_problem  # noqa: E402
from cloud.supabase import SupabaseClient  # noqa: E402

OK_KEY = "sb_secret_TEST_ONLY_x7Qp-9_z"
OK_JWT = "eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoidGVzdCJ9.c2lnbmF0dXJlX3Rlc3Rfb25seQ"   # fake, test only
URL = "https://x.supabase.test"
WEB = "https://app.example.test"
PROD = {"RULER_ENV": "production", "AUTH_MODE": "supabase", "SUPABASE_URL": URL, "SUPABASE_SECRET_KEY": OK_KEY,
        "DATA_MODE": "supabase", "SPEND_MODE": "supabase", "STORAGE_MODE": "supabase", "APP_TZ": "UTC",
        "DEFAULT_USER_TZ": "UTC", "CORS_ORIGINS": WEB}
DEV = {"RULER_ENV": "development", "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"}
MARK = "QzX9"                                     # in every bad test value; must never reach a message
GARBLED = "sb_secret_\u2192ZZsecretTAIL" + MARK      # the incident's shape: non-ASCII at position 10


class TestKeyShape(unittest.TestCase):
    def refused(self, env, var):
        with self.assertRaises(ConfigError) as e:
            Settings.from_env(env)
        msg = str(e.exception)
        self.assertTrue(msg.startswith(var + " "), msg)
        value = env[var].strip()
        self.assertIn(MARK, value)                                  # the test's own check that it can see a leak
        self.assertNotIn(value, msg)
        self.assertNotIn(MARK, msg, "the error text holds part of the value")
        return msg

    def test_non_ascii_key_is_refused_with_position(self):         # the incident
        msg = self.refused({**PROD, "SUPABASE_SECRET_KEY": GARBLED}, "SUPABASE_SECRET_KEY")
        self.assertEqual(msg, "SUPABASE_SECRET_KEY is not a Supabase secret key (non-ASCII character at position 10)")

    def test_whitespace_inside_is_refused(self):
        for v in ("sb_secret_abc " + MARK, "sb_secret_abc\t" + MARK, "sb_secret_abc\n" + MARK):
            msg = self.refused({**PROD, "SUPABASE_SECRET_KEY": v}, "SUPABASE_SECRET_KEY")
            self.assertIn("whitespace inside at position 13", msg)

    def test_control_character_is_refused(self):
        msg = self.refused({**PROD, "SUPABASE_SECRET_KEY": "sb_secret_ab\x00" + MARK}, "SUPABASE_SECRET_KEY")
        self.assertIn("control character at position 12", msg)

    def test_wrong_prefix_is_refused(self):
        for v in ("sk_live_" + MARK, "notAkey" + MARK, "sb_secret_" + MARK + "$", "eyJ" + MARK, "eyJ" + MARK + ".b",
                  "eyJ" + MARK + "..c", "eyJ" + MARK + ".b+c.d"):
            msg = self.refused({**PROD, "SUPABASE_SECRET_KEY": v}, "SUPABASE_SECRET_KEY")
            self.assertIn("SUPABASE_SECRET_KEY is not a Supabase secret key (", msg)

    def test_publishable_key_named_as_such(self):
        msg = self.refused({**PROD, "SUPABASE_SECRET_KEY": "sb_publishable_" + MARK}, "SUPABASE_SECRET_KEY")
        self.assertIn("publishable key", msg)

    def test_good_keys_pass(self):
        self.assertEqual(Settings.from_env(PROD).supabase_secret_key, OK_KEY)
        self.assertEqual(Settings.from_env({**PROD, "SUPABASE_SECRET_KEY": OK_JWT}).supabase_secret_key, OK_JWT)
        self.assertIsNone(secret_key_problem(OK_KEY))
        self.assertIsNone(secret_key_problem(OK_JWT))

    def test_surrounding_whitespace_is_stripped(self):             # a paste slip, not a broken key
        s = Settings.from_env({**PROD, "SUPABASE_SECRET_KEY": OK_KEY + "\n", "SUPABASE_URL": "  " + URL + "/\r\n",
                               "SUPABASE_JWT_SECRET": "\tjwt-secret-test-only \n"})
        self.assertEqual((s.supabase_secret_key, s.supabase_url, s.supabase_jwt_secret),
                         (OK_KEY, URL + "/", "jwt-secret-test-only"))
        with self.assertRaises(ConfigError) as e:                   # only whitespace = not set
            Settings.from_env({**PROD, "SUPABASE_SECRET_KEY": " \n"})
        self.assertIn("SUPABASE_SECRET_KEY", str(e.exception))

    def test_not_checked_when_no_mode_uses_it(self):
        s = Settings.from_env({**DEV, "SUPABASE_SECRET_KEY": GARBLED, "SUPABASE_URL": "ftp://nothing"})
        self.assertEqual(s.data_mode, "memory")                     # memory + fake login: no Supabase client is made

    def test_checked_for_every_mode_that_uses_it(self):
        base = {**DEV, "AUTH_MODE": "fake", "SUPABASE_URL": URL, "SUPABASE_SECRET_KEY": GARBLED, "INVITES": "off"}
        for extra in ({"AUTH_MODE": "supabase", "INVITES": "supabase"}, {"AUTH_MODE": "supabase"}):
            self.refused({**base, **extra}, "SUPABASE_SECRET_KEY")
        msg = self.refused({**DEV, "AUTH_MODE": "supabase", "SUPABASE_URL": "http://" + MARK + ".test"}, "SUPABASE_URL")
        self.assertIn("https://", msg)                              # the login's JWKS / issuer URL

    def test_jwt_secret_must_be_ascii(self):
        msg = self.refused({**PROD, "SUPABASE_JWT_SECRET": "abc\u2192" + MARK}, "SUPABASE_JWT_SECRET")
        self.assertIn("non-ASCII character at position 3", msg)


class TestUrlShape(unittest.TestCase):
    def test_bad_urls_are_refused(self):
        for v in ("http://x.supabase.co", "x.supabase.co", "ftp://x.supabase.co", "https://", "https://x.supabase.co/rest/v1",
                  "https://x.supabase.co?a=1", "https://user:pw@x.supabase.co", "https://x.supabase.co:99999",
                  "https://x.supa→base.co", "https://x.supabase .co"):
            with self.assertRaises(ConfigError, msg=repr(v)) as e:
                Settings.from_env({**PROD, "SUPABASE_URL": v})
            msg = str(e.exception)
            self.assertTrue(msg.startswith("SUPABASE_URL is not a Supabase project URL ("), msg)
            self.assertNotIn("supabase.co", msg.replace("<project>.supabase.co", ""))   # never the value

    def test_good_urls_pass(self):
        for v in (URL, URL + "/", "https://abcdefgh.supabase.co", "http://localhost:54321", "http://127.0.0.1:54321",
                  "https://localhost"):
            self.assertIsNone(url_problem(v), v)
            self.assertEqual(Settings.from_env({**PROD, "SUPABASE_URL": v}).supabase_url, v)


class TestCodeBuiltSettings(unittest.TestCase):
    def test_create_app_refuses_before_any_client(self):
        s = Settings(env="test", auth_mode="supabase", supabase_url=URL, supabase_secret_key=GARBLED, data_mode="supabase",
                     spend_mode="supabase", storage_mode="supabase", app_tz="UTC", default_user_tz="UTC")
        with self.assertRaises(ConfigError) as e:
            create_app(s)
        self.assertIn("SUPABASE_SECRET_KEY", str(e.exception))
        self.assertNotIn("ZZsecretTAIL", str(e.exception))

    def test_client_refuses_too(self):                              # last line of defence (scripts, render assets)
        with self.assertRaises(ValueError) as e:
            SupabaseClient(URL, GARBLED)
        self.assertEqual(str(e.exception), "SUPABASE_SECRET_KEY is not usable (non-ASCII character at position 10)")
        with self.assertRaises(ValueError) as e:
            SupabaseClient("https://x.supabase.co/x", OK_KEY)
        self.assertTrue(str(e.exception).startswith("SUPABASE_URL is not usable ("))
        SupabaseClient(URL, OK_JWT).close()


class TestStartUp(unittest.TestCase):
    """The real entry point (cloud_app.py, as uvicorn imports it): a bad key = exit code 1 and one clear log line naming
    the variable – no traceback, no value. Refusing (not a degraded start) keeps Railway on the last good deployment."""

    def start(self, overrides):
        env = {k: v for k, v in os.environ.items()
               if not (k.startswith("SUPABASE_") or k in PROD or k.startswith("RULER_") or k in (
                   "INVITES", "RENDER_ENGINE", "AUTO_MAP_PROVIDER", "LOCAL_STORAGE_DIR"))}
        env.update({**PROD, **overrides, "PYTHONIOENCODING": "utf-8"})
        return subprocess.run([sys.executable, "-c", "import cloud_app"], cwd=SERVER, env=env, capture_output=True,
                              text=True, encoding="utf-8", timeout=120)

    def test_bad_key_one_line_no_traceback(self):
        r = self.start({"SUPABASE_SECRET_KEY": GARBLED})
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 1, out[-400:])
        self.assertNotIn("Traceback", out)
        self.assertNotIn("UnicodeEncodeError", out)
        self.assertNotIn("ZZsecretTAIL", out)
        self.assertNotIn("→", out)
        lines = [ln for ln in out.splitlines() if "engine not started" in ln]
        self.assertEqual(len(lines), 1, out[-400:])
        self.assertIn("CRITICAL cloud engine not started: SUPABASE_SECRET_KEY is not a Supabase secret key "
                      "(non-ASCII character at position 10)", lines[0])

    def test_good_key_starts(self):                                 # positive control: same command, good key
        r = self.start({})
        self.assertEqual(r.returncode, 0, (r.stdout + r.stderr)[-400:])
        self.assertNotIn("engine not started", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
