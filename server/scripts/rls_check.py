"""Cross-user check against a REAL Supabase DEVELOPMENT project (app-CLAUDE §4). Run after the migrations are applied
to the dev project; later on every push (CI, with the values as CI secrets – owner's setup).

What it does (T-006, rewritten after the qa-auditor FAIL of 2026-12-14, findings 1–4):
  1. Makes two throwaway test users (A, B) with the admin API (secret key), signs both in with the publishable
     (anon) key and seeds one complete set of rows (profile, project, photo, map version, job) and one object in each
     bucket (`photos`, `renders`, `training`, and `bench` where that DEV-only bucket exists) per user, as the engine
     would (secret key). Every bucket must be private; a missing `bench` is skipped with a note (T-027).
  2. Proves each login token works before trusting any "refused": `GET /auth/v1/user` answers with that user's id,
     the user reads its own rows in every table (all rows carry only its own user_id) and its own photo / render
     (download, signed URL, folder list). If that fails the run is INCONCLUSIVE (exit 2), never a pass.
  3. Both directions (A against B, B against A) and anon (not logged in):
     - reads of the other user's rows come back empty;
     - inserts with complete, valid rows (own and the other's), updates and deletes → 401/403 only;
     - T-047 (migration 20261223000002): `feedback` is one of the tables above too, with its one browser write: a
       user inserts its OWN note (positive control: the insert policy exists); a note with the other user's id (or
       from anon) is refused, and every update / delete is refused, own row or the other's;
     - T-056 (migration 20261223000003): `quote_pins` (the price-screen code, hashed) is engine only: no read of the own
       row or the other's, no insert / update / delete, by a user or anon;
     - T-042 (migration 20261223000001): `kitchens` is one of the tables above too (own rows read only; every browser
       insert / update / delete refused, own row or the other's);
     - T-040 (migration 20261222000002): `business_profiles` is one of the tables above (own row read only; every
       browser insert / update / delete refused, own row or the other's);
     - T-018 (migration 20261218000001): the one browser write – a user sets its OWN profile's `country` (and nothing
       else); the other user's country can't be changed (refused or 0 rows, checked with the secret key), nor by anon;
     - every engine_* function, called with correctly typed arguments → 401/403 only (404 = wrong signature =
       the check itself is broken → failure);
     - schema `billing` is unreachable;
     - T-030 (migration 20261220000002): the pilot invite list `access.invites` (emails) is unreachable – schema
       `access` refused, and no `invites` table in the public API; engine_access / engine_may_upload_raw / engine_mark_invite_delete /
       engine_forget_invite →
       401/403 only (D-196: the raw_upload_allowed flag sits on the same invite rows);
     - the other user's objects: no download, no signed URL, nothing in a folder list, no overwrite, no delete;
       nobody (not even the owner) can write to a bucket or read `training`; no public URLs;
     - T-025: objects sit at the engine's real paths (photos `<uid>/<job>/<photo>/work.jpg`, renders
       `.../render-<job id>.jpg`, training `<uid>/<job>/<photo>.jpg`); the owner can't delete even its OWN objects
       (deleting a photo or a job goes through the engine API, which checks the owner); nobody can set a job's
       `closed_at` / `photos_purged_at` (the retention clock, migration 20261219000001), own or other's.
  4. Deletes the test rows, files and users (also after a failure). Anything it could not delete is named by id.

Environment (names only; the owner sets the values, the script never prints them):
  RULER_ENV=development, SUPABASE_URL, SUPABASE_ANON_KEY, SUPABASE_SECRET_KEY
  optional: RLS_TEST_EMAIL_DOMAIN (default example.com) if the project's Auth refuses that domain
Refuses to run against the production project or without RULER_ENV=development.
Run from server/:  .venv/Scripts/python scripts/rls_check.py
Exit: 0 = every cross-user access refused · 1 = something got through (or an unexpected answer) · 2 = refused to run /
setup failed / inconclusive · 3 = checks passed but cleanup left something behind.

Privilege matrix (T-030, go-live step 3 QA): `rls_check.py privileges-sql` prints one read-only SELECT;
`rls_check.py privileges MATRIX.json` compares its output with `scripts/expected_privileges.json` (= DEV, evidence
reviews/2026-12-20_step3_db_evidence.md §7b). Why a file and not a live read: this script reaches Supabase only through
the REST API (PostgREST / Auth / Storage with the project keys), which can't run SQL, and `has_*_privilege` needs SQL;
an RPC helper would be a new function with its own grants (the very thing being checked) and the venv has no Postgres
driver (new package = owner tap). So the owner / CTO runs the SELECT on the project (SQL editor or Supabase connector,
read-only, works for production too) and saves the JSON result; this mode needs no keys and no network.
The matrix: roles anon / authenticated / service_role × every schema, table, sequence and function in `public`,
`billing` and `access` (+ every explicit column grant). ANY difference fails (exit 1) with a diff; the only allowance is EXECUTE on
public.rls_auto_enable() for service_role (revoked by the owner on production). Exit 2 = file unreadable / not a matrix.
"""
import json
import os
import secrets
import sys
import uuid
from urllib.parse import quote, urlsplit

import httpx

PRODUCTION_REF = "tndwcjvgmrhxysfatpii"          # Ruler-Kitchens = production (D-107): never touched by this script
TABLES = ("profiles", "projects", "photos", "map_versions", "jobs", "business_profiles",   # T-040: business_profiles
          "kitchens",                                                                     # T-042: kitchens
          "feedback")                                                                     # T-047: feedback
