"""scripts/rls_check.py against a browser-side fake Supabase ($0, no network; T-006 qa findings 1–4).

Proves the check passes only when everything is really refused: each single hole in the fake makes it fail, a broken
token makes it INCONCLUSIVE (never a pass), it refuses production, and it always cleans up its users, rows and files.
"""
import importlib.util
import os
import sys
import unittest

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SERVER)

from tests.fake_supabase_rls import FakeSupabaseRls  # noqa: E402

_spec = importlib.util.spec_from_file_location("rls_check", os.path.join(SERVER, "scripts", "rls_check.py"))
rls_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rls_check)

ENV = {"RULER_ENV": "development", "SUPABASE_URL": "https://devproject.supabase.test",
       "SUPABASE_ANON_KEY": "sb_publishable_test_only", "SUPABASE_SECRET_KEY": "sb_secret_test_only"}


class RlsCheckCase(unittest.TestCase):
    def run_check(self, leaks=(), env=None, bench=False, render_assets=False):
        self.fake = FakeSupabaseRls(leaks=leaks, bench=bench, render_assets=render_assets)
        self.lines = []
        code = rls_check.main(env or ENV, transport=self.fake.transport(), out=self.lines.append)
        self.text = "\n".join(self.lines)
        return code

    def assert_clean(self):
        self.assertEqual(self.fake.users, {}, "test users left behind")
        self.assertEqual({t: r for t, r in self.fake.tables.items() if r}, {}, "test rows left behind")
        self.assertEqual(self.fake.objects, {}, "test files left behind")

    def assert_no_secrets_printed(self):
        for s in (ENV["SUPABASE_ANON_KEY"], ENV["SUPABASE_SECRET_KEY"], *self.fake.tokens,
                  *(u["password"] for u in self.fake.users.values())):
            self.assertNotIn(s, self.text)
        self.assertNotIn("@example.com", self.text)


class TestPasses(RlsCheckCase):
    def test_all_refused_passes_and_cleans_up(self):
        self.assertEqual(self.run_check(), 0, self.text)
        self.assertIn("RLS check OK", self.text)
        self.assert_clean()
        self.assert_no_secrets_printed()
        roles = {r for r, _, _ in self.fake.calls}
        self.assertEqual(roles, {"service", "authenticated", "anon"})

    def test_both_directions_and_anon(self):
        self.assertEqual(self.run_check(), 0, self.text)
        reads = [p for r, m, p in self.fake.calls if r == "authenticated" and m == "GET" and p == "/rest/v1/projects"]
        self.assertGreaterEqual(len(reads), 4)                       # own read + cross read, for A and for B
        signs = [p for r, m, p in self.fake.calls if r == "authenticated" and "/object/sign/" in p]
        self.assertGreaterEqual(len(signs), 2 * 2 + 2 * 3)           # own (2 buckets) + other's (3 buckets), A and B
        self.assertTrue(any(r == "anon" and p.startswith("/rest/v1/rpc/") for r, _, p in self.fake.calls))


