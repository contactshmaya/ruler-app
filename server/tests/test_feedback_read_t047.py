"""T-047: scripts/feedback_read.py against a mocked PostgREST ($0, no network): DEV by default, production only with
--prod, never prints a key, lists newest first. Synthetic notes only."""
import importlib.util
import json
import os
import unittest

import httpx

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("feedback_read", os.path.join(SERVER, "scripts", "feedback_read.py"))
fr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fr)

KEY = "sb_secret_test_only_feedback"
DEV = {"SUPABASE_URL": "https://devproject.supabase.test", "SUPABASE_SECRET_KEY": KEY}
PROD = {"SUPABASE_URL": f"https://{fr.PRODUCTION_REF}.supabase.co", "SUPABASE_SECRET_KEY": KEY}
ROWS = [{"id": "n2", "received_at": "2026-12-23T08:00:00+00:00", "created_at": "2026-12-23T07:59:00+00:00",
         "user_id": "u1", "screen": "photos", "text": "הערה סינתטית", "project_id": "p1", "photo_id": None,
         "job_id": None, "app_version": None, "client_id": "c2"}]


class FeedbackReadTest(unittest.TestCase):
    def run_it(self, argv, env, status=200):
        self.seen = []

        def handle(req: httpx.Request):
            self.seen.append(req)
            return httpx.Response(status, json=ROWS if status == 200 else {"message": "no"})
        lines = []
        code = fr.main(argv, env=env, transport=httpx.MockTransport(handle), out=lines.append)
        self.text = "\n".join(lines)
        self.assertNotIn(KEY, self.text)
        self.assertNotIn("supabase", self.text.lower().replace("supabase_url", "").replace("supabase_secret_key", ""))
        return code

    def test_lists_dev_newest_first(self):
        self.assertEqual(self.run_it([], DEV), 0)
        self.assertIn("project: development", self.text)
        self.assertIn("הערה סינתטית", self.text)
        self.assertIn("project_id=p1", self.text)
        q = dict(self.seen[0].url.params)
        self.assertEqual((q["order"], q["limit"]), ("received_at.desc", "20"))
        self.assertEqual(self.seen[0].headers["apikey"], KEY)

    def test_refuses_production_without_flag(self):
        self.assertEqual(self.run_it([], PROD), 2)
        self.assertIn("production project – refused without --prod", self.text)
        self.assertEqual(self.seen, [])
        self.assertEqual(self.run_it(["--prod"], PROD), 0)
        self.assertIn("project: PRODUCTION", self.text)

    def test_user_filter_json_and_bad_input(self):
        uid = "00000000-0000-0000-0000-000000000001"
        self.assertEqual(self.run_it(["--user", uid, "--json"], DEV), 0)
        self.assertEqual(dict(self.seen[0].url.params)["user_id"], f"eq.{uid}")
        self.assertEqual(json.loads(self.text.splitlines()[0])["id"], "n2")
        self.assertEqual(self.run_it(["--user", "nope"], DEV), 2)
        self.assertEqual(self.run_it(["--limit", "0"], DEV), 2)
        self.assertEqual(self.run_it([], {}), 2)
        self.assertIn("SUPABASE_URL", self.text)
        self.assertEqual(self.run_it([], DEV, status=404), 2)
        self.assertIn("HTTP 404", self.text)


if __name__ == "__main__":
    unittest.main()