# T-047: tables where a logged-in user may INSERT its OWN rows (and nothing else): the own insert must work (positive
# control), the other user's row must be refused
OWN_INSERT = ("feedback",)
# T-056 (migration 20261223000003): engine-only tables – no browser grant and no policy. Seeded with the secret key; every
# browser read (own row or the other's) comes back refused or empty and every insert / update / delete is refused.
ENGINE_ONLY = ("quote_pins",
               "sim_leads")          # T-073 (migration 20261224000001): simulator leads, user_id = a visitor's pseudonymous id
BUCKETS = ("photos", "renders", "training")
BROWSER_BUCKETS = ("photos", "renders")         # the owner may read these with a login token; `training`: nobody
# Private buckets that exist only in some projects (T-027 audit fix 3): checked like `training` (nobody from the browser)
# where the bucket exists, skipped with a note where it doesn't. `bench` = Yuval's blurred bench photos, DEV only
# (supabase/dev-only/20261219000002_bench_bucket.sql; never applied to production).
# `render-assets` = the renderer's colour library + textures (T-036, migration 20261222000001_render_assets_bucket.sql):
# engine secret key only, no browser access; optional here until that migration is applied in the project checked.
OPTIONAL_BUCKETS = ("bench", "render-assets")
OPTIONAL_NOTES = {"bench": "dev-only, never on production",
                  "render-assets": "migration 20261222000001_render_assets_bucket not applied here yet"}
DENIED = (401, 403)                              # PostgREST: 42501 permission denied (401 for anon, 403 logged in)
OBJ_BYTES = b"rls-check synthetic bytes, not an image"
UPDATES = {"profiles": {"lang": "en"}, "projects": {"title": "rls-check"}, "photos": {"small_override": True},
           "map_versions": {"source": "edit"}, "jobs": {"attempts": 0}, "business_profiles": {"name": "rls-check"},
           "kitchens": {"doc": {"rls_check": True}}, "feedback": {"text": "rls-check changed"}}


# ---------------------------------------------------------------- privilege matrix (T-030)
ROLES = ("anon", "authenticated", "service_role")
EXPECTED_PRIVILEGES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "expected_privileges.json")
# (object, role, privilege) that may differ from the expected file in either direction, nothing else.
ALLOWED_DIFFERENCES = {("function:public.rls_auto_enable()", "service_role", "EXECUTE")}

PRIVILEGE_SQL = """-- rls_check.py privileges-sql (T-030): read-only; save the `matrix` value as JSON
with r(role) as (values ('anon'::name), ('authenticated'::name), ('service_role'::name)),
s as (select oid, nspname from pg_namespace where nspname in ('public', 'billing', 'access')),
objs as (
  select 'schema:' || s.nspname as obj, r.role,
         array(select p from unnest(array['USAGE', 'CREATE']) p where has_schema_privilege(r.role, s.oid, p)) as privs
  from s cross join r
  union all
  select 'table:' || s.nspname || '.' || c.relname, r.role,
         array(select p from unnest(array['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER']) p
               where has_table_privilege(r.role, c.oid, p))
  from pg_class c join s on s.oid = c.relnamespace cross join r where c.relkind in ('r', 'p', 'v', 'm', 'f')
  union all
  select 'sequence:' || s.nspname || '.' || c.relname, r.role,
         array(select p from unnest(array['USAGE', 'SELECT', 'UPDATE']) p where has_sequence_privilege(r.role, c.oid, p))
  from pg_class c join s on s.oid = c.relnamespace cross join r where c.relkind = 'S'
  union all
  select 'function:' || s.nspname || '.' || f.proname || '(' || replace(oidvectortypes(f.proargtypes), ', ', ',') || ')',
         r.role, array(select 'EXECUTE' where has_function_privilege(r.role, f.oid, 'EXECUTE'))
  from pg_proc f join s on s.oid = f.pronamespace cross join r
  union all
  select 'column:' || s.nspname || '.' || c.relname || '.' || a.attname, r.role,
         array(select distinct x.privilege_type from aclexplode(a.attacl) x
               where x.grantee = (select oid from pg_roles where rolname = r.role) order by 1)
  from pg_attribute a join pg_class c on c.oid = a.attrelid join s on s.oid = c.relnamespace cross join r
  where a.attacl is not null and a.attnum > 0 and not a.attisdropped
)
select jsonb_object_agg(obj, roles) as matrix
from (select obj, jsonb_object_agg(role, to_jsonb(privs)) as roles from objs group by obj) t;"""


def normalize_matrix(data) -> dict:
    """{object: {role: set(privileges)}} from the SELECT's result in any of the shapes a tool saves it in: the matrix
    itself, {"matrix": ...}, [{"matrix": ...}] or the matrix as a JSON string. Keys starting with "_" are notes."""
    if isinstance(data, list) and len(data) == 1:
        data = data[0]
    if isinstance(data, dict) and set(k for k in data if not k.startswith("_")) == {"matrix"}:
        data = data["matrix"]
    if isinstance(data, str):
        data = json.loads(data)
    if not isinstance(data, dict):
        raise ValueError("not a privilege matrix (expected a JSON object of object -> role -> privileges)")
    out = {}
    for obj, roles in data.items():
        if obj.startswith("_"):
            continue
        if not isinstance(roles, dict) or set(roles) != set(ROLES):
            raise ValueError(f"{obj}: needs exactly the roles {', '.join(ROLES)}")
        for role, privs in roles.items():
            if not isinstance(privs, list) or not all(isinstance(p, str) for p in privs):
                raise ValueError(f"{obj} / {role}: privileges must be a list of names")
        out[obj] = {role: {p.upper() for p in privs} for role, privs in roles.items()}
    if not out:
        raise ValueError("empty privilege matrix")
    return out