class TestCatchesEachHole(RlsCheckCase):
    """One hole at a time: the check must fail (exit 1) and name it, and still clean up."""

    def hole(self, leak, words):
        code = self.run_check(leaks={leak})
        self.assertEqual(code, 1, f"{leak}: {self.text}")
        self.assertIn(words, self.text)
        self.assert_clean()

    def test_cross_read(self):
        self.hole("read:projects", "read A's projects")
        self.assertIn("read B's projects", self.text)                 # both directions
        self.assertIn("sees rows of another user in projects", self.text)

    def test_cross_read_business_profiles(self):                       # T-040: the new table is in the check
        self.hole("read:business_profiles", "read A's business_profiles")
        self.assertIn("read B's business_profiles", self.text)
        self.assertIn("sees rows of another user in business_profiles", self.text)

    def test_cross_read_kitchens(self):                                # T-042: the new table is in the check
        self.hole("read:kitchens", "read A's kitchens")
        self.assertIn("read B's kitchens", self.text)
        self.assertIn("sees rows of another user in kitchens", self.text)

    def test_cross_read_feedback(self):                                # T-047: the new table is in the check
        self.hole("read:feedback", "read A's feedback")
        self.assertIn("read B's feedback", self.text)
        self.assertIn("sees rows of another user in feedback", self.text)

    def test_quote_pins_read_by_another_user(self):                    # T-056: the engine-only table
        self.hole("read:quote_pins", "read A's quote_pins")
        self.assertIn("read B's quote_pins", self.text)

    def test_quote_pins_own_read(self):                                # T-056: not even the own row
        self.hole("quote_pins:own", "B read B's quote_pins")
        self.assertIn("A read A's quote_pins", self.text)

    def test_quote_pins_write(self):                                   # T-056: any browser write is a hole
        self.hole("insert", "insert into quote_pins (row of A)")

    def test_sim_leads_read_by_another_user(self):                     # T-073: simulator leads, engine only
        self.hole("read:sim_leads", "read A's sim_leads")
        self.assertIn("read B's sim_leads", self.text)

    def test_sim_leads_own_read(self):                                 # T-073: not even the own row
        self.hole("sim_leads:own", "B read B's sim_leads")
        self.assertIn("A read A's sim_leads", self.text)

    def test_sim_leads_write(self):                                    # T-073: any browser write is a hole
        self.hole("insert", "insert into sim_leads (row of A)")

    def test_feedback_insert_for_another_user(self):                   # T-047: a note in the other user's name
        self.hole("feedback:other", "B insert into feedback (row of A)")
        self.assertIn("A insert into feedback (row of B)", self.text)

    def test_feedback_own_insert_missing(self):                        # T-047: positive control (the policy exists)
        self.hole("feedback:no_insert", "can't insert its own row into feedback")

    def test_insert_accepted(self):
        self.hole("insert", "insert into photos")
        self.assertIn("insert into business_profiles (row of A)", self.text)   # T-040
        self.assertIn("insert into kitchens (row of A)", self.text)            # T-042

    def test_insert_400_is_not_a_refusal(self):                       # finding 3
        self.hole("insert_400", "expected 401/403")

    def test_update_delete(self):
        self.hole("write", "update jobs")

    def test_engine_function_callable(self):                          # finding 1
        self.hole("rpc", "call engine_reserve")

    def test_engine_function_signature_mismatch_is_a_failure(self):   # finding 1: 404 PGRST202 never counts as refused
        self.hole("rpc_404", "function not found with these arguments")

    def test_signed_url(self):                                        # finding 4
        self.hole("sign", "signed URL for A's photos")

    def test_folder_list(self):                                       # finding 4
        self.hole("list", "listed A's photos folder")

    def test_download(self):
        self.hole("download", "downloaded A's photos object")

    def test_overwrite(self):
        self.hole("upload", "overwrote A's renders object")

    def test_delete_file(self):
        self.hole("delete", "deleted A's photos object")

    def test_invite_list_reachable(self):                             # T-030: access.invites (emails)
        self.hole("invites_open", "read access.invites")
        self.assertIn("inserted into access.invites", self.text)
        self.assertIn("anon read access.invites", self.text)
        self.assertNotIn("@example.com", self.text)

    def test_invite_functions_checked(self):                          # T-030: engine_access / engine_forget_invite
        self.assertEqual(self.run_check(), 0, self.text)
        for fn in ("engine_access", "engine_may_upload_raw", "engine_mark_invite_delete", "engine_forget_invite"):
            self.assertTrue(any(r in ("authenticated", "anon") and p == f"/rest/v1/rpc/{fn}"
                                for r, _, p in self.fake.calls), fn)

    def test_cross_country_write(self):                               # T-018
        self.hole("country:other", "set A's country")
        self.assertIn("set B's country", self.text)                   # both directions
        self.assertIn("A's country changed after B's attempt", self.text)

    def test_own_country_refused_is_a_failure(self):                  # T-018: migration missing → said, not passed
        self.hole("country:none", "can't set its own country")

    def test_owner_deletes_own_file_from_the_browser(self):           # T-025: deletes go through the engine only
        self.hole("delete:own", "deleted its own photos object from the browser")
        self.assertIn("deleted its own training object from the browser", self.text)
        self.assertNotIn("deleted A's photos object", self.text)       # the other user's files stay refused

    def test_retention_columns_writable(self):                        # T-025
        self.hole("retention", "set closed_at of A's job")
        self.assertIn("set photos_purged_at of B's job", self.text)
        self.assertIn("A's job closed / purged after B's attempts", self.text)


