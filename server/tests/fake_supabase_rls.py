"""A fake Supabase seen from the BROWSER side, for testing scripts/rls_check.py ($0, no network).

It plays the policies of supabase/migrations/ as intended (the real proof is the run on the dev project):
anon / authenticated may only SELECT their own rows; no table writes except T-018's one: a logged-in user may UPDATE
the `country` column of its own profile (migration 20261218000001); engine_* and schema billing closed; storage
`photos` / `renders` readable (download, sign, list) only in the caller's own `<uid>/` folder, no writes, `training`
closed. The secret key acts as the engine (bypasses all of it) and may use the auth admin API.

`leaks` switches single holes on, so a test can prove the check catches each one, e.g. {"read:projects", "insert",
"insert_400", "rpc", "rpc_404", "sign", "list", "download", "upload", "delete", "bad_token:B", "admin_delete_fails",
"country:other" (any user's country), "invites_open" (T-030: schema `access` with the invite list reachable), "country:none" (no update policy: own country refused too),
"delete:own" (T-025: the owner may delete its own objects), "retention" (T-025: anyone may set closed_at /
photos_purged_at), "public:<bucket>" (T-027: that bucket's public flag set), "bench_open" (T-027: the browser may
read the DEV-only `bench` bucket)}. `bench=True` makes the DEV-only `bench` bucket exist (T-027 audit fix 3). T-036: `render_assets=True` makes `render-assets` exist; "render-assets_open" lets the browser read it.
T-047: a logged-in user may INSERT its own `feedback` rows (policy feedback_insert_own); "feedback:other" lets it insert
another user's, "feedback:no_insert" takes the own insert away.
T-056: `quote_pins` is engine only (no grant): every browser read is refused; "read:quote_pins" opens every row to a
logged-in user, "quote_pins:own" only its own row (both must fail the check).
"""
import json
import re
import secrets
import uuid
from urllib.parse import parse_qsl, unquote, urlsplit

import httpx

TABLES = ("profiles", "projects", "photos", "map_versions", "jobs", "business_profiles", "kitchens",   # T-040, T-042
          "feedback",                                                                                  # T-047
          "quote_pins",                                                                                # T-056
          "sim_leads")                                                                                 # T-073
ENGINE_ONLY = ("quote_pins", "sim_leads")
SIGNATURES = {"engine_reserve": {"p_user", "p_job", "p_request", "p_service", "p_kind", "p_est", "p_user_tz"},
              "engine_settle": {"p_ledger", "p_actual", "p_ok"},
              "engine_spend_status": {"p_user", "p_user_tz"},
              "engine_reserve_v2": {"p_user", "p_job", "p_request", "p_service", "p_kind", "p_est", "p_user_tz",
                                    "p_grace", "p_env_kill", "p_env_user_maps", "p_env_daily_usd",
                                    "p_env_monthly_usd"},                                  # T-030 (20261220000001)
              "engine_spend_status_v2": {"p_user", "p_user_tz", "p_env_kill", "p_env_user_maps", "p_env_daily_usd",
                                         "p_env_monthly_usd"},
              "engine_expire_stale": {"p_max_age"},
              "engine_save_map": {"p_user", "p_photo", "p_source", "p_map", "p_base"},
              "engine_access": {"p_user"},                    # T-030 (migration 20261220000002)
              "engine_may_upload_raw": {"p_user"},            # D-196 (same migration)
              "engine_mark_invite_delete": {"p_user"},
              "engine_forget_invite": {"p_user"}}
REQUIRED = {"profiles": {"user_id"}, "projects": {"id", "user_id"},
            "photos": {"id", "user_id", "project_id", "width", "height", "request_id"},
            "map_versions": {"photo_id", "user_id", "version", "source", "map"},
            "jobs": {"id", "user_id", "kind", "request_id", "fingerprint", "photo_id"},
            "business_profiles": {"user_id"},
            "kitchens": {"project_id", "user_id", "version", "doc"},
            "feedback": {"user_id", "client_id", "screen", "text"},
            "quote_pins": {"user_id", "algo", "salt", "hash"},
            "sim_leads": {"user_id", "maker", "request_id", "first_name", "contact", "region", "privacy_consent"}}


