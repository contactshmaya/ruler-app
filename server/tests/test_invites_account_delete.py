"""T-030 blockers 3 and 4 ($0, fake login, synthetic images only).

3. Pilot = invite only (+ D-196: until the blur exists only flagged accounts may upload customer photos,
   403 UPLOAD_NOT_ALLOWED): with INVITES=list (fake login) or INVITES=supabase (access.invites, migration
   20261220000002) the engine refuses a valid token of a user who is not invited: 403 NOT_INVITED, no profile made.
4. DELETE /me deletes files (photos, renders, training copies), rows (maps, jobs, projects, profile), the invite row
   and the login account itself; billing ledger rows stay. Owner-checked (token's user only), safe to call again, and
   the same token is refused afterwards.
Each case runs in memory and through the Supabase adapters against tests/fake_supabase.py.
"""
import os
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tests.test_cloud_api as base  # noqa: E402
from cloud.accounts import MemoryAccounts, SupabaseAccounts  # noqa: E402
from cloud.api import create_app  # noqa: E402
from cloud.config import ConfigError, Settings  # noqa: E402
from cloud.errors import STATUS, message  # noqa: E402
from cloud.providers import FakeRenderEngine  # noqa: E402
from cloud.spend import InMemorySpendGuard, Limits  # noqa: E402
from cloud.training import put_training_copy  # noqa: E402
from tests.asgi_client import Client  # noqa: E402

A, B, C = base.ApiCase.A, base.ApiCase.B, str(uuid.UUID(int=3))
EMAIL = {A: "a@example.com", B: "b@example.com", C: "c@example.com"}


class InviteCase(base.ApiCase):
    """ApiCase with invites on: A and C invited, B not (B's login is fine, its email is not on the list).
    `raw` = who has the D-196 photo-upload flag."""
    SUPABASE = False

    def make(self, invited=(A, C), raw=(A, C), **kw):
        self.tmp = tempfile.mkdtemp(prefix="ruler-cloud-test-")
        self.clock = base.Clock(datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc))
        self.provider, self.renderer = base.CountingProvider(), FakeRenderEngine()
        self.guard = InMemorySpendGuard(Limits(False, 20, 10.0, 200.0), timezone(timedelta(hours=2)))
        common = dict(app_tz="+02:00", default_user_tz="+02:00", local_storage_dir=self.tmp, auto_map_est_usd=1.0,
                      job_retries=2, **kw)
        if self.SUPABASE:
            from cloud.supabase import SupabaseClient, SupabaseRepo, SupabaseSpendGuard, SupabaseStorage
            from tests.fake_supabase import FakeSupabase
            self.fake = FakeSupabase(self.guard, self.clock)
            self.fake.auth_users = dict(EMAIL)
            self.fake.invites = {EMAIL[u] for u in invited}
            self.fake.raw_upload = {EMAIL[u] for u in raw}
            client = SupabaseClient("https://fake.supabase.test", self.fake.key, transport=self.fake.transport())
            s = Settings(invites="supabase", supabase_url="https://fake.supabase.test",
                         supabase_secret_key=self.fake.key, **common)
            self.accounts = SupabaseAccounts(client)
            adapters = {"repo": SupabaseRepo(client), "storage": SupabaseStorage(client),
                        "spend": SupabaseSpendGuard(client)}
        else:
            s = Settings(invites="list", invite_allowlist=tuple(invited), raw_upload_allowlist=tuple(raw), **common)
            self.accounts = None                                    # built by create_app from the settings
            adapters = {"spend": self.guard}
        self.app = create_app(s, map_provider=self.provider, render_engine=self.renderer, clock=self.clock,
                              sleep=lambda x: None, accounts=self.accounts, **adapters)
        self.accounts = self.app.state.accounts
        self.a = Client(self.app, {"Authorization": f"Bearer fake:{A}", "Accept-Language": "en"})
        self.b = Client(self.app, {"Authorization": f"Bearer fake:{B}", "Accept-Language": "en"})
        self.c = Client(self.app, {"Authorization": f"Bearer fake:{C}", "Accept-Language": "he"})

    def objects_of(self, uid):
        if self.SUPABASE:
            return sorted(k for (b, k) in self.fake.objects if k.startswith(uid + "/"))
        out = []
        for bucket in ("photos", "renders", "training"):
            d = os.path.join(self.tmp, bucket, uid)
            for root, _, files in os.walk(d):
                out += [os.path.join(root, f) for f in files]
        return out

    def rows_of(self, uid):
        repo = self.app.state.repo
        if self.SUPABASE:
            return {t: [r for r in rows if r.get("user_id") == uid] for t, rows in self.fake.tables.items()
                    if any(r.get("user_id") == uid for r in rows)}
        return {"profile": repo.get_profile(uid), "projects": repo.list_projects(uid),
                "jobs": [j for j in repo._jobs.values() if j.user_id == uid],
                "maps": [v for vs in repo._maps.values() for v in vs if v.user_id == uid]}

    def assert_no_rows(self, uid):
        rows = self.rows_of(uid)
        if self.SUPABASE:
            self.assertEqual(rows, {})
        else:
            self.assertEqual(rows, {"profile": None, "projects": [], "jobs": [], "maps": []})

    def ledger_users(self):
        return [r.user_id for r in self.guard._rows.values()]


