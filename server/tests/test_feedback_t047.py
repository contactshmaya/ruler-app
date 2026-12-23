"""T-047 (D-101): feedback notes reach us (cloud/feedback.py, migration 20261223000002_feedback.sql).

In memory and through the Supabase adapters (fake Supabase). $0: fake login, synthetic photos, no outside call.
Covers: login needed, checks and clamps, idempotent on client_id, rate limit, own ids only for the older `ref`,
account delete, logs without the text, and the migration text (RLS + policies + grants).

Run from server/:  .venv/Scripts/python -m unittest tests.test_feedback_t047 -v
"""
import os
import re
import sys
import unittest
import uuid
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.config import ConfigError, Settings  # noqa: E402
from cloud.feedback import MAX_AGE_DAYS, MAX_SCREEN, MAX_TEXT  # noqa: E402
from tests.test_cloud_api import ApiCase  # noqa: E402
from tests.test_limits import FakeTime  # noqa: E402

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MIGRATION = os.path.join(os.path.dirname(SERVER), "supabase", "migrations", "20261223000002_feedback.sql")
ROLE = "service" + "_role"        # the engine's Postgres role (spelled in two parts: the privacy check's rule)
SECRET_TEXT = "the cabinet doors look wrong on screen 7 (synthetic note)"


def cid() -> str:
    return f"fb-{uuid.uuid4()}"