class TestEnginePaths(RlsCheckCase):
    def test_objects_at_the_engines_real_paths(self):                # T-025: the paths the engine really writes
        from cloud.jobs import photo_path, render_path
        from cloud.training import training_path
        self.assertEqual(self.run_check(), 0, self.text)
        u = rls_check.User("A")
        u.id = "11111111-1111-1111-1111-111111111111"
        self.assertEqual(u.key("photos"), f"{u.id}/{photo_path(u.project, u.photo)}")
        self.assertEqual(u.key("renders"), f"{u.id}/{render_path(u.project, u.photo, u.job)}")
        self.assertEqual(u.key("training"), f"{u.id}/{training_path(u.project, u.photo)}")
        deletes = [p for r, m, p in self.fake.calls if r == "authenticated" and m == "DELETE" and "/object/" in p]
        self.assertGreaterEqual(len(deletes), 2 * 3 * 2)              # other's + own, 3 buckets, A and B
        sets = [p for r, m, p in self.fake.calls if m == "PATCH" and p == "/rest/v1/projects"]
        self.assertGreaterEqual(len(sets), 2 * 2 * 2 + 2)             # own + other's, 2 columns, A and B; anon


class TestBenchBucket(RlsCheckCase):
    """T-027 audit fix 3: the DEV-only `bench` bucket is checked as private where it exists, skipped with a note
    where it doesn't (production never gets it)."""

    def test_absent_is_skipped_with_a_note(self):
        self.assertEqual(self.run_check(), 0, self.text)
        self.assertIn("optional bucket bench not in this project – its checks skipped", self.text)
        self.assertFalse(any("/object/" in p and "/bench" in p for _, _, p in self.fake.calls))
        self.assert_clean()

    def test_present_is_checked_and_cleaned_up(self):
        self.assertEqual(self.run_check(bench=True), 0, self.text)
        self.assertIn("optional bucket bench found here", self.text)
        browser = [p for r, _, p in self.fake.calls if r in ("authenticated", "anon") and "/bench/" in p]
        self.assertGreaterEqual(len(browser), 10)                     # download, sign, overwrite … for A, B and anon
        self.assert_clean()

    def test_present_and_readable_from_the_browser_fails(self):
        self.assertEqual(self.run_check(leaks={"bench_open"}, bench=True), 1, self.text)
        self.assertIn("downloaded A's bench object", self.text)
        self.assertIn("read its own bench object", self.text)
        self.assert_clean()

    def test_public_flag_fails(self):
        for b in ("bench", "photos", "training"):
            self.assertEqual(self.run_check(leaks={f"public:{b}"}, bench=True), 1, f"{b}: {self.text}")
            self.assertIn(f"{b} bucket is not private", self.text)
            self.assert_clean()

    def test_bench_sql_is_not_a_production_migration(self):
        root = os.path.dirname(SERVER)
        mig = os.path.join(root, "supabase", "migrations")
        for name in os.listdir(mig):
            with open(os.path.join(mig, name), encoding="utf-8") as f:
                text = f.read().lower()
            self.assertNotIn("'bench'", text, name)                   # "apply all migrations" never makes `bench`
            self.assertNotIn("dev project only", text, name)
        self.assertTrue(os.path.isfile(os.path.join(root, "supabase", "dev-only", "20261219000002_bench_bucket.sql")))

    def test_render_assets_bucket_checked_as_private(self):
        """T-036: the renderer's asset bucket, where it exists, has no browser access at all (like `training`)."""
        self.assertEqual(self.run_check(), 0, self.text)
        self.assertIn("optional bucket render-assets not in this project – its checks skipped", self.text)
        self.assertEqual(self.run_check(render_assets=True), 0, self.text)
        self.assertIn("optional bucket render-assets found here", self.text)
        browser = [p for r, _, p in self.fake.calls if r in ("authenticated", "anon") and "/render-assets/" in p]
        self.assertGreaterEqual(len(browser), 10)
        self.assert_clean()
        self.assertEqual(self.run_check(leaks={"render-assets_open"}, render_assets=True), 1, self.text)
        self.assertIn("read its own render-assets object", self.text)
        self.assert_clean()
        self.assertEqual(self.run_check(leaks={"public:render-assets"}, render_assets=True), 1, self.text)
        self.assertIn("render-assets bucket is not private", self.text)
        self.assert_clean()

    def test_render_assets_migration_private_no_policy(self):
        root = os.path.dirname(SERVER)
        with open(os.path.join(root, "supabase", "migrations", "20261222000001_render_assets_bucket.sql"),
                  encoding="utf-8") as f:
            sql = "\n".join(x for x in f.read().lower().splitlines() if not x.strip().startswith("--"))
        self.assertIn("'render-assets', 'render-assets', false", sql)
        self.assertIn("do update set public = false", sql)
        for bad in ("create policy", "grant ", "public = true", "anon", "authenticated"):
            self.assertNotIn(bad, sql)

    def test_required_bucket_missing_is_inconclusive(self):
        self.fake = FakeSupabaseRls()
        del self.fake.buckets["renders"]
        self.lines = []
        code = rls_check.main(ENV, transport=self.fake.transport(), out=self.lines.append)
        self.assertEqual(code, 2)
        self.assertIn("bucket renders not found", "\n".join(self.lines))