class TestInviteOnly(InviteCase):
    def test_invited_user_works(self):
        self.make()
        self.assertEqual(self.a.get("/api/v1/me").status_code, 200)
        self.assertEqual(self.a.post("/api/v1/projects", json={"title": "t"}).status_code, 201)

    def test_not_invited_refused_with_reason_and_no_profile(self):
        self.make()
        for method, path, body in (("GET", "/api/v1/me", None), ("PUT", "/api/v1/me", {"lang": "en"}),
                                   ("GET", "/api/v1/projects", None), ("POST", "/api/v1/projects", {"title": "x"})):
            r = self.b.request(method, path, json=body)
            self.assertEqual(r.status_code, 403, (path, r.content))
            self.assertEqual(r.json()["reason"], "NOT_INVITED")
            self.assertEqual(r.json()["message"], message("NOT_INVITED", "en"))
        r = Client(self.app, {"Authorization": f"Bearer fake:{B}", "Accept-Language": "he"}).get("/api/v1/me")
        self.assertEqual(r.json()["message"], message("NOT_INVITED", "he"))
        self.assertIsNone(self.app.state.repo.get_profile(B))       # nothing stored for an uninvited login
        self.assertEqual(self.objects_of(B), [])

    def test_health_needs_no_invite_and_bad_token_still_401(self):
        self.make()
        self.assertEqual(Client(self.app).get("/api/v1/health").status_code, 200)
        self.assertEqual(Client(self.app, {"Authorization": "Bearer nope"}).get("/api/v1/me").status_code, 401)
        self.assertEqual(Client(self.app).get("/api/v1/me").json()["reason"], "AUTH_REQUIRED")

    def test_new_invite_works_at_once(self):                       # a "no" is never cached
        self.make()
        self.assertEqual(self.b.get("/api/v1/me").status_code, 403)
        if self.SUPABASE:
            self.fake.invites.add(EMAIL[B])
        else:
            self.accounts.allow.add(B)
        self.assertEqual(self.b.get("/api/v1/me").status_code, 200)

    def test_reason_code_is_403(self):
        self.assertEqual(STATUS["NOT_INVITED"], 403)


class TestRawUploadFlag(InviteCase):
    """D-196: photo upload (the only route that stores a customer photo; renders and training copies come from an
    uploaded one) needs the raw-upload flag; everything else still works without it."""

    def upload(self, c, pid):
        return c.post(f"/api/v1/projects/{pid}/photos", content=base.jpeg(base.synthetic_kitchen()),
                      params={"request_id": base.rid()}, headers={"content-type": "image/jpeg"})

    def test_without_flag_refused_nothing_stored(self):
        self.make(raw=(A,))
        pid = self.project(self.c)                                  # jobs still work without the flag
        r = self.upload(self.c, pid)
        self.assertEqual((r.status_code, r.json()["reason"]), (403, "UPLOAD_NOT_ALLOWED"), r.content)
        self.assertEqual(r.json()["message"], message("UPLOAD_NOT_ALLOWED", "he"))     # client C asks in Hebrew
        self.assertEqual(self.objects_of(C), [])
        self.assertEqual(self.app.state.repo.list_photos(C, pid), [])
        self.assertEqual(self.c.get("/api/v1/projects").status_code, 200)
        self.assertEqual(self.c.get("/api/v1/me").status_code, 200)

    def test_with_flag_works_and_a_new_flag_counts_at_once(self):
        self.make(raw=(A,))
        self.assertEqual(self.upload(self.a, self.project(self.a)).status_code, 201)
        if self.SUPABASE:
            self.fake.raw_upload.add(EMAIL[C])
        else:
            self.accounts.upload.add(C)
        self.assertEqual(self.upload(self.c, self.project(self.c)).status_code, 201)

    def test_flag_removed_refuses_next_upload(self):                 # never cached
        self.make(raw=(A, C))
        pid = self.project(self.c)
        self.assertEqual(self.upload(self.c, pid).status_code, 201)
        if self.SUPABASE:
            self.fake.raw_upload.discard(EMAIL[C])
        else:
            self.accounts.upload.discard(C)
        self.assertEqual(self.upload(self.c, pid).json()["reason"], "UPLOAD_NOT_ALLOWED")

    def test_flag_without_invite_is_not_enough(self):
        self.make(invited=(A,), raw=(A, B))
        r = self.b.post("/api/v1/projects", json={"title": "x"})
        self.assertEqual(r.json()["reason"], "NOT_INVITED")

    def test_reason_code_is_403(self):
        self.assertEqual(STATUS["UPLOAD_NOT_ALLOWED"], 403)