class FeedbackApiTest(ApiCase):
    def setUp(self):
        self.t = FakeTime()
        self.make()

    def make(self, **kw):
        super().make(**kw)
        self.app.state.rate.now = self.t

    def post(self, c=None, **body):
        note = {"client_id": cid(), "screen": "photos", "text": SECRET_TEXT, "t": self.clock().isoformat()}
        note.update(body)
        return (c or self.a).post("/api/v1/feedback", json=note)

    def stored(self, user=None):
        return self.app.state.repo.list_feedback(user or self.A)

    # -- the basics
    def test_stores_a_note(self):
        pid = self.project()
        r = self.post(project_id=pid)
        self.assertEqual(r.status_code, 200, r.content)
        out = r.json()
        self.assertFalse(out["duplicate"])
        rows = self.stored()
        self.assertEqual(len(rows), 1)
        fb = rows[0]
        self.assertEqual((fb.id, fb.client_id, fb.screen, fb.text, fb.project_id, fb.photo_id),
                         (out["id"], out["client_id"], "photos", SECRET_TEXT, pid, None))
        self.assertEqual(fb.created_at, self.clock())

    def test_login_required(self):
        from tests.asgi_client import Client
        anon = Client(self.app, {"Accept-Language": "en"})
        r = anon.post("/api/v1/feedback", json={"client_id": cid(), "screen": "x", "text": "y"})
        self.assertEqual((r.status_code, r.json()["reason"]), (401, "AUTH_REQUIRED"))
        bad = Client(self.app, {"Authorization": "Bearer not-a-token", "Accept-Language": "en"})
        self.assertEqual(bad.post("/api/v1/feedback", json={"client_id": cid(), "screen": "x", "text": "y"}).status_code, 401)
        self.assertEqual(self.stored(), [])

    # -- idempotent on client_id
    def test_same_client_id_is_stored_once(self):
        c = cid()
        first = self.post(client_id=c).json()
        again = self.post(client_id=c, text="a retry with other text")
        self.assertEqual(again.status_code, 200, again.content)
        self.assertTrue(again.json()["duplicate"])
        self.assertEqual(again.json()["id"], first["id"])
        rows = self.stored()
        self.assertEqual([f.text for f in rows], [SECRET_TEXT])          # the first stored note stays as it was

    def test_client_id_is_per_user(self):
        c = cid()
        self.post(client_id=c)
        r = self.post(self.b, client_id=c)
        self.assertFalse(r.json()["duplicate"])
        self.assertEqual((len(self.stored(self.A)), len(self.stored(self.B))), (1, 1))

    # -- checks and clamps
    def test_validation(self):
        for body in ({"text": ""}, {"text": "   \n "}, {"client_id": ""}, {"client_id": "has space"},
                     {"client_id": "x" * 65}, {"screen": ""}):
            r = self.post(**body)
            self.assertEqual((r.status_code, r.json()["reason"]), (422, "REQUEST_INVALID"), body)
        r = self.a.post("/api/v1/feedback", json={"screen": "x", "text": "no client id"})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.stored(), [])

    def test_clamps(self):
        long = "א" * (MAX_TEXT + 300)
        self.post(text="  " + long + "  ", screen="s" * 300, app_version="v" * 100)
        fb = self.stored()[0]
        self.assertEqual(len(fb.text), MAX_TEXT)
        self.assertEqual(len(fb.screen), MAX_SCREEN)
        self.assertEqual(len(fb.app_version), 32)

    def test_control_characters_removed(self):                         # T-047 r2 (Vera): U+0000 gave a 500
        self.assertEqual(self.post(text="a\x00b\x07c\r\nd\te\x1bf\x7fg", screen="sc\x00reen").status_code, 200)
        fb = self.stored()[0]
        self.assertEqual((fb.text, fb.screen), ("abc\nd\tefg", "screen"))
        for only in ("\x00", "\x00\x01 \x02", "\r\n\x00"):
            r = self.post(text=only)
            self.assertEqual((r.status_code, r.json()["reason"]), (422, "REQUEST_INVALID"), repr(only))
        self.assertEqual(len(self.stored()), 1)

    def test_time_clamped(self):
        now = self.clock()
        for t, want in ((None, now), ("not a time", now), ((now + timedelta(days=3)).isoformat(), now),
                        ((now - timedelta(days=2)).isoformat(), now - timedelta(days=2)),
                        ("2001-01-01T00:00:00Z", now - timedelta(days=MAX_AGE_DAYS))):
            c = cid()
            body = {"client_id": c, "screen": "s", "text": "x"}
            if t is not None:
                body["t"] = t
            self.assertEqual(self.a.post("/api/v1/feedback", json=body).status_code, 200)
            fb = next(f for f in self.stored() if f.client_id == c)
            self.assertEqual(fb.created_at, want, t)

    def test_extra_fields_dropped_never_a_map_or_image(self):
        r = self.post(kitchen="k1", base="agent", map={"lines": {}, "fronts": []}, image="data:image/jpeg;base64,AAAA",
                      project_id="not-a-uuid", photo_id=None, job_id="also not")
        self.assertEqual(r.status_code, 200, r.content)
        fb = self.stored()[0]
        self.assertEqual((fb.project_id, fb.photo_id, fb.job_id), (None, None, None))
        self.assertFalse(any("image" in str(v) or "fronts" in str(v) for v in vars(fb).values()))

    def test_older_ref_resolves_to_own_photo_or_job_only(self):
        ph = self.photo()
        self.post(ref=ph["photo_id"])
        self.post(ref=ph["project_id"])
        other = self.photo(self.b)
        self.post(ref=other["photo_id"])                                  # B's photo: not A's, dropped
        self.post(ref="kitchen-7")                                         # local editor names: dropped
        got = [(f.project_id, f.photo_id) for f in self.stored()]
        self.assertEqual(got, [(ph["project_id"], ph["photo_id"]), (ph["project_id"], None), (None, None), (None, None)])

    # -- rate limit
    def test_rate_limited_with_minutes(self):
        self.make(rate_feedback=(2, 100))
        self.assertEqual([self.post().status_code, self.post().status_code], [200, 200])
        r = self.post()
        self.assertEqual((r.status_code, r.json()["reason"], r.json()["params"]), (429, "RATE_FEEDBACK", {"minutes": 1}))
        self.assertIn("1 min", r.json()["message"])
        self.assertEqual(self.post(self.b).status_code, 200)              # B is counted on its own
        self.t.t += 60.5
        self.assertEqual(self.post().status_code, 200)
        self.assertEqual(len(self.stored()), 3)

    def test_rate_settings(self):
        s = Settings.from_env({"RULER_ENV": "test"})
        self.assertEqual(s.rate_feedback, (30, 200))
        s = Settings.from_env({"RULER_ENV": "test", "RATE_FEEDBACK_PER_MIN": "5", "RATE_FEEDBACK_PER_HOUR": "50"})
        self.assertEqual(s.rate_feedback, (5, 50))
        for name in ("RATE_FEEDBACK_PER_MIN", "RATE_FEEDBACK_PER_HOUR"):
            with self.assertRaises(ConfigError, msg=name):
                Settings.from_env({"RULER_ENV": "test", name: "0"}).check_limits()

    # -- privacy
    def test_logs_ids_never_text(self):
        with self.assertLogs("ruler.feedback", level="INFO") as logs:
            out = self.post().json()
        line = "\n".join(logs.output)
        self.assertIn(out["id"], line)
        self.assertNotIn(SECRET_TEXT, line)
        self.assertNotIn("cabinet", line)

    def test_account_delete_removes_notes(self):
        self.post()
        self.assertEqual(self.a.delete("/api/v1/me").status_code, 204)
        self.assertEqual(self.stored(), [])

    def test_openapi_has_route(self):
        spec = self.app.openapi()
        self.assertIn("/api/v1/feedback", spec["paths"])
        self.assertIn("post", spec["paths"]["/api/v1/feedback"])


