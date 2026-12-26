"""T-109: settings kept in the repo (FORWARDED_ALLOW_IPS in the Dockerfile; SIM_LEADS defaults in code, r2).

The T-109 X-Forwarded-For lock key and its tests are gone (T-119: live, the rightmost hop changed per connection);
the code lock's tests are in test_sim_lock_t119.py. $0. Run from server/:  .venv/Scripts/python -m unittest tests.test_sim_lockout_t109 -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cloud.config import ConfigError, Settings  # noqa: E402


class DockerfileSettingsTest(unittest.TestCase):
    """Owner's rule (2026-12-26): settings that are not secrets live in the repo; a Railway variable may override."""

    def env(self):
        text = (Path(__file__).resolve().parent.parent / "Dockerfile").read_text(encoding="utf-8")
        joined = text.replace("\\\n", " ").replace("\\\r\n", " ")
        out = {}
        for line in joined.splitlines():
            if line.startswith("ENV "):
                for part in line[4:].split():
                    k, _, v = part.partition("=")
                    out[k] = v
        return out, text

    def test_non_secret_settings_are_in_the_image_with_safe_values(self):
        env, text = self.env()
        self.assertEqual(env.get("FORWARDED_ALLOW_IPS"), "127.0.0.1,::1")
        self.assertNotIn("SIM_LEADS", env)                      # r2: the code decides by RULER_ENV, not the image
        self.assertNotIn("SIM_DEMO_CODE", env)                  # a secret: Railway only
        self.assertIn("--proxy-headers", text)


class SimLeadsDefaultTest(unittest.TestCase):
    """T-109 r2: SIM_LEADS defaults to supabase only in production; an explicit value still wins."""
    KEY = "sb_secret_TEST_ONLY_k3Wm-7_r"                      # fake, test only
    PROD = {"RULER_ENV": "production", "AUTH_MODE": "supabase", "SUPABASE_URL": "https://x.supabase.test",
            "SUPABASE_SECRET_KEY": KEY, "DATA_MODE": "supabase", "SPEND_MODE": "supabase", "STORAGE_MODE": "supabase",
            "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC", "CORS_ORIGINS": "https://app.example.test"}

    def test_production_defaults_to_supabase(self):
        self.assertEqual(Settings.from_env(dict(self.PROD)).sim_leads, "supabase")

    def test_other_envs_default_to_memory(self):
        for env in ("development", "test", "staging"):
            e = {"RULER_ENV": env, "APP_TZ": "UTC", "DEFAULT_USER_TZ": "UTC"}
            if env == "staging":
                e = {**self.PROD, "RULER_ENV": "staging"}
            self.assertEqual(Settings.from_env(e).sim_leads, "memory", env)

    def test_an_explicit_value_wins(self):
        self.assertEqual(Settings.from_env({**self.PROD, "SIM_LEADS": "memory"}).sim_leads, "memory")
        e = {"RULER_ENV": "test", "SIM_LEADS": "supabase", "SUPABASE_URL": "https://x.supabase.test",
             "SUPABASE_SECRET_KEY": self.KEY}
        self.assertEqual(Settings.from_env(e).sim_leads, "supabase")

    def test_production_without_supabase_settings_fails_at_start_naming_the_variable_not_its_value(self):
        for missing, kept in (("SUPABASE_SECRET_KEY", "SUPABASE_URL"), ("SUPABASE_URL", "SUPABASE_SECRET_KEY")):
            env = {k: v for k, v in self.PROD.items() if k != missing}
            for startup in (False, True):
                with self.assertRaises(ConfigError) as e:
                    Settings.from_env(env, startup=startup)
                msg = str(e.exception)
                line = [x for x in msg.replace(": ", " | ", 1).split(" | ") if "SIM_LEADS" in x]
                self.assertTrue(line and missing in line[0], msg)
                self.assertNotIn(kept, line[0], msg)
                self.assertNotIn(self.KEY, msg)
                self.assertNotIn("x.supabase.test", msg)


if __name__ == "__main__":
    unittest.main()