class TestCountryMigrationText(unittest.TestCase):
    """T-018: what supabase/migrations/20261218000001_account_country.sql grants, read from the file (the SQL itself
    first runs when the owner applies it to the dev project; rls_check.py then proves it live)."""

    @classmethod
    def setUpClass(cls):
        import re
        p = os.path.join(os.path.dirname(SERVER), "supabase", "migrations", "20261218000001_account_country.sql")
        with open(p, encoding="utf-8") as f:
            cls.sql = re.sub(r"--[^\n]*", "", f.read())                  # statements only, not the comments
        cls.norm = " ".join(cls.sql.split()).lower()

    def test_column_and_check(self):
        self.assertIn("alter table public.profiles add column if not exists country text;", self.norm)
        self.assertIn("alter table public.profiles add constraint profiles_country_known check (country in ('us', 'il'));",
                      self.norm)
        self.assertNotIn("not null", self.norm)                     # null = not chosen yet

    def test_update_own_row_only(self):
        self.assertIn("create policy profiles_update_own_country on public.profiles for update to authenticated "
                      "using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));", self.norm)

    def test_safe_to_run_twice(self):                                 # T-019 (Vera): every step guarded or idempotent
        n = self.norm
        self.assertIn("add column if not exists country", n)
        self.assertIn("if not exists (select 1 from pg_constraint where conname = 'profiles_country_known' "
                      "and conrelid = 'public.profiles'::regclass) then alter table public.profiles add constraint "
                      "profiles_country_known", n)
        self.assertIn("if not exists (select 1 from pg_policies where schemaname = 'public' and tablename = 'profiles' "
                      "and policyname = 'profiles_update_own_country') then create policy profiles_update_own_country", n)
        self.assertEqual(n.count("add constraint"), 1)
        self.assertEqual(n.count("create policy"), 1)

    def test_only_the_country_column_and_nothing_else(self):
        self.assertIn("grant update (country) on public.profiles to authenticated;", self.norm)
        self.assertEqual(self.norm.count("grant "), 1)
        self.assertEqual(self.norm.count("create policy"), 1)
        for bad in ("anon", "insert", "delete", "for all", "disable row level security", "drop ", "service" + "_role",
                    "security definer", "grant all"):
            self.assertNotIn(bad, self.norm, bad)

    def test_rls_stays_on_for_profiles(self):
        with open(os.path.join(os.path.dirname(SERVER), "supabase", "migrations", "20261214000001_engine_core.sql"),
                  encoding="utf-8") as f:
            core = " ".join(f.read().split()).lower()
        self.assertIn("alter table public.profiles enable row level security;", core)
        self.assertIn("create policy profiles_read_own on public.profiles for select to authenticated", core)