class FakeSupabaseRls:
    def __init__(self, anon="sb_publishable_test_only", secret="sb_secret_test_only", leaks=(), bench=False,
                 render_assets=False):
        self.anon, self.secret, self.leaks = anon, secret, set(leaks)
        names = ("photos", "renders", "training", *(("bench",) if bench else ()),
                 *(("render-assets",) if render_assets else ()))   # T-036
        self.buckets = {b: f"public:{b}" in self.leaks for b in names}     # bucket -> public flag
        self.users: dict[str, dict] = {}                 # id -> {email, password}
        self.tokens: dict[str, str] = {}                 # token -> user id
        self.tables = {t: [] for t in TABLES}
        self.objects: dict[tuple[str, str], bytes] = {}
        self.calls: list[tuple[str, str, str]] = []      # (role, method, path)
        self.invites: list[dict] = []                    # T-030 access.invites (reachable only with "invites_open")

    def transport(self):
        return httpx.MockTransport(self.handle)

    @staticmethod
    def _j(status, body=None):
        return httpx.Response(status, json=body if body is not None else {})

    def _denied(self, role):
        return self._j(401 if role == "anon" else 403, {"code": "42501", "message": "permission denied"})

    # -- who is calling
    def _role(self, req) -> tuple[str, str | None] | httpx.Response:
        key = req.headers.get("apikey")
        if key == self.secret:
            return "service", None
        if key != self.anon:
            return self._j(401, {"message": "Invalid API key"})
        auth = req.headers.get("authorization")
        if not auth:
            return "anon", None
        uid = self.tokens.get(auth[7:])
        if uid is None or f"bad_token:{self._name(uid)}" in self.leaks:
            return self._j(401, {"code": "PGRST301", "message": "JWT expired"})
        return "authenticated", uid

    def _name(self, uid):
        ids = list(self.users)
        return "AB"[ids.index(uid)] if uid in ids and ids.index(uid) < 2 else "?"

    def handle(self, req: httpx.Request) -> httpx.Response:
        url = urlsplit(str(req.url))
        path, q = unquote(url.path), dict(parse_qsl(url.query))
        body = json.loads(req.content) if req.content and req.headers.get("content-type", "").startswith(
            "application/json") else None
        who = self._role(req)
        if isinstance(who, httpx.Response):
            return who
        role, uid = who
        self.calls.append((role, req.method, path))
        if path.startswith("/auth/v1/"):
            return self.auth(req, role, uid, path[len("/auth/v1/"):], q, body)
        if path.startswith("/rest/v1/rpc/"):
            return self.rpc(role, path.rsplit("/", 1)[1], body)
        if path.startswith("/rest/v1/"):
            return self.rest(req, role, uid, path[len("/rest/v1/"):], q, body)
        if path.startswith("/storage/v1/"):
            return self.storage(req, role, uid, path[len("/storage/v1/"):], body)
        return self._j(404, {"message": "no route"})

    # -- Auth
    def auth(self, req, role, uid, path, q, body):
        if path == "admin/users" and req.method == "POST":
            if role != "service":
                return self._j(403, {"msg": "not admin"})
            new = str(uuid.uuid4())
            self.users[new] = {"email": body["email"], "password": body["password"]}
            return self._j(200, {"id": new, "email": body["email"]})
        m = re.match(r"admin/users/([0-9a-f-]+)$", path)
        if m and req.method == "DELETE":
            if role != "service" or "admin_delete_fails" in self.leaks:
                return self._j(403, {"msg": "not admin"})
            gone = m.group(1)
            self.users.pop(gone, None)
            for t in TABLES:                              # on delete cascade from auth.users
                self.tables[t] = [r for r in self.tables[t] if r["user_id"] != gone]
            return self._j(200, {})
        if path == "token" and q.get("grant_type") == "password":
            hit = next((i for i, u in self.users.items()
                        if u["email"] == body["email"] and u["password"] == body["password"]), None)
            if hit is None:
                return self._j(400, {"error": "invalid_grant"})
            tok = "tok_" + secrets.token_hex(8)
            self.tokens[tok] = hit
            return self._j(200, {"access_token": tok, "token_type": "bearer"})
        if path == "user" and req.method == "GET":
            if role != "authenticated":
                return self._j(401, {"msg": "no user"})
            return self._j(200, {"id": uid, "email": self.users[uid]["email"]})
        return self._j(404, {})

    # -- PostgREST
    def _match(self, row, q):
        for k, v in q.items():
            if k in ("select", "order", "limit"):
                continue
            assert v.startswith("eq."), v
            if str(row.get(k)) != v[3:]:
                return False
        return True

    def rest(self, req, role, uid, table, q, body):
        profile = req.headers.get("accept-profile") or req.headers.get("content-profile")
        if profile == "access" and "invites_open" in self.leaks:          # T-030 hole: the invite list exposed
            if req.method == "POST":
                self.invites.append(dict(body or {}))
                return httpx.Response(201)
            return self._j(200, list(self.invites))
        if profile in ("billing", "access"):
            return self._j(406, {"code": "PGRST106", "message": "The schema must be one of the following: public"})
        if table not in self.tables:
            return self._j(404, {"code": "PGRST205"})
        rows = self.tables[table]
        m = req.method
        if m == "GET":
            if role == "anon":
                return self._denied(role)
            out = [r for r in rows if self._match(r, q)]
            if table in ENGINE_ONLY and role != "service" and f"read:{table}" not in self.leaks:   # T-056: no grant
                if f"{table}:own" not in self.leaks:
                    return self._denied(role)
                return self._j(200, [r for r in out if r["user_id"] == uid])
            if role == "authenticated" and f"read:{table}" not in self.leaks:
                out = [r for r in out if r["user_id"] == uid]
            return self._j(200, out)
        if (m == "PATCH" and role == "authenticated" and table == "profiles" and set(body or {}) == {"country"}
                and "country:none" not in self.leaks):
            # T-018 policy profiles_update_own_country + column grant: own row only (RLS filters, 0 rows otherwise)
            hit = [r for r in rows if self._match(r, q) and (r["user_id"] == uid or "country:other" in self.leaks)]
            for r in hit:
                r["country"] = body["country"]
            return self._j(200, [dict(r) for r in hit])
        if (m == "PATCH" and role != "service" and table == "projects" and "retention" in self.leaks
                and set(body or {}) <= {"closed_at", "photos_purged_at"}):
            hit = [r for r in rows if self._match(r, q)]
            for r in hit:
                r.update(body)
            return self._j(200, [dict(r) for r in hit])
        if role != "service":
            if m == "POST" and "insert_400" in self.leaks:
                return self._j(400, {"code": "23502", "message": "null value"})
            if m == "POST" and "insert" in self.leaks:
                return self._j(201, [])
            if m in ("PATCH", "DELETE") and "write" in self.leaks:
                return self._j(200, [])
            if m == "POST" and table == "feedback" and role == "authenticated" and "feedback:no_insert" not in self.leaks:
                # T-047 policy feedback_insert_own: own rows only (RLS: 42501 "new row violates row-level security")
                if (body or {}).get("user_id") == uid or "feedback:other" in self.leaks:
                    rows.append(dict(body))
                    return httpx.Response(201)
                return self._j(403, {"code": "42501", "message": "new row violates row-level security policy"})
            return self._denied(role)
        if m == "POST":
            missing = REQUIRED[table] - set(body)
            if missing:
                return self._j(400, {"code": "23502", "message": "null value"})
            rows.append(dict(body))
            return httpx.Response(201)
        if m == "DELETE":
            self.tables[table] = [r for r in rows if not self._match(r, q)]
            if table == "projects":                       # cascade
                gone = {r["id"] for r in rows if self._match(r, q)}
                for t in ("photos",):
                    self.tables[t] = [r for r in self.tables[t] if r["project_id"] not in gone]
                photos = {r["id"] for r in self.tables["photos"]}
                for t in ("map_versions", "jobs"):
                    self.tables[t] = [r for r in self.tables[t] if r["photo_id"] in photos]
            return httpx.Response(204)
        return self._j(405, {})

    def rpc(self, role, fn, args):
        sig = SIGNATURES.get(fn)
        if sig is None or set(args or {}) != sig or "rpc_404" in self.leaks:
            return self._j(404, {"code": "PGRST202", "message": "Could not find the function"})
        if role == "service" or "rpc" in self.leaks:
            return self._j(200, {})
        return self._denied(role)

    # -- Storage
    def _may_read(self, role, uid, bucket, key, leak):
        if role == "service":
            return True
        if leak in self.leaks:
            return True
        if bucket in ("bench", "render-assets") and f"{bucket}_open" in self.leaks and role == "authenticated":
            return True
        return role == "authenticated" and bucket in ("photos", "renders") and key.split("/")[0] == uid

    def storage(self, req, role, uid, path, body):
        m = req.method
        if path.startswith("bucket/") and m == "GET":
            if role != "service":
                return self._j(400, {"statusCode": "404", "error": "Bucket not found"})
            b = path[len("bucket/"):]
            if b not in self.buckets:
                return self._j(400, {"statusCode": "404", "error": "Bucket not found"})
            return self._j(200, {"id": b, "name": b, "public": self.buckets[b]})
        if path.startswith("object/list/"):
            bucket = path[len("object/list/"):]
            prefix = body["prefix"]
            seen, out = set(), []
            for (b, k) in sorted(self.objects):
                if b != bucket or not k.startswith(prefix) or not self._may_read(role, uid, b, k, "list"):
                    continue
                head = k[len(prefix):].split("/")[0]
                if head not in seen:
                    seen.add(head); out.append({"name": head, "id": None})
            return self._j(200, out)
        if path.startswith("object/sign/"):
            bucket, _, key = path[len("object/sign/"):].partition("/")
            if (bucket, key) in self.objects and self._may_read(role, uid, bucket, key, "sign"):
                return self._j(200, {"signedURL": f"/object/sign/{bucket}/{key}?token=t"})
            return self._j(400, {"statusCode": "404", "error": "not_found"})
        if path.startswith("object/public/"):
            return self._j(400, {"statusCode": "404", "error": "not_found"})
        mm = re.match(r"object/(?:authenticated/)?([^/]+)(?:/(.*))?$", path)
        bucket, key = mm.group(1), mm.group(2)
        if m == "GET":
            if (bucket, key) in self.objects and self._may_read(role, uid, bucket, key, "download"):
                return httpx.Response(200, content=self.objects[(bucket, key)])
            return self._j(400, {"statusCode": "404", "error": "not_found"})
        if m == "POST":
            if bucket not in self.buckets:
                return self._j(400, {"statusCode": "404", "error": "Bucket not found"})
            if role != "service" and "upload" not in self.leaks:
                return self._j(403, {"statusCode": "403", "error": "Unauthorized",
                                     "message": "new row violates row-level security policy"})
            self.objects[(bucket, key)] = req.content
            return self._j(200, {"Key": f"{bucket}/{key}"})
        if m == "DELETE":
            done = []
            for k in body["prefixes"]:
                own = role == "authenticated" and k.split("/")[0] == uid and "delete:own" in self.leaks
                if (bucket, k) in self.objects and (role == "service" or "delete" in self.leaks or own):
                    self.objects.pop((bucket, k)); done.append({"name": k})
            return self._j(200, done)
        return self._j(405, {})