class SupabaseRawUploadFlag(TestRawUploadFlag):
    SUPABASE = True

    def test_flag_check_down_fails_closed(self):
        self.make()
        pid = self.project(self.c)
        self.fake.down = True
        try:
            r = self.upload(self.c, pid)
        finally:
            self.fake.down = False
        self.assertEqual((r.status_code, r.json()["reason"]), (503, "ENGINE_DOWN"))
        self.assertEqual(self.objects_of(C), [])


class TestDeleteAccount(InviteCase):
    def full_account(self):
        """A job with a mapped photo, a render, a training copy, an auto-map ledger row."""
        ph, _ = self.mapped_photo()
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": base.rid(),
                                                      "color": "#112233"})
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        self.assertEqual(self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()["status"], "done")
        self.a.request("PATCH", f"/api/v1/projects/{ph['project_id']}", json={"training_consent": True})
        put_training_copy(self.app.state.storage, self.app.state.repo.get_project(A, ph["project_id"]),
                          ph["photo_id"], b"c")
        return ph

    def test_deletes_everything_and_the_login(self):
        self.make()
        self.full_account()
        cph = self.photo(self.c)                                    # another user's data must stay
        self.assertGreaterEqual(len(self.objects_of(A)), 3)        # photo, render, training copy
        self.assertIn(A, self.ledger_users())
        r = self.a.delete("/api/v1/me")
        self.assertEqual(r.status_code, 204, r.content)
        self.assertEqual(self.objects_of(A), [])
        self.assert_no_rows(A)
        self.assertIn(A, self.ledger_users())                       # billing ledger stays (no FK, by design)
        if self.SUPABASE:
            self.assertNotIn(A, self.fake.auth_users)               # the login account (email) is gone
            self.assertNotIn(EMAIL[A], self.fake.invites)           # and the invite row with the email
            admin = [(m, p) for m, p, _ in self.fake.requests if p.startswith("/auth/v1/admin/")]
            self.assertEqual(admin, [("DELETE", f"/auth/v1/admin/users/{A}")])
        else:
            self.assertIn(A, self.accounts.deleted)
            self.assertNotIn(A, self.accounts.allow)
        # the same token is refused afterwards (the login account is gone), and nothing is re-created
        r = self.a.get("/api/v1/me")
        self.assertEqual((r.status_code, r.json()["reason"]), (401, "AUTH_INVALID"))
        self.assertIsNone(self.app.state.repo.get_profile(A))
        # the other user is untouched
        self.assertEqual(self.c.get(f"/api/v1/photos/{cph['photo_id']}").status_code, 200)
        self.assertEqual(len(self.objects_of(C)), 1)

    def test_idempotent(self):
        self.make()
        self.photo()
        self.assertEqual(self.a.delete("/api/v1/me").status_code, 204)
        self.assertEqual(self.a.delete("/api/v1/me").status_code, 204)     # already gone: still 204
        self.assert_no_rows(A)
        self.assertEqual(self.objects_of(A), [])

    def test_owner_checked(self):                                   # only the token's own account
        self.make()
        cph = self.photo(self.c)
        self.assertEqual(self.a.request("DELETE", "/api/v1/me", params={"user_id": C}).status_code, 204)
        self.assertEqual(self.c.get(f"/api/v1/photos/{cph['photo_id']}").status_code, 200)
        self.assertEqual(Client(self.app).delete("/api/v1/me").json()["reason"], "AUTH_REQUIRED")
        self.assertEqual(Client(self.app, {"Authorization": "Bearer nope"}).delete("/api/v1/me").status_code, 401)

    def test_uninvited_login_may_delete_itself(self):
        self.make()
        self.assertEqual(self.b.delete("/api/v1/me").status_code, 204)
        if self.SUPABASE:
            self.assertNotIn(B, self.fake.auth_users)

    def test_logs_ids_only(self):
        self.make()
        self.photo()
        with self.assertLogs("ruler.engine.api", level="INFO") as logs:
            self.assertEqual(self.a.delete("/api/v1/me").status_code, 204)
        text = "\n".join(logs.output)
        self.assertIn(f"account deleted user={A}", text)
        for word in ("@", "example.com", "test", "Bearer", "fake:"):
            self.assertNotIn(word, text)