class TestExplicitGrantsMigrationText(unittest.TestCase):
    """T-030 join: every engine function in expected_privileges.json is granted by 20261220000003_explicit_grants.sql,
    and each one from the T-030 migrations (20261220000001 / 000002) is also in its order guard."""

    def test_every_engine_function_granted_and_guarded(self):
        import json
        import re
        mig = os.path.join(os.path.dirname(SERVER), "supabase", "migrations")
        with open(os.path.join(mig, "20261220000003_explicit_grants.sql"), encoding="utf-8") as f:
            sql = " ".join(re.sub(r"--[^\n]*", "", f.read()).split()).lower()
        with open(rls_check.EXPECTED_PRIVILEGES, encoding="utf-8-sig") as f:
            names = {k.split(".", 1)[1].split("(")[0] for k in json.load(f) if k.startswith("function:public.engine_")}
        # T-035: functions made by a migration AFTER 20261220000003 grant in their own file (the file's rule)
        later = {"engine_delete_photo_keep_tries": "20261221000002_photo_delete_keeps_tries.sql"}
        self.assertEqual(len(names), 13)
        self.assertEqual(len(names - set(later)), 12)
        guard = sql.split("do $$", 1)[1].split("end $$", 1)[0]
        for t030 in ("20261220000001_reserve_v2_env_caps.sql", "20261220000002_pilot_invites.sql"):
            with open(os.path.join(mig, t030), encoding="utf-8") as f:
                made = set(re.findall(r"create or replace function public\.(engine_\w+)\(", f.read().lower()))
            for name in made - {"engine_reserve"}:          # engine_reserve: same signature as before, granted above
                self.assertIn(f"to_regprocedure('public.{name}(", guard, name)
        for name in names - set(later):
            self.assertIn(f"grant execute on function public.{name}(", sql, name)
            self.assertTrue(re.search(rf"grant execute on function public\.{name}\([^;]*\) to service_role;", sql), name)
        for name, fname in later.items():
            self.assertIn(name, names)
            with open(os.path.join(mig, fname), encoding="utf-8") as f:
                own = " ".join(re.sub(r"--[^\n]*", "", f.read()).split()).lower()
            self.assertIn(f"create or replace function public.{name}(", own, name)
            self.assertTrue(re.search(rf"grant execute on function public\.{name}\([^;]*\) to service_role;", own), name)
            self.assertTrue(re.search(rf"revoke all on function public\.{name}\([^;]*\) from public, anon, authenticated;",
                                      own), name)
            self.assertNotRegex(own, rf"grant [^;]* on function public\.{name}\([^;]*\) to (public|anon|authenticated)")
        # every engine function any migration makes is in the expected matrix (none forgotten)
        made_all = set()
        for fname in os.listdir(mig):
            with open(os.path.join(mig, fname), encoding="utf-8") as f:
                made_all |= set(re.findall(r"create or replace function public\.(engine_\w+)\(", f.read().lower()))
        self.assertEqual(made_all - names, set())


