"""T-062 r2 (Vera F1): the e2e-only engine launcher (web/scripts/e2e_engine.py) refuses every non-test setting.

Each mode must be the fake / local one (RULER_ENV development or test, AUTH_MODE fake, DATA_MODE + SPEND_MODE memory,
STORAGE_MODE local, AUTO_MAP_PROVIDER + RENDER_ENGINE fake) and no real-service URL, key, secret or token may be set.
The refusal names the variable, never its value. The script is also run for real (no engine starts: it stops first).
"""
import importlib.util
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(ROOT, "web", "scripts", "e2e_engine.py")
SERVER = os.path.join(ROOT, "server")

_spec = importlib.util.spec_from_file_location("e2e_engine_t062", SCRIPT)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)           # defines only (main runs under __main__ alone)

GOOD = {"RULER_ENV": "development", "AUTH_MODE": "fake", "DATA_MODE": "memory", "SPEND_MODE": "memory",
        "STORAGE_MODE": "local", "AUTO_MAP_PROVIDER": "fake", "RENDER_ENGINE": "fake",
        "LOCAL_STORAGE_DIR": "x", "PATH": "p", "TEMP": "t", "INVITES": "list", "CAP_USER_DAILY_MAPS": "5"}
CANARY = "never_print_t062_value"
WRONG = {                                   # each wrong value the real settings would accept
    "RULER_ENV": ["production", "staging"],
    "AUTH_MODE": ["supabase"],
    "DATA_MODE": ["supabase"],
    "SPEND_MODE": ["supabase"],
    "STORAGE_MODE": ["supabase"],
    "AUTO_MAP_PROVIDER": ["agent", "off"],
    "RENDER_ENGINE": ["yuval", "off"],
}
REAL = ["SUPABASE_URL", "SUPABASE_SECRET_KEY", "SUPABASE_JWT_SECRET", "ANTHROPIC_API_KEY", "OPENAI_API_KEY",
        "SOME_SERVICE_TOKEN", "DATABASE_URL"]


class TestGuard(unittest.TestCase):
    def test_the_e2e_settings_pass(self):
        self.assertEqual(guard.problems(GOOD), [])
        self.assertEqual(guard.problems({**GOOD, "RULER_ENV": "test"}), [])

    def test_each_wrong_mode_is_refused_by_name(self):
        for name, values in WRONG.items():
            for v in values:
                with self.subTest(name=name, value=v):
                    got = guard.problems({**GOOD, name: v})
                    self.assertEqual(len(got), 1, got)
                    self.assertTrue(got[0].startswith(name + " "), got)

    def test_each_missing_mode_is_refused(self):
        for name in guard.REQUIRED:
            for env in ({k: v for k, v in GOOD.items() if k != name}, {**GOOD, name: ""}):
                with self.subTest(name=name):
                    got = guard.problems(env)
                    self.assertEqual(len(got), 1, got)
                    self.assertIn(name + " is not set", got[0])

    def test_each_real_service_variable_is_refused_without_its_value(self):
        for name in REAL:
            with self.subTest(name=name):
                got = guard.problems({**GOOD, name: CANARY})
                self.assertEqual(len(got), 1, got)
                self.assertTrue(got[0].startswith(name + " is set"), got)
                self.assertNotIn(CANARY, got[0])
        self.assertEqual(guard.problems({**GOOD, "SUPABASE_URL": ""}), [])     # empty = not set

    def test_the_script_stops_before_starting_and_never_prints_a_value(self):
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
        cases = [{**GOOD, "AUTH_MODE": "supabase", "SUPABASE_URL": CANARY, "AUTO_MAP_PROVIDER": "agent"},
                 {**GOOD, "ANTHROPIC_API_KEY": CANARY}, {**GOOD, "RULER_ENV": "production"}]
        for case in cases:
            with self.subTest(case=sorted(set(case) - set(GOOD)) or case.get("RULER_ENV")):
                r = subprocess.run([sys.executable, SCRIPT, SERVER, "2026-12-24T10:00:00+00:00", "0", "1"],
                                   env={**case, **env}, capture_output=True, text=True,
                                   timeout=60)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("e2e engine not started", r.stderr)
                self.assertNotIn(CANARY, r.stderr + r.stdout)
                for name in set(case) - set(GOOD) | {k for k in case if case[k] != GOOD.get(k, case[k])}:
                    self.assertIn(name, r.stderr)


if __name__ == "__main__":
    unittest.main()