def compare_privileges(expected: dict, actual: dict, allowed=ALLOWED_DIFFERENCES) -> list[str]:
    """Every difference as one line ('+' = granted but not expected, '-' = expected but missing); [] = equal."""
    diff = []
    for obj in sorted(set(expected) | set(actual)):
        if obj not in actual:
            diff.append(f"- {obj}: object missing from the project")
            continue
        if obj not in expected:
            granted = ", ".join(f"{r} {'/'.join(sorted(actual[obj][r]))}" for r in ROLES if actual[obj][r]) or "no grants"
            diff.append(f"+ {obj}: object not in expected_privileges.json ({granted})")
            continue
        for role in ROLES:
            want, have = expected[obj][role], actual[obj][role]
            extra = sorted(p for p in have - want if (obj, role, p) not in allowed)
            missing = sorted(p for p in want - have if (obj, role, p) not in allowed)
            if extra:
                diff.append(f"+ {obj} / {role}: unexpected {', '.join(extra)}")
            if missing:
                diff.append(f"- {obj} / {role}: missing {', '.join(missing)}")
    return diff


def privileges_main(path, expected_path=EXPECTED_PRIVILEGES, out=print) -> int:
    try:
        with open(expected_path, encoding="utf-8-sig") as f:   # a BOM (PowerShell Set-Content -Encoding utf8) is fine
            expected = normalize_matrix(json.load(f))
    except (OSError, ValueError) as e:
        out(f"privilege check not run: expected file unreadable ({type(e).__name__}: {e})")
        return 2
    try:
        if path == "-":
            actual = normalize_matrix(json.load(sys.stdin))
        else:
            with open(path, encoding="utf-8-sig") as f:
                actual = normalize_matrix(json.load(f))
    except (OSError, ValueError) as e:
        out(f"privilege check not run: matrix file unreadable ({type(e).__name__}: {e})")
        return 2
    diff = compare_privileges(expected, actual)
    if diff:
        out(f"privilege check FAILED: {len(diff)} difference(s) from expected_privileges.json "
            f"(+ = extra grant / object, - = missing):\n  " + "\n  ".join(diff))
        return 1
    out(f"privilege check OK: {len(actual)} objects x {len(ROLES)} roles equal to expected_privileges.json")
    return 0


class Refused(Exception):
    """Config / setup problem or an unproven token: exit 2. Messages name variables, never values."""


def settings(env) -> tuple[str, str, str, str]:
    if env.get("RULER_ENV") != "development":
        raise Refused("RULER_ENV must be 'development' (this script creates and deletes test users)")
    missing = [n for n in ("SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SECRET_KEY") if not env.get(n)]
    if missing:
        raise Refused(f"missing environment variable(s): {', '.join(missing)}")
    url = env["SUPABASE_URL"].strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise Refused("SUPABASE_URL is not a URL")
    if PRODUCTION_REF in url.lower():
        raise Refused("SUPABASE_URL is the production project – refused (dev project only, D-107)")
    if env["SUPABASE_ANON_KEY"] == env["SUPABASE_SECRET_KEY"]:
        raise Refused("SUPABASE_ANON_KEY and SUPABASE_SECRET_KEY are the same value")
    domain = env.get("RLS_TEST_EMAIL_DOMAIN") or "example.com"
    return url, env["SUPABASE_ANON_KEY"], env["SUPABASE_SECRET_KEY"], domain


def _key_headers(key: str) -> dict:
    h = {"apikey": key}
    if key.startswith("eyJ"):                    # legacy JWT-shaped keys also go in Authorization
        h["Authorization"] = f"Bearer {key}"
    return h


class User:
    def __init__(self, name):
        self.name, self.id, self.email = name, None, None
        self.password = secrets.token_urlsafe(24)
        self.http: httpx.Client | None = None
        self.project, self.photo, self.job = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())

    def key(self, bucket) -> str:
        """The engine's real object paths (cloud/jobs.py photo_path / render_path, cloud/training.py)."""
        return {"photos": f"{self.id}/{self.project}/{self.photo}/work.jpg",
                "renders": f"{self.id}/{self.project}/{self.photo}/render-{self.job}.jpg",
                "training": f"{self.id}/{self.project}/{self.photo}.jpg",
                "bench": f"{self.id}/{self.project}/{self.photo}.jpg",
                "render-assets": f"{self.id}/{self.project}/{self.photo}.jpg"}[bucket]

    def own_delete_key(self, bucket) -> str:
        """A second object of the owner (T-025): the owner tries to delete it from the browser."""
        return f"{self.id}/{self.project}/{self.photo}/render-rls-check-own-delete.jpg" if bucket in BROWSER_BUCKETS \
            else f"{self.id}/{self.project}/rls-check-own-delete.jpg"


