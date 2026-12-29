"""A fake Supabase for tests: answers the HTTP calls the engine's adapters make (PostgREST, Storage, engine_* RPC).

Not a database: just enough of PostgREST's contract (eq / in / lt / lte / is.null filters, order, limit, on_conflict + resolution, unique keys,
cascading deletes) to run the whole API test suite through SupabaseRepo / SupabaseStorage / SupabaseSpendGuard.
The engine_* functions follow the SQL contract (supabase/migrations/…02_billing_spend_guard.sql) by delegating to the
tested InMemorySpendGuard. Every request is recorded, so tests can check that user tables are always filtered by user.
"""
import copy
import json
import re
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, unquote, urlsplit

import httpx

from cloud.config import resolve_tz
from cloud.errors import ApiError
from cloud.spend import Limits

UNIQUE = {"profiles": [("user_id",)], "projects": [("id",)], "photos": [("id",), ("user_id", "request_id")],
          "map_versions": [("photo_id", "version")], "jobs": [("id",), ("user_id", "kind", "request_id")],
          "business_profiles": [("user_id",)],                       # T-040
          "kitchens": [("project_id", "version")],                    # T-042
          "feedback": [("id",), ("user_id", "client_id")],             # T-047
          "quote_pins": [("user_id",)]}                                # T-056
CASCADE = {"profiles": [("business_profiles", "user_id", "user_id"),          # T-040: on delete cascade
                        ("quote_pins", "user_id", "user_id")],                 # T-056
           "projects": [("photos", "project_id", "id"), ("kitchens", "project_id", "id")],   # T-042: kitchens
           "photos": [("map_versions", "photo_id", "id"), ("jobs", "photo_id", "id")]}