class TestNoFalsePass(RlsCheckCase):
    def test_broken_token_is_inconclusive_not_a_pass(self):           # finding 2
        for who in ("A", "B"):
            code = self.run_check(leaks={f"bad_token:{who}"})
            self.assertEqual(code, 2, self.text)
            self.assertIn(f"user {who}'s login token does not work", self.text)
            self.assertNotIn("RLS check OK", self.text)
            self.assert_clean()

    def test_cleanup_failure_is_reported(self):
        code = self.run_check(leaks={"admin_delete_fails"})
        self.assertEqual(code, 3, self.text)
        self.assertIn("cleanup incomplete", self.text)
        self.assertIn("auth user", self.text)


class TestRefusesToRun(RlsCheckCase):
    def test_needs_development(self):
        for env in ({**ENV, "RULER_ENV": "production"}, {k: v for k, v in ENV.items() if k != "RULER_ENV"}):
            self.assertEqual(self.run_check(env=env), 2)
            self.assertIn("RULER_ENV", self.text)
            self.assertEqual(self.fake.calls, [])

    def test_refuses_production_project(self):
        env = {**ENV, "SUPABASE_URL": "https://tndwcjvgmrhxysfatpii.supabase.co"}
        self.assertEqual(self.run_check(env=env), 2)
        self.assertIn("production", self.text)
        self.assertEqual(self.fake.calls, [])

    def test_missing_variables_named_not_valued(self):
        env = {**ENV, "SUPABASE_SECRET_KEY": ""}
        self.assertEqual(self.run_check(env=env), 2)
        self.assertIn("SUPABASE_SECRET_KEY", self.text)
        self.assertNotIn(ENV["SUPABASE_ANON_KEY"], self.text)
        self.assertEqual(self.fake.calls, [])