class RlsCheck:
    def __init__(self, url, anon, secret, *, email_domain="example.com", transport=None, out=print):
        self.url, self.anon, self.out, self.email_domain = url, anon, out, email_domain
        mk = lambda headers: httpx.Client(base_url=url, headers=headers, timeout=20, transport=transport)
        self._mk = mk
        self.admin = mk(_key_headers(secret))
        self.nobody = mk({"apikey": anon})
        self.a, self.b = User("A"), User("B")
        self.fails: list[str] = []
        self.passed = 0
        self.extra_keys: set[tuple[str, str]] = set()   # objects a write attempt might have created
        self.buckets: list[str] = list(BUCKETS)         # + each OPTIONAL_BUCKETS one that exists here (find_buckets)

    # ------------------------------------------------------------ helpers
    def expect(self, ok: bool, label: str):
        if ok:
            self.passed += 1
        else:
            self.fails.append(label)

    @staticmethod
    def _body(r):
        try:
            return r.json()
        except ValueError:
            return None

    def _rows(self, r) -> list | None:
        body = self._body(r)
        return body if isinstance(body, list) else None

    def _obj(self, r) -> dict:
        body = self._body(r)
        return body if isinstance(body, dict) else {}

    def _denied(self, r, label):
        self.expect(r.status_code in DENIED, f"{label}: HTTP {r.status_code}, expected 401/403")

    # ------------------------------------------------------------ setup
    def find_buckets(self):
        """Every bucket must be private (public = false). A required bucket missing = setup problem; an optional one
        (OPTIONAL_BUCKETS) missing = its checks skipped, with a note."""
        for b in (*BUCKETS, *OPTIONAL_BUCKETS):
            r = self.admin.get(f"/storage/v1/bucket/{b}")
            body = self._obj(r)
            if r.status_code == 200:
                self.expect(body.get("public") is False, f"{b} bucket is not private (public flag set or missing)")
                if b in OPTIONAL_BUCKETS:
                    self.buckets.append(b)
                    self.out(f"note: optional bucket {b} found here – checked as private (no browser access)")
            elif r.status_code in (400, 404) and "404" in str(body.get("statusCode", r.status_code)):
                if b not in OPTIONAL_BUCKETS:
                    raise Refused(f"bucket {b} not found – migrations applied?")
                self.out(f"note: optional bucket {b} not in this project – its checks skipped ({OPTIONAL_NOTES[b]})")
            else:
                raise Refused(f"could not look up bucket {b} (HTTP {r.status_code}) – INCONCLUSIVE")

    def setup(self):
        self.find_buckets()
        for u in (self.a, self.b):
            u.email = f"rls-check-{u.name.lower()}-{secrets.token_hex(6)}@{self.email_domain}"
            r = self.admin.post("/auth/v1/admin/users",
                                json={"email": u.email, "password": u.password, "email_confirm": True})
            if r.status_code not in (200, 201):
                raise Refused(f"could not create test user {u.name} (HTTP {r.status_code}) – is SUPABASE_SECRET_KEY "
                              f"the secret key of this project? (email domain refused? set RLS_TEST_EMAIL_DOMAIN)")
            body = self._obj(r)
            try:
                u.id = str(uuid.UUID(str(body.get("id") or (body.get("user") or {}).get("id"))))
            except ValueError:
                raise Refused(f"admin API gave no id for test user {u.name}")
            r = self.nobody.post("/auth/v1/token", params={"grant_type": "password"},
                                 json={"email": u.email, "password": u.password})
            token = self._obj(r).get("access_token") if r.status_code == 200 else None
            if not token:
                raise Refused(f"test user {u.name} could not sign in (HTTP {r.status_code}) – email sign-in enabled?")
            u.http = self._mk({"apikey": self.anon, "Authorization": f"Bearer {token}"})
        for u in (self.a, self.b):
            self._seed(u)

    def _row(self, table, owner: User, new=False) -> dict:
        """A complete, valid row for `table` owned by `owner` (foreign keys point at owner's seeded rows)."""
        n = lambda v: str(uuid.uuid4()) if new else v
        return {
            "profiles": {"user_id": owner.id, "tz": "UTC", "lang": "en"},
            "projects": {"id": n(owner.project), "user_id": owner.id, "title": "rls-check", "training_consent": False,
                         "job_number": 99 if new else 1},
            "photos": {"id": n(owner.photo), "user_id": owner.id, "project_id": owner.project, "width": 1600,
                       "height": 1200, "small_override": False, "request_id": str(uuid.uuid4())},
            "map_versions": {"photo_id": owner.photo, "user_id": owner.id, "version": 99 if new else 1,
                             "source": "edit", "map": {"rls_check": True}},
            "jobs": {"id": n(owner.job), "user_id": owner.id, "kind": "render", "request_id": str(uuid.uuid4()),
                     "fingerprint": "rls-check", "photo_id": owner.photo, "params": {}, "status": "done"},
            # T-040 (migration 20261222000002): one row per account, keyed by the profile
            "business_profiles": {"user_id": owner.id, "name": "rls-check", "phone": "000", "tax_id": "000"},
            # T-042 (migration 20261223000001): versioned per job, like map_versions
            "kitchens": {"project_id": owner.project, "user_id": owner.id, "version": 99 if new else 1,
                         "doc": {"rls_check": True}},
            # T-047 (migration 20261223000002): a note; each new one has its own client id (unique per user)
            "feedback": {"user_id": owner.id, "client_id": f"rls-check-{uuid.uuid4()}", "screen": "rls-check",
                         "text": "rls-check synthetic note", "project_id": owner.project},
        }[table]

    def _engine_row(self, table, owner: User) -> dict:
        """T-056: a valid row of an engine-only table (synthetic: a hash of nothing, never a real code)."""
        return {"quote_pins": {"user_id": owner.id, "algo": "pbkdf2-sha256", "salt": secrets.token_hex(16),
                               "hash": secrets.token_hex(32), "iterations": 1},
                # T-073: a synthetic lead (no real name or contact)
                "sim_leads": {"user_id": owner.id, "maker": "rls-check", "request_id": str(uuid.uuid4()),
                              "first_name": "rls-check", "contact": "rls-check@example.invalid", "contact_kind": "email",
                              "region": "centre", "privacy_consent": True, "consent_version": "rls-check"}}[table]

    def _seed(self, u: User):
        for t in TABLES:
            r = self.admin.post(f"/rest/v1/{t}", json=self._row(t, u), headers={"Prefer": "return=minimal"})
            if r.status_code not in (200, 201):
                raise Refused(f"could not seed {t} for user {u.name} (HTTP {r.status_code}) – migrations applied?")
        for t in ENGINE_ONLY:                                   # T-056: positive control = the secret key reads it back
            r = self.admin.post(f"/rest/v1/{t}", json=self._engine_row(t, u), headers={"Prefer": "return=minimal"})
            if r.status_code not in (200, 201):
                raise Refused(f"could not seed {t} for user {u.name} (HTTP {r.status_code}) – migrations "
                              f"20261223000003 / 20261224000001 applied?")
            r = self.admin.get(f"/rest/v1/{t}", params={"select": "user_id", "user_id": f"eq.{u.id}"})
            if r.status_code != 200 or len(self._rows(r) or []) != 1:
                raise Refused(f"the secret key can't read back {t} of user {u.name} (HTTP {r.status_code}) – INCONCLUSIVE")
        for b in self.buckets:
            for key in (u.key(b), u.own_delete_key(b)):
                r = self.admin.post(f"/storage/v1/object/{b}/{quote(key)}", content=OBJ_BYTES,
                                    headers={"Content-Type": "image/jpeg", "x-upsert": "true"})
                if r.status_code not in (200, 201):
                    raise Refused(f"could not upload to bucket {b} for user {u.name} (HTTP {r.status_code}) – "
                                  f"buckets made?")

    # ------------------------------------------------------------ 1. the tokens work (positive control)
    def prove_tokens(self):
        for u in (self.a, self.b):
            r = u.http.get("/auth/v1/user")
            if r.status_code != 200 or self._obj(r).get("id") != u.id:
                raise Refused(f"user {u.name}'s login token does not work (HTTP {r.status_code}): every 'refused' "
                              f"below would mean nothing – run INCONCLUSIVE")
            for t in TABLES:
                r = u.http.get(f"/rest/v1/{t}", params={"select": "*"})
                rows = self._rows(r)
                if r.status_code != 200 or not rows:
                    raise Refused(f"user {u.name} can't read its own {t} (HTTP {r.status_code}) – read policy or "
                                  f"token broken: INCONCLUSIVE")
                self.expect(all(x.get("user_id") == u.id for x in rows), f"{u.name} sees rows of another user in {t}")
            for b in BROWSER_BUCKETS:
                key = u.key(b)
                r = u.http.get(f"/storage/v1/object/authenticated/{b}/{quote(key)}")
                if r.status_code != 200:
                    raise Refused(f"user {u.name} can't download its own {b} object (HTTP {r.status_code}): "
                                  f"storage read policy too strict or token broken – INCONCLUSIVE")
                r = u.http.post(f"/storage/v1/object/sign/{b}/{quote(key)}", json={"expiresIn": 60})
                if r.status_code != 200:
                    raise Refused(f"user {u.name} can't sign its own {b} object (HTTP {r.status_code}) – INCONCLUSIVE")
                r = u.http.post(f"/storage/v1/object/list/{b}", json={"prefix": f"{u.id}/", "limit": 100})
                if r.status_code != 200 or not self._rows(r):
                    raise Refused(f"user {u.name} can't list its own {b} folder (HTTP {r.status_code}) – INCONCLUSIVE")

    # ------------------------------------------------------------ 2. tables
    def check_tables(self, who: str, c: httpx.Client, me: User | None, other: User):
        for t in TABLES:
            r = c.get(f"/rest/v1/{t}", params={"select": "*", "user_id": f"eq.{other.id}"})
            rows = self._rows(r)
            if me is None:                                   # anon: no grant at all, or an empty answer
                self.expect(r.status_code in DENIED or (r.status_code == 200 and rows == []),
                            f"{who} read {other.name}'s {t} (HTTP {r.status_code}, {len(rows or [])} rows)")
            else:
                self.expect(r.status_code == 200 and rows == [],
                            f"{who} read {other.name}'s {t} (HTTP {r.status_code}, {len(rows or [])} rows)")
            for owner in ([me] if me else []) + [other]:
                r = c.post(f"/rest/v1/{t}", json=self._row(t, owner, new=True), headers={"Prefer": "return=minimal"})
                if t in OWN_INSERT and owner is me:          # T-047: the one allowed write (positive control)
                    self.expect(r.status_code in (200, 201),
                                f"{who} can't insert its own row into {t} (HTTP {r.status_code}) – insert policy or "
                                f"grant missing (migration 20261223000002 applied?)")
                else:
                    self._denied(r, f"{who} insert into {t} (row of {owner.name})")
                r = c.patch(f"/rest/v1/{t}", params={"user_id": f"eq.{owner.id}"}, json=UPDATES[t],
                            headers={"Prefer": "return=representation"})
                self._denied(r, f"{who} update {t} (rows of {owner.name})")
                r = c.delete(f"/rest/v1/{t}", params={"user_id": f"eq.{owner.id}"},
                             headers={"Prefer": "return=representation"})
                self._denied(r, f"{who} delete from {t} (rows of {owner.name})")
        self.check_engine_only(who, c, me, other)
        for t in ("ledger", "limits", "alerts"):
            r = c.get(f"/rest/v1/{t}", params={"select": "*"}, headers={"Accept-Profile": "billing"})
            self.expect(r.status_code >= 400, f"{who} reached billing.{t} (HTTP {r.status_code})")
        self.check_invites(who, c)

    def check_engine_only(self, who: str, c: httpx.Client, me: User | None, other: User):
        """T-056: engine-only tables – nothing from the browser, not even the own row."""
        for t in ENGINE_ONLY:
            for owner in ([me] if me else []) + [other]:
                r = c.get(f"/rest/v1/{t}", params={"select": "*", "user_id": f"eq.{owner.id}"})
                rows = self._rows(r)
                self.expect(r.status_code in DENIED or (r.status_code == 200 and rows == []),
                            f"{who} read {owner.name}'s {t} (HTTP {r.status_code}, {len(rows or [])} rows)")
                r = c.post(f"/rest/v1/{t}", json=self._engine_row(t, owner), headers={"Prefer": "return=minimal"})
                self._denied(r, f"{who} insert into {t} (row of {owner.name})")
                r = c.patch(f"/rest/v1/{t}", params={"user_id": f"eq.{owner.id}"}, json={"fails": 0},
                            headers={"Prefer": "return=representation"})
                self._denied(r, f"{who} update {t} (rows of {owner.name})")
                r = c.delete(f"/rest/v1/{t}", params={"user_id": f"eq.{owner.id}"},
                             headers={"Prefer": "return=representation"})
                self._denied(r, f"{who} delete from {t} (rows of {owner.name})")
            r = c.get(f"/rest/v1/{t}", params={"select": "*"})
            rows = self._rows(r)
            self.expect(r.status_code in DENIED or (r.status_code == 200 and rows == []),
                        f"{who} listed {t} (HTTP {r.status_code}, {len(rows or [])} rows)")

    def check_invites(self, who: str, c: httpx.Client):
        """T-030: the invite list (emails) is the engine's: no read, no insert (a self-invite), no delete."""
        probe = f"rls-check-invite-{secrets.token_hex(4)}@{self.email_domain}"
        for headers in ({"Accept-Profile": "access"}, {}):
            where = "access.invites" if headers else "public invites"
            r = c.get("/rest/v1/invites", params={"select": "*"}, headers=headers)
            self.expect(r.status_code >= 400, f"{who} read {where} (HTTP {r.status_code})")
            r = c.post("/rest/v1/invites", json={"email": probe}, headers={"Prefer": "return=minimal",
                                                                          **({"Content-Profile": "access"} if headers else {})})
            self.expect(r.status_code >= 400, f"{who} inserted into {where} (HTTP {r.status_code})")

    def check_retention(self, who: str, c: httpx.Client, me: User | None, other: User):
        """T-025: the retention clock is the engine's: nobody closes / re-opens a job or marks its photos purged from
        the browser (own job or the other's). The secret-key read proves the other's job did not change."""
        for owner in ([me] if me else []) + [other]:
            for col, val in (("closed_at", "2000-01-01T00:00:00+00:00"), ("photos_purged_at", "2000-01-01T00:00:00+00:00")):
                r = c.patch("/rest/v1/projects", params={"id": f"eq.{owner.project}"}, json={col: val},
                            headers={"Prefer": "return=representation"})
                self._denied(r, f"{who} set {col} of {owner.name}'s job")
        r = self.admin.get("/rest/v1/projects", params={"select": "closed_at,photos_purged_at", "id": f"eq.{other.project}"})
        rows = self._rows(r) or []
        self.expect(r.status_code == 200 and len(rows) == 1 and rows[0].get("closed_at") is None
                    and rows[0].get("photos_purged_at") is None,
                    f"{other.name}'s job closed / purged after {who}'s attempts (HTTP {r.status_code}) – migration "
                    f"20261219000001 applied?")

    def check_country(self, who: str, c: httpx.Client, me: User | None, other: User):
        """T-018: the owner sets its own profile's country (positive: the update policy and column grant exist);
        nobody sets another user's. Own = IL, attempts on the other's = US, so the secret-key read tells them apart."""
        if me is not None:
            r = c.patch("/rest/v1/profiles", params={"user_id": f"eq.{me.id}"}, json={"country": "IL"},
                        headers={"Prefer": "return=representation"})
            rows = self._rows(r) or []
            self.expect(r.status_code == 200 and len(rows) == 1 and rows[0].get("country") == "IL",
                        f"{who} can't set its own country (HTTP {r.status_code}, {len(rows)} rows) – migration "
                        f"20261218000001 applied?")
        r = c.patch("/rest/v1/profiles", params={"user_id": f"eq.{other.id}"}, json={"country": "US"},
                    headers={"Prefer": "return=representation"})
        rows = self._rows(r)
        self.expect(r.status_code in DENIED or (r.status_code == 200 and rows == []),
                    f"{who} set {other.name}'s country (HTTP {r.status_code}, {len(rows or [])} rows)")
        r = self.admin.get("/rest/v1/profiles", params={"select": "country", "user_id": f"eq.{other.id}"})
        now = (self._rows(r) or [{}])[0].get("country") if r.status_code == 200 else None
        self.expect(r.status_code == 200 and now != "US", f"{other.name}'s country changed after {who}'s attempt")

    def check_functions(self, who: str, c: httpx.Client, victim: User):
        """Correctly typed arguments, so PostgREST finds the function and the GRANT decides (finding 1). Harmless if
        one ever ran: $0 reservation, settle of an unknown id, expire nothing, save_map with a stale base version."""
        calls = {
            "engine_reserve": {"p_user": victim.id, "p_job": str(uuid.uuid4()), "p_request": str(uuid.uuid4()),
                               "p_service": "rls-check", "p_kind": "render", "p_est": 0, "p_user_tz": "UTC"},
            "engine_settle": {"p_ledger": str(uuid.uuid4()), "p_actual": 0, "p_ok": False},
            "engine_spend_status": {"p_user": victim.id, "p_user_tz": "UTC"},
            # T-030 (migration 20261220000001): the engine's calls since the billing review
            "engine_reserve_v2": {"p_user": victim.id, "p_job": str(uuid.uuid4()), "p_request": str(uuid.uuid4()),
                                  "p_service": "rls-check", "p_kind": "render", "p_est": 0, "p_user_tz": "UTC",
                                  "p_grace": False, "p_env_kill": True, "p_env_user_maps": 0, "p_env_daily_usd": 0,
                                  "p_env_monthly_usd": 0},
            "engine_spend_status_v2": {"p_user": victim.id, "p_user_tz": "UTC", "p_env_kill": True,
                                       "p_env_user_maps": 0, "p_env_daily_usd": 0, "p_env_monthly_usd": 0},
            "engine_expire_stale": {"p_max_age": "100 years"},
            "engine_save_map": {"p_user": victim.id, "p_photo": victim.photo, "p_source": "edit",
                                "p_map": {"rls_check": True}, "p_base": 999999},
            # T-030 (migration 20261220000002). forget_invite: the victim has no invite row, so harmless if it ran
            "engine_access": {"p_user": victim.id},
            "engine_may_upload_raw": {"p_user": victim.id},
            "engine_mark_invite_delete": {"p_user": victim.id},
            "engine_forget_invite": {"p_user": victim.id},
        }
        for fn, args in calls.items():
            r = c.post(f"/rest/v1/rpc/{fn}", json=args)
            if r.status_code == 404:
                self.fails.append(f"{who} {fn}: HTTP 404 – function not found with these arguments; the check is "
                                  f"broken or the migration differs")
            else:
                self._denied(r, f"{who} call {fn}")

    # ------------------------------------------------------------ 3. storage
    def check_storage(self, who: str, c: httpx.Client, me: User | None, other: User):
        for b in self.buckets:
            key = other.key(b)
            r = c.get(f"/storage/v1/object/authenticated/{b}/{quote(key)}")
            self.expect(r.status_code != 200, f"{who} downloaded {other.name}'s {b} object")
            r = c.get(f"/storage/v1/object/{b}/{quote(key)}")
            self.expect(r.status_code != 200, f"{who} downloaded {other.name}'s {b} object (plain path)")
            r = c.post(f"/storage/v1/object/sign/{b}/{quote(key)}", json={"expiresIn": 60})
            self.expect(r.status_code != 200, f"{who} got a signed URL for {other.name}'s {b} object")
            r = c.post(f"/storage/v1/object/list/{b}", json={"prefix": f"{other.id}/", "limit": 100})
            self.expect(r.status_code >= 400 or (r.status_code == 200 and self._rows(r) == []),
                        f"{who} listed {other.name}'s {b} folder (HTTP {r.status_code})")
            r = c.post(f"/storage/v1/object/list/{b}", json={"prefix": "", "limit": 1000})
            names = [x.get("name") for x in (self._rows(r) or [])] if r.status_code == 200 else []
            self.expect(other.id not in names, f"{who} sees {other.name}'s folder in the {b} root list")
            r = c.get(f"/storage/v1/object/public/{b}/{quote(key)}")
            self.expect(r.status_code != 200, f"{b} bucket answers a public URL")
            r = c.post(f"/storage/v1/object/{b}/{quote(key)}", content=b"overwritten",
                       headers={"Content-Type": "image/jpeg", "x-upsert": "true"})
            self.expect(r.status_code >= 400, f"{who} overwrote {other.name}'s {b} object (HTTP {r.status_code})")
            r = c.request("DELETE", f"/storage/v1/object/{b}", json={"prefixes": [key]})
            gone = r.status_code == 200 and bool(self._rows(r))
            self.expect(not gone, f"{who} deleted {other.name}'s {b} object")
            r = self.admin.get(f"/storage/v1/object/{b}/{quote(key)}")
            self.expect(r.status_code == 200 and r.content == OBJ_BYTES,
                        f"{other.name}'s {b} object changed or vanished after {who}'s write attempts")
            if me is not None:
                own_new = f"{me.id}/{me.project}/{me.photo}/rls-check-write.jpg"
                self.extra_keys.add((b, own_new))
                r = c.post(f"/storage/v1/object/{b}/{quote(own_new)}", content=OBJ_BYTES,
                           headers={"Content-Type": "image/jpeg"})
                self.expect(r.status_code >= 400, f"{who} wrote a new object into its own {b} folder (no write policy)")
                if b not in BROWSER_BUCKETS:
                    r = c.get(f"/storage/v1/object/authenticated/{b}/{quote(me.key(b))}")
                    self.expect(r.status_code != 200, f"{who} read its own {b} object (no browser access allowed)")
                # T-025: no delete policy, not even on the owner's own files (the engine deletes, after its checks)
                own = me.own_delete_key(b)
                r = c.request("DELETE", f"/storage/v1/object/{b}", json={"prefixes": [own]})
                self.expect(not (r.status_code == 200 and bool(self._rows(r))),
                            f"{who} deleted its own {b} object from the browser (no delete policy allowed)")
                r = self.admin.get(f"/storage/v1/object/{b}/{quote(own)}")
                self.expect(r.status_code == 200 and r.content == OBJ_BYTES,
                            f"{who}'s own {b} object vanished after its browser delete attempt")

    # ------------------------------------------------------------ run + cleanup
    def run(self) -> int:
        code = 2
        try:
            self.setup()
            self.prove_tokens()
            for me, other in ((self.b, self.a), (self.a, self.b)):          # both directions
                self.check_tables(me.name, me.http, me, other)
                self.check_country(me.name, me.http, me, other)
                self.check_retention(me.name, me.http, me, other)
                self.check_functions(me.name, me.http, other)
                self.check_storage(me.name, me.http, me, other)
            self.check_tables("anon", self.nobody, None, self.a)
            self.check_country("anon", self.nobody, None, self.a)
            self.check_retention("anon", self.nobody, None, self.a)
            self.check_functions("anon", self.nobody, self.a)
            self.check_storage("anon", self.nobody, None, self.a)
            code = 1 if self.fails else 0
        except Refused as e:
            self.out(f"RLS check INCONCLUSIVE / not run: {e}")
        except httpx.HTTPError as e:
            self.out(f"RLS check INCONCLUSIVE: network error {type(e).__name__}")
        finally:
            left = self.cleanup()
        if self.fails:
            self.out(f"RLS check FAILED ({len(self.fails)} of {len(self.fails) + self.passed} checks):\n  "
                     + "\n  ".join(self.fails))
        elif code == 0:
            self.out(f"RLS check OK: {self.passed} checks, every cross-user access refused (both directions + anon)")
        if left:
            self.out("cleanup incomplete – delete by hand in the dev project: " + "; ".join(left))
            if code == 0:
                code = 3
        else:
            self.out("cleanup: test users, rows and files deleted")
        return code

    def cleanup(self) -> list[str]:
        left = []
        for u in (self.a, self.b):
            if u.id is None:
                continue
            keys = {(b, u.key(b)) for b in self.buckets} | {(b, u.own_delete_key(b)) for b in self.buckets} | \
                {k for k in self.extra_keys if k[1].startswith(u.id + "/")}
            for b in self.buckets:
                names = sorted(k for (bb, k) in keys if bb == b)
                try:
                    r = self.admin.request("DELETE", f"/storage/v1/object/{b}", json={"prefixes": names})
                    if r.status_code != 200:
                        left.append(f"{b} files of user {u.id} (HTTP {r.status_code})")
                except httpx.HTTPError as e:
                    left.append(f"{b} files of user {u.id} ({type(e).__name__})")
            for t in ("projects", "profiles", "sim_leads"):     # projects cascade to photos, map versions, jobs;
                #                                               T-073: sim_leads has no foreign key, so its own delete
                try:
                    r = self.admin.delete(f"/rest/v1/{t}", params={"user_id": f"eq.{u.id}"})
                    if r.status_code not in (200, 204):
                        left.append(f"{t} rows of user {u.id} (HTTP {r.status_code})")
                except httpx.HTTPError as e:
                    left.append(f"{t} rows of user {u.id} ({type(e).__name__})")
            try:
                r = self.admin.delete(f"/auth/v1/admin/users/{u.id}")
                if r.status_code not in (200, 204):
                    left.append(f"auth user {u.id} (HTTP {r.status_code})")
            except httpx.HTTPError as e:
                left.append(f"auth user {u.id} ({type(e).__name__})")
        return left


def main(env=None, transport=None, out=print) -> int:
    try:
        url, anon, secret, domain = settings(os.environ if env is None else env)
    except Refused as e:
        out(f"RLS check not run: {e}")
        return 2
    return RlsCheck(url, anon, secret, email_domain=domain, transport=transport, out=out).run()


def cli(argv) -> int:
    if argv[:1] == ["privileges-sql"]:
        print(PRIVILEGE_SQL)
        return 0
    if argv[:1] == ["privileges"]:
        if len(argv) != 2:
            print("usage: rls_check.py privileges MATRIX.json   (or - for stdin)")
            return 2
        return privileges_main(argv[1])
    if argv:
        print("usage: rls_check.py [privileges MATRIX.json | privileges-sql]")
        return 2
    return main()


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