class FakeSupabase:
    def __init__(self, guard, clock, key="sb_secret_test_only"):
        self.guard, self.clock, self.key = guard, clock, key
        self.tables = {t: [] for t in UNIQUE}
        self.objects: dict[tuple[str, str], bytes] = {}
        self.requests: list[tuple[str, str, dict]] = []
        self.down = False
        self.limits_missing = False     # billing.limits row gone: reserve and status raise LIMITS_MISSING (SQL contract)
        # T-030 (migration 20261220000002): auth.users (id -> email) and access.invites (emails); admin_status = the
        # answer the Auth admin delete gives instead of deleting (e.g. 500), None = works
        self.auth_users: dict[str, str] = {}
        self.invites: set[str] = set()
        self.raw_upload: set[str] = set()   # D-196: invite emails with raw_upload_allowed = true
        self.admin_status: int | None = None
        self.invite_marks: dict[str, str] = {}   # invite email -> user id being deleted (access.invites.deleting_user)
        self.fail_rpc: set[str] = set()          # engine_* functions that answer 503 (an outage mid-way)
        self.lose_answer_rpc: set[str] = set()   # T-035: functions that do their work, then answer 503 once
        self.missing_rpc: set[str] = set()       # T-035: functions not in the database (migration not applied)
        self.rpc_args: list[tuple[str, dict]] = []   # T-035: (function, arguments) of every RPC call, in order

    def transport(self):
        return httpx.MockTransport(self.handle)

    # -- helpers
    @staticmethod
    def _json(status, body):
        return httpx.Response(status, json=body)

    @staticmethod
    def _when(v):
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))

    def _match(self, row, filters):
        for k, v in filters.items():
            if "->>" in k:                                       # T-154: a text field inside a JSON column
                col, _, field = k.partition("->>")
                inner = (row.get(col) or {}).get(field) if isinstance(row.get(col), dict) else None
                cur = None if inner is None else str(inner)
            else:
                cur = row.get(k)
            if v == "is.null":
                if cur is not None:
                    return False
            elif v.startswith(("lt.", "lte.")):                  # T-025: timestamps only
                op, _, ref = v.partition(".")
                if cur is None:
                    return False
                a, b = self._when(cur), self._when(ref)
                if not (a < b if op == "lt" else a <= b):
                    return False
            elif v.startswith("in.(") and v.endswith(")"):       # T-041b: a list of ids (no quoted values)
                if str(cur) not in v[4:-1].split(","):
                    return False
            elif v.startswith("eq."):
                want = v[3:]
                if isinstance(cur, bool):
                    if want not in ("true", "false"):
                        raise AssertionError(f"boolean filter {k}={v}")
                    if cur != (want == "true"):
                        return False
                elif isinstance(cur, (dict, list)):          # T-163: a whole JSON column (Postgres jsonb equality)
                    try:
                        if json.loads(want) != cur:
                            return False
                    except ValueError:
                        return False
                elif k.endswith("_at") and cur is not None and "T" in want:     # timestamps: same instant
                    if self._when(cur) != self._when(want):
                        return False
                elif str(cur) != want:
                    return False
            else:
                raise AssertionError(f"unsupported filter {k}={v}")
        return True

    def _filters(self, q):
        return {k: v for k, v in q.items() if k not in ("select", "order", "limit", "on_conflict", "offset")}

    def _cascade(self, table, rows):
        for child, col, parent_col in CASCADE.get(table, []):
            ids = {str(r[parent_col]) for r in rows}
            gone = [r for r in self.tables[child] if str(r[col]) in ids]
            self.tables[child] = [r for r in self.tables[child] if str(r[col]) not in ids]
            self._cascade(child, gone)

    # -- entry
    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("fake supabase down")
        assert request.headers.get("apikey") == self.key, "apikey header missing"
        assert "authorization" not in request.headers, "a non-JWT secret key must not go in Authorization"
        url = urlsplit(str(request.url))
        q = dict(parse_qsl(url.query))
        body = json.loads(request.content) if request.content and request.headers.get("content-type", "").startswith(
            "application/json") else None
        self.requests.append((request.method, url.path, q))
        path = url.path
        if path.startswith("/rest/v1/rpc/"):
            return self.rpc(path.rsplit("/", 1)[1], body)
        if path.startswith("/rest/v1/"):
            return self.rest(request, path[len("/rest/v1/"):], q, body)
        if path.startswith("/storage/v1/"):
            return self.storage(request, unquote(path[len("/storage/v1/"):]), body)
        m = re.match(r"/auth/v1/admin/users/([0-9a-f-]{36})$", path)
        if m and request.method == "DELETE":                  # T-030: Auth admin API (secret key only)
            if self.admin_status is not None:
                return self._json(self.admin_status, {"msg": "admin error"})
            uid = m.group(1)
            if self.auth_users.pop(uid, None) is None:
                return self._json(404, {"code": "user_not_found", "msg": "User not found"})
            for t in ("projects", "profiles", "feedback"):    # on delete cascade from auth.users (engine_core, T-047)
                gone = [r for r in self.tables[t] if r["user_id"] == uid]
                self.tables[t] = [r for r in self.tables[t] if r["user_id"] != uid]
                self._cascade(t, gone)
            return self._json(200, {})
        return self._json(404, {"message": "no route"})

    # -- PostgREST
    def rest(self, request, table, q, body):
        rows = self.tables[table]
        m = request.method
        if m == "GET":
            out = [r for r in rows if self._match(r, self._filters(q))]
            if "order" in q:
                col, _, d = q["order"].partition(".")
                out.sort(key=lambda r: (r[col] is None, r[col]), reverse=(d == "desc"))
            if "limit" in q:
                out = out[:int(q["limit"])]
            return self._json(200, copy.deepcopy(out))
        if m == "POST":
            new = body if isinstance(body, list) else [body]
            prefer = request.headers.get("prefer", "")
            made = []
            for r in new:
                clash = None
                for key in UNIQUE[table]:
                    clash = next((x for x in rows if all(str(x.get(k)) == str(r.get(k)) for k in key)), None)
                    if clash:
                        break
                if clash:
                    if "resolution=merge-duplicates" in prefer:
                        clash.update(copy.deepcopy(r)); made.append(clash); continue
                    if "resolution=ignore-duplicates" in prefer:
                        continue
                    return self._json(409, {"code": "23505", "message": "duplicate key"})
                if any(isinstance(v, str) and "\x00" in v for v in r.values()):   # Postgres text: no U+0000
                    return self._json(400, {"code": "22P05", "message": "unsupported Unicode escape sequence"})
                if table == "feedback":                      # T-047: column default received_at = now()
                    r = {**r, "received_at": r.get("received_at") or self.clock().isoformat()}
                rows.append(copy.deepcopy(r)); made.append(r)
            return self._json(201, copy.deepcopy(made))
        if m == "PATCH":
            hit = [r for r in rows if self._match(r, self._filters(q))]
            for r in hit:
                r.update(copy.deepcopy(body))
            return self._json(200, copy.deepcopy(hit))
        if m == "DELETE":
            gone = [r for r in rows if self._match(r, self._filters(q))]
            self.tables[table] = [r for r in rows if not self._match(r, self._filters(q))]
            self._cascade(table, gone)
            return httpx.Response(204)
        return self._json(405, {})

    # -- RPC (same contract as the SQL functions)
    def rpc(self, fn, a):
        now = self.clock()
        self.rpc_args.append((fn, copy.deepcopy(a)))
        if fn in self.missing_rpc:                  # PostgREST: no such function
            return self._json(404, {"code": "PGRST202", "message": f"no function {fn}"})
        if fn in self.fail_rpc:
            return self._json(503, {"message": "unavailable"})
        if self.limits_missing and fn in ("engine_reserve", "engine_spend_status", "engine_reserve_v2",
                                          "engine_spend_status_v2"):
            return self._json(400, {"code": "P0001", "message": "LIMITS_MISSING"})
        if fn == "engine_add_project":              # same contract as the SQL function (20261217000002)
            prof = next((p for p in self.tables["profiles"] if p["user_id"] == a["p_user"]), None)
            if prof is None:
                prof = {"user_id": a["p_user"], "tz": "Asia/Jerusalem", "lang": "he"}
                self.tables["profiles"].append(prof)
            prof["jobs_created"] = prof.get("jobs_created", 0) + 1
            n = prof["jobs_created"]
            if any(r["user_id"] == a["p_user"] and r.get("job_number") == n for r in self.tables["projects"]):
                return self._json(409, {"code": "23505", "message": "duplicate key"})
            self.tables["projects"].append({"id": a["p_id"], "user_id": a["p_user"], "title": a["p_title"],
                                            "training_consent": a["p_consent"], "created_at": a["p_created"],
                                            "job_number": n,
                                            "map_tries_deleted": 0})   # T-033 column default (20261221000001)
            return self._json(200, n)
        if fn == "engine_expire_stale":             # T-033: run by the engine's maintenance thread
            secs = int(str(a["p_max_age"]).split()[0])
            return self._json(200, self.guard.expire_stale(now, timedelta(seconds=secs)))
        if fn == "engine_access":                   # T-030, same contract as the SQL function (20261220000002)
            email = self.auth_users.get(a["p_user"])
            return self._json(200, "no_user" if email is None else
                              "ok" if email.strip().lower() in self.invites else "not_invited")
        if fn == "engine_may_upload_raw":           # D-196
            email = (self.auth_users.get(a["p_user"]) or "").strip().lower()
            return self._json(200, email in self.invites and email in self.raw_upload)
        if fn == "engine_mark_invite_delete":
            email = (self.auth_users.get(a["p_user"]) or "").strip().lower()
            if email in self.invites:
                self.invite_marks[email] = a["p_user"]
            return self._json(200, int(email in self.invites))
        if fn == "engine_forget_invite":            # the marked row, or the row of a user that still exists
            email = (self.auth_users.get(a["p_user"]) or "").strip().lower()
            gone = {e for e in self.invites if self.invite_marks.get(e) == a["p_user"] or e == email}
            self.invites -= gone
            for e in gone:
                self.invite_marks.pop(e, None)
            return self._json(200, len(gone))
        if fn == "engine_delete_photo_keep_tries":  # T-035, same contract as the SQL function (20261221000002)
            if a["p_tries"] is None or a["p_tries"] < 0:
                return self._json(400, {"code": "22023", "message": "p_tries must be >= 0"})
            photo = next((p for p in self.tables["photos"] if p["id"] == a["p_photo"] and p["user_id"] == a["p_user"]), None)
            if photo is None:
                return self._json(200, False)
            if a["p_check"]:                            # QA F1: check only, nothing changes
                return self._json(200, True)
            pr = next((r for r in self.tables["projects"] if r["id"] == photo["project_id"]
                       and r["user_id"] == a["p_user"]), None)
            if pr is not None and "map_tries_deleted" not in pr:    # column missing: the transaction fails, nothing gone
                return self._json(400, {"code": "42703", "message": "column map_tries_deleted does not exist"})
            self.tables["photos"].remove(photo)
            self._cascade("photos", [photo])
            if pr is not None and a["p_tries"] > 0:
                pr["map_tries_deleted"] += a["p_tries"]
            if fn in self.lose_answer_rpc:                  # committed, but the answer never reaches the engine
                self.lose_answer_rpc.discard(fn)
                return self._json(503, {"message": "unavailable"})
            return self._json(200, True)
        if fn == "engine_save_map":
            photo = next((p for p in self.tables["photos"] if p["id"] == a["p_photo"] and p["user_id"] == a["p_user"]), None)
            if photo is None:
                return self._json(400, {"code": "P0002", "message": "NOT_FOUND"})
            cur = max((v["version"] for v in self.tables["map_versions"] if v["photo_id"] == a["p_photo"]), default=0)
            if a["p_base"] is not None and a["p_base"] != cur:
                return self._json(400, {"code": "P0001", "message": f"MAP_CONFLICT:{cur}"})
            row = {"photo_id": a["p_photo"], "user_id": a["p_user"], "version": cur + 1, "source": a["p_source"],
                   "map": copy.deepcopy(a["p_map"]), "saved_at": now.isoformat()}
            self.tables["map_versions"].append(row)
            return self._json(200, [{"version": row["version"], "saved_at": row["saved_at"]}])
        if fn in ("engine_reserve", "engine_reserve_v2"):
            try:
                r = self.guard.reserve(user_id=a["p_user"], job_id=a["p_job"], request_id=a["p_request"],
                                       service=a["p_service"], kind=a["p_kind"], est_usd=a["p_est"],
                                       user_tz=resolve_tz(a["p_user_tz"]), now=now,
                                       grace=bool(a.get("p_grace", False)),   # D-151 (migration 20261217000001)
                                       ceiling=self._ceiling(a))              # T-030 v2 (migration 20261220000001)
            except ApiError as e:
                out = {"refused": e.reason}
                if e.resets_at:
                    out["resets_at"] = e.resets_at.isoformat()
                if "limit" in e.params:
                    out["limit"] = e.params["limit"]
                return self._json(200, out)
            return self._json(200, {"ledger_id": r.ledger_id, "repeated": r.repeated,
                                    "user_resets_at": r.user_resets_at.isoformat(), "maps_left_today": r.maps_left_today})
        if fn == "engine_settle":
            self.guard.settle(a["p_ledger"], a["p_actual"], a["p_ok"], now)
            return httpx.Response(204)
        if fn in ("engine_spend_status", "engine_spend_status_v2"):
            return self._json(200, self.guard.status(user_id=a["p_user"], user_tz=resolve_tz(a["p_user_tz"]), now=now,
                                                     ceiling=self._ceiling(a)))
        return self._json(404, {"message": f"no function {fn}"})

    @staticmethod
    def _ceiling(a):
        """The p_env_* arguments of the v2 functions (null = billing.limits alone, as in the SQL)."""
        if not any(k.startswith("p_env_") for k in a):
            return None
        return Limits(bool(a.get("p_env_kill")), a.get("p_env_user_maps"), a.get("p_env_daily_usd"),
                      a.get("p_env_monthly_usd"))

    # -- Storage
    def storage(self, request, path, body):
        m = request.method
        if path.startswith("object/list/"):
            bucket = path[len("object/list/"):]
            prefix = body["prefix"]
            names = sorted(k for (b, k) in self.objects if b == bucket and k.startswith(prefix))
            seen, out = set(), []
            for k in names:
                head, sep, _ = k[len(prefix):].partition("/")
                if sep:
                    if head not in seen:
                        seen.add(head); out.append({"name": head, "id": None})
                else:
                    out.append({"name": head, "id": "obj"})
            return self._json(200, out[body.get("offset", 0):body.get("offset", 0) + body["limit"]])
        if path.startswith("object/sign/"):
            bucket, _, key = path[len("object/sign/"):].partition("/")
            assert body["expiresIn"] <= 600
            return self._json(200, {"signedURL": f"/object/sign/{bucket}/{key}?token=t"})
        mm = re.match(r"object/([^/]+)(?:/(.*))?$", path)
        bucket, key = mm.group(1), mm.group(2)
        if m == "POST":
            assert request.headers.get("x-upsert") == "true"
            self.objects[(bucket, key)] = request.content
            return self._json(200, {"Key": f"{bucket}/{key}"})
        if m == "GET":
            if (bucket, key) not in self.objects:
                return self._json(400, {"statusCode": "404", "error": "not_found", "message": "Object not found"})
            return httpx.Response(200, content=self.objects[(bucket, key)])
        if m == "DELETE":                                  # answers with the objects it deleted (as Storage does)
            done = [{"name": k} for k in body["prefixes"] if self.objects.pop((bucket, k), None) is not None]
            return self._json(200, done)
        return self._json(405, {})