class SupabaseInviteOnly(TestInviteOnly):
    SUPABASE = True

    def test_access_check_down_fails_closed(self):
        self.make()
        self.fake.down = True
        r = self.a.get("/api/v1/me")
        self.assertEqual((r.status_code, r.json()["reason"]), (503, "ENGINE_DOWN"))

    def test_invited_answer_is_cached_briefly(self):
        self.make()
        self.a.get("/api/v1/me")
        self.a.get("/api/v1/projects")
        calls = [p for m, p, _ in self.fake.requests if p == "/rest/v1/rpc/engine_access"]
        self.assertEqual(len(calls), 1)


class SupabaseDeleteAccount(TestDeleteAccount):
    SUPABASE = True

    def test_admin_api_failure_then_retry(self):
        """QA follow-up: files and rows go first, the invite row LAST. If the Auth admin API fails the call says so
        (503), the user is still invited (the app does not sign it out with NOT_INVITED) and a retry removes both."""
        self.make()
        self.photo()
        self.fake.admin_status = 500
        r = self.a.delete("/api/v1/me")
        self.assertEqual((r.status_code, r.json()["reason"]), (503, "ENGINE_DOWN"))
        self.assertEqual(self.objects_of(A), [])
        self.assertIn(A, self.fake.auth_users)
        self.assertIn(EMAIL[A], self.fake.invites)                  # invite row still there
        self.assertEqual(self.a.get("/api/v1/projects").status_code, 200)   # still let in: no NOT_INVITED sign-out
        self.fake.admin_status = None
        self.assertEqual(self.a.delete("/api/v1/me").status_code, 204)
        self.assertNotIn(A, self.fake.auth_users)
        self.assertNotIn(EMAIL[A], self.fake.invites)               # both gone
        self.assertEqual(self.fake.invite_marks, {})
        calls = [p.rsplit("/", 1)[1] for m, p, _ in self.fake.requests
                 if p.startswith("/rest/v1/rpc/engine_") and ("invite" in p)]
        self.assertEqual(calls[-2:], ["engine_mark_invite_delete", "engine_forget_invite"])

    def test_invite_row_goes_after_the_login(self):
        self.make()
        self.a.delete("/api/v1/me")
        order = [p for m, p, _ in self.fake.requests if "invite" in p or p.startswith("/auth/v1/admin/")]
        self.assertEqual(order, ["/rest/v1/rpc/engine_mark_invite_delete", f"/auth/v1/admin/users/{A}",
                                 "/rest/v1/rpc/engine_forget_invite"])

    def test_invite_step_fails_after_the_login_is_gone_then_retry(self):
        """The Auth user is gone but removing the invite row failed: the marked row is still found on the retry."""
        self.make()
        self.fake.fail_rpc = {"engine_forget_invite"}
        self.assertEqual(self.a.delete("/api/v1/me").status_code, 503)
        self.assertNotIn(A, self.fake.auth_users)
        self.assertIn(EMAIL[A], self.fake.invites)
        self.fake.fail_rpc = set()
        self.assertEqual(self.a.delete("/api/v1/me").status_code, 204)
        self.assertNotIn(EMAIL[A], self.fake.invites)
        self.assertEqual(self.fake.invites, {EMAIL[C]})             # the other invite stays

    def test_admin_api_refusal_is_an_error_not_a_success(self):
        self.make()
        self.fake.admin_status = 403
        r = self.a.delete("/api/v1/me")
        self.assertEqual(r.status_code, 500)
        self.assertIn(A, self.fake.auth_users)