class FeedbackApiSupabaseTest(FeedbackApiTest):
    SUPABASE = True

    def test_rows_always_filtered_by_user_and_deduped_by_the_key(self):
        c = cid()
        self.post(client_id=c)
        self.post(client_id=c)
        rows = self.fake.tables["feedback"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["user_id"], self.A)
        self.assertNotIn("received_at", {k for k, v in rows[0].items() if v is None})
        for m, p, q in self.fake.requests:
            if p.endswith("/feedback") and m == "GET":
                self.assertEqual(q.get("user_id"), f"eq.{self.A}")
            if p.endswith("/feedback") and m == "POST":
                self.assertEqual(q.get("on_conflict"), "user_id,client_id")

    def test_database_down_is_engine_down(self):
        self.fake.down = True
        r = self.post()
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json()["reason"], "ENGINE_DOWN")


class MigrationTextTest(unittest.TestCase):
    """The SQL can't run here (no Postgres): its text must hold RLS, the two own-row policies and the grants."""

    def test_rls_policies_and_grants(self):
        with open(MIGRATION, encoding="utf-8") as f:
            sql = re.sub(r"\s+", " ", re.sub(r"--[^\n]*", "", f.read()))
        self.assertIn("create table public.feedback", sql)
        self.assertIn("references auth.users (id) on delete cascade", sql)
        self.assertIn("unique (user_id, client_id)", sql)
        self.assertIn("char_length(text) between 1 and 5000", sql)
        self.assertIn("char_length(screen) between 1 and 64", sql)
        self.assertIn("alter table public.feedback enable row level security;", sql)
        self.assertIn("create policy feedback_select_own on public.feedback for select to authenticated "
                      "using (user_id = (select auth.uid()));", sql)
        self.assertIn("create policy feedback_insert_own on public.feedback for insert to authenticated "
                      "with check (user_id = (select auth.uid()));", sql)
        self.assertNotIn("for update", sql)
        self.assertNotIn("for delete", sql)
        self.assertNotIn("anon", sql.replace(f"revoke all on public.feedback from anon, authenticated, {ROLE};", ""))
        self.assertIn(f"revoke all on public.feedback from anon, authenticated, {ROLE};", sql)
        self.assertIn("grant select, insert on public.feedback to authenticated;", sql)
        self.assertIn(f"grant select, insert, update, delete on public.feedback to {ROLE};", sql)
        self.assertNotIn("bytea", sql)
        self.assertNotIn("jsonb", sql)                                    # no map, no image data


if __name__ == "__main__":
    unittest.main()