class PrivilegeMatrixCase(unittest.TestCase):
    """T-030: `rls_check.py privileges` – fake matrices only ($0, no network)."""

    def setUp(self):
        import copy
        import json
        import tempfile
        with open(rls_check.EXPECTED_PRIVILEGES, encoding="utf-8") as f:
            self.raw = json.load(f)
        self.expected = rls_check.normalize_matrix(self.raw)
        self.actual = copy.deepcopy({k: v for k, v in self.raw.items() if not k.startswith("_")})
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.json = json

    def run_file(self, data):
        path = os.path.join(self.tmp.name, "matrix.json")
        with open(path, "w", encoding="utf-8") as f:
            self.json.dump(data, f)
        lines = []
        code = rls_check.privileges_main(path, out=lines.append)
        return code, "\n".join(lines)

    def test_expected_file_is_dev_matrix(self):
        fn = "function:public.engine_save_map(uuid,uuid,text,jsonb,integer)"
        self.assertEqual(self.expected[fn]["service_role"], {"EXECUTE"})
        self.assertEqual(self.expected["table:public.photos"]["authenticated"], {"SELECT", "REFERENCES", "TRIGGER"})
        self.assertEqual(self.expected["column:public.profiles.country"]["authenticated"], {"UPDATE"})
        self.assertTrue(all(not privs for o, roles in self.expected.items() for r, privs in roles.items()
                            if r == "anon" and o != "schema:public"), "anon may only have USAGE on schema public")
        self.assertTrue(all(not any(roles.values()) for o, roles in self.expected.items()
                            if o.split(":")[1].split(".")[0] in ("billing", "access")))
        self.assertIn("table:access.invites", self.expected)
        engine = [o for o in self.expected if o.startswith("function:public.engine_")]
        self.assertEqual(len(engine), 13)       # 6 earlier + 2 reserve v2 (20261220000001) + 4 invites (20261220000002)
        #                                         + 1 photo delete keeps tries (T-035, 20261221000002)
        self.assertIn("function:public.engine_delete_photo_keep_tries(uuid,uuid,integer,boolean)", engine)
        self.assertTrue(all(self.expected[o]["service_role"] == {"EXECUTE"} and not self.expected[o]["anon"]
                            and not self.expected[o]["authenticated"] for o in engine))

    def test_equal_passes(self):
        code, text = self.run_file(self.actual)
        self.assertEqual(code, 0, text)
        self.assertIn("privilege check OK", text)

    def test_utf8_bom_file_passes(self):    # PowerShell `Set-Content -Encoding utf8` writes a BOM
        path = os.path.join(self.tmp.name, "matrix_bom.json")
        with open(path, "wb") as f:
            f.write(b"\xef\xbb\xbf" + self.json.dumps(self.actual).encode("utf-8"))
        lines = []
        self.assertEqual(rls_check.privileges_main(path, out=lines.append), 0, lines)
        self.assertIn("privilege check OK", "\n".join(lines))
        self.actual["table:public.photos"]["anon"] = ["SELECT"]          # a BOM file is still compared, not waved through
        with open(path, "wb") as f:
            f.write(b"\xef\xbb\xbf" + self.json.dumps(self.actual).encode("utf-8"))
        self.assertEqual(rls_check.privileges_main(path, out=lines.append), 1)

    def test_connector_row_shape_passes(self):
        code, text = self.run_file([{"matrix": self.actual}])
        self.assertEqual(code, 0, text)

    def test_missing_grant_fails(self):     # production before the migration: service_role can't run the engine
        self.actual["table:public.jobs"]["authenticated"] = ["REFERENCES", "TRIGGER"]
        self.actual["function:public.engine_settle(uuid,numeric,boolean)"]["service_role"] = []
        code, text = self.run_file(self.actual)
        self.assertEqual(code, 1)
        self.assertIn("- table:public.jobs / authenticated: missing SELECT", text)
        self.assertIn("- function:public.engine_settle(uuid,numeric,boolean) / service_role: missing EXECUTE", text)

    def test_extra_anon_grant_fails(self):
        self.actual["table:public.photos"]["anon"] = ["SELECT"]
        code, text = self.run_file(self.actual)
        self.assertEqual(code, 1)
        self.assertIn("+ table:public.photos / anon: unexpected SELECT", text)

    def test_extra_billing_grant_fails(self):
        self.actual["table:billing.ledger"]["service_role"] = ["SELECT"]
        self.actual["schema:billing"]["authenticated"] = ["USAGE"]
        code, text = self.run_file(self.actual)
        self.assertEqual(code, 1)
        self.assertIn("billing.ledger / service_role: unexpected SELECT", text)
        self.assertIn("schema:billing / authenticated: unexpected USAGE", text)

    def test_new_or_missing_object_fails(self):
        self.actual["table:public.invites"] = {"anon": [], "authenticated": [], "service_role": []}
        del self.actual["column:public.profiles.country"]
        code, text = self.run_file(self.actual)
        self.assertEqual(code, 1)
        self.assertIn("+ table:public.invites: object not in expected_privileges.json", text)
        self.assertIn("- column:public.profiles.country: object missing", text)

    def test_rls_auto_enable_revoke_allowed_only_there(self):
        self.actual["function:public.rls_auto_enable()"]["service_role"] = []
        code, text = self.run_file(self.actual)
        self.assertEqual(code, 0, text)
        self.actual["function:public.rls_auto_enable()"]["anon"] = ["EXECUTE"]
        code, text = self.run_file(self.actual)
        self.assertEqual(code, 1)

    def test_unreadable_matrix_is_not_a_pass(self):
        code, text = self.run_file({"table:public.jobs": {"anon": []}})
        self.assertEqual(code, 2)
        code, text = self.run_file([])
        self.assertEqual(code, 2)

    def test_sql_is_read_only(self):
        sql = rls_check.PRIVILEGE_SQL.lower()
        for word in ("insert ", "update ", "delete ", "grant ", "revoke ", "create ", "drop ", "alter "):
            body = sql.replace("'insert'", "").replace("'update'", "").replace("'delete'", "")
            self.assertNotIn(word, body.split("\n", 1)[1])
        for fn in ("has_schema_privilege", "has_table_privilege", "has_sequence_privilege", "has_function_privilege"):
            self.assertIn(fn, sql)


if __name__ == "__main__":
    unittest.main()