class TestInviteSettings(unittest.TestCase):
    PROD = {"RULER_ENV": "production", "AUTH_MODE": "supabase", "SUPABASE_URL": "https://x.supabase.test",
            "SUPABASE_SECRET_KEY": "sb_secret_test_only", "DATA_MODE": "supabase", "SPEND_MODE": "supabase",
            "STORAGE_MODE": "supabase"}

    def test_production_default_is_invite_only(self):
        self.assertEqual(Settings.from_env(self.PROD).invites, "supabase")

    def test_production_refuses_open_or_list(self):
        for v in ("off", "list"):
            with self.assertRaises(ConfigError) as e:
                Settings.from_env({**self.PROD, "INVITES": v})
            self.assertIn("INVITES", str(e.exception))

    def test_development_default_off_and_list_needs_fake_login_and_ids(self):
        dev = {"RULER_ENV": "development"}
        self.assertEqual(Settings.from_env(dev).invites, "off")
        s = Settings.from_env({**dev, "INVITES": "list", "INVITE_ALLOWLIST": f"{A}, {C}"})
        self.assertEqual(s.invite_allowlist, (A, C))
        with self.assertRaises(ConfigError):
            Settings.from_env({**dev, "INVITES": "list", "INVITE_ALLOWLIST": "someone@example.com"})
        with self.assertRaises(ConfigError):
            Settings.from_env({**dev, "INVITES": "supabase"})              # needs the URL + secret key
        with self.assertRaises(ConfigError):
            Settings.from_env({**dev, "INVITES": "list", "AUTH_MODE": "supabase", "SUPABASE_URL": "https://x.test"})
        with self.assertRaises(ConfigError):
            Settings.from_env({**dev, "INVITES": "maybe"})

    def test_error_names_variables_not_values(self):
        with self.assertRaises(ConfigError) as e:
            Settings.from_env({"RULER_ENV": "development", "INVITES": "list", "INVITE_ALLOWLIST": "secret-ish-value"})
        self.assertNotIn("secret-ish-value", str(e.exception))

    def test_memory_accounts(self):
        m = MemoryAccounts([A])
        self.assertEqual((m.access(A), m.access(B)), ("ok", "not_invited"))
        m.delete(A)
        self.assertEqual(m.access(A), "no_user")
        self.assertEqual(MemoryAccounts(None).access(B), "ok")
        m = MemoryAccounts(None, [C])
        self.assertEqual((m.may_upload_raw(C), m.may_upload_raw(B)), (True, False))
        m.delete(C)
        self.assertFalse(m.may_upload_raw(C))
        self.assertTrue(MemoryAccounts().may_upload_raw(B))

    def test_raw_upload_allowlist_from_env(self):
        dev = {"RULER_ENV": "development", "INVITES": "list"}
        self.assertEqual(Settings.from_env({**dev, "RAW_UPLOAD_ALLOWLIST": f" {A} "}).raw_upload_allowlist, (A,))
        with self.assertRaises(ConfigError) as e:
            Settings.from_env({**dev, "RAW_UPLOAD_ALLOWLIST": "owner@example.com"})
        self.assertIn("RAW_UPLOAD_ALLOWLIST", str(e.exception))
        self.assertNotIn("owner@example.com", str(e.exception))


class TestMigration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import re
        p = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "supabase",
                         "migrations", "20261220000002_pilot_invites.sql")
        with open(p, encoding="utf-8") as f:
            cls.norm = " ".join(re.sub(r"--[^\n]*", "", f.read()).split()).lower()

    def test_private_schema_rls_on_no_policy(self):
        import re
        n = self.norm
        self.assertIn("create schema if not exists access;", n)
        self.assertIn("revoke all on schema access from public, anon, authenticated;", n)
        self.assertIn("create table if not exists access.invites", n)
        self.assertIn("alter table access.invites enable row level security;", n)
        self.assertIn("revoke all on all tables in schema access from public, anon, authenticated;", n)
        self.assertNotIn("create policy", n)
        self.assertEqual(re.findall(r"grant [^;]*;", n), [])        # no grant to anyone here

    def test_functions_engine_only(self):
        for fn in ("engine_access(uuid)", "engine_may_upload_raw(uuid)", "engine_mark_invite_delete(uuid)",
                   "engine_forget_invite(uuid)"):
            self.assertIn(f"revoke all on function public.{fn} from public, anon, authenticated;", self.norm)
        self.assertEqual(self.norm.count("security definer set search_path = ''"), 4)

    def test_raw_upload_flag_off_by_default(self):                  # D-196
        self.assertIn("raw_upload_allowed boolean not null default false", self.norm)

    def test_additive_only(self):
        for bad in ("drop ", "truncate", "alter table public.", "delete from public."):
            self.assertNotIn(bad, self.norm)


if __name__ == "__main__":
    unittest.main()
