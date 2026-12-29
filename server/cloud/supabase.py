"""Supabase adapters (D-95 packages): data (PostgREST), storage (Storage API), spend guard (RPC to engine_* functions).

The engine uses the project's secret key, which bypasses RLS – so every query here adds the caller's user id itself
(architecture §3), exactly like InMemoryRepo. SQL: supabase/migrations/2026121400000{1,2,3}_*.sql.
Errors: network trouble / 5xx / 429 → SupabaseUnavailable (an OSError: jobs retry $0 steps, the API answers
ENGINE_DOWN, the spend guard fails closed). Other 4xx → SupabaseError. The key is never logged or put in errors.
"""
import json
import logging
import re
import time
import uuid
from datetime import datetime, timedelta, timezone, tzinfo
from urllib.parse import quote

import httpx

from .errors import ApiError
from .repo import BusinessProfile, business_detail_cols, Feedback, QuotePin, Job, KitchenConflict, KitchenVersion, MapConflict, MapVersion, Photo, Profile, Project, is_done_auto_map, latest_by_photo
from .spend import Limits, Reservation
from .storage import BUCKETS, _check


# T-036 QA blocker 1: httpx logs every request at INFO with its full URL (project URL, bucket, object path with user /
# project / photo ids). The engine logs ids and timings only (app-CLAUDE §3), so these loggers stay at WARNING – set on
# import of this module (every Supabase user imports it) and again by cloud_app after logging.basicConfig.
HTTP_LOGGERS = ("httpx", "httpcore")


def quiet_http_logs() -> None:
    for name in HTTP_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)


quiet_http_logs()


class SupabaseUnavailable(OSError):
    pass


class SupabaseError(ValueError):
    def __init__(self, status: int, code: str | None, message: str):
        super().__init__(f"supabase {status} {code or ''}".strip())
        self.status, self.code, self.message = status, code, message


def _ts(v) -> datetime | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v
    return datetime.fromisoformat(str(v).replace("Z", "+00:00"))


def _iso(d: datetime | None):
    return d.isoformat() if d else None


class SupabaseClient:
    def __init__(self, url: str, secret_key: str, *, timeout: float = 10.0, transport=None):
        if not url or not secret_key:
            raise ValueError("SUPABASE_URL and SUPABASE_SECRET_KEY are needed")
        from .config import secret_key_problem, url_problem     # T-037: never a header / URL httpx can't encode
        for name, bad in (("SUPABASE_URL", url_problem(url)), ("SUPABASE_SECRET_KEY", secret_key_problem(secret_key))):
            if bad:
                raise ValueError(f"{name} is not usable ({bad})")       # names the variable, never the value
        headers = {"apikey": secret_key}
        if secret_key.startswith("eyJ"):                     # a legacy JWT-shaped key also goes in Authorization
            headers["Authorization"] = f"Bearer {secret_key}"
        self.http = httpx.Client(base_url=url.rstrip("/"), headers=headers, timeout=timeout, transport=transport)

    def close(self):
        self.http.close()

    def _send(self, method, path, **kw) -> httpx.Response:
        try:
            r = self.http.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise SupabaseUnavailable(type(e).__name__) from None
        if r.status_code >= 500 or r.status_code == 429:
            raise SupabaseUnavailable(f"supabase {r.status_code}")
        return r

    @staticmethod
    def _fail(r: httpx.Response):
        try:
            body = r.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        raise SupabaseError(r.status_code, body.get("code") or body.get("error"),
                            str(body.get("message") or body.get("msg") or ""))

    # -- PostgREST
    def select(self, table, params, timeout=None) -> list[dict]:
        r = self._send("GET", f"/rest/v1/{table}", params=params, **({"timeout": timeout} if timeout else {}))
        if r.status_code != 200:
            self._fail(r)
        return r.json()

    def insert(self, table, row, *, on_conflict=None, resolution=None) -> list[dict]:
        prefer = ["return=representation"] + ([f"resolution={resolution}"] if resolution else [])
        params = {"on_conflict": on_conflict} if on_conflict else None
        r = self._send("POST", f"/rest/v1/{table}", params=params, json=row, headers={"Prefer": ",".join(prefer)})
        if r.status_code not in (200, 201):
            self._fail(r)
        return r.json() if r.content else []

    def update(self, table, params, values, timeout=None) -> list[dict]:
        r = self._send("PATCH", f"/rest/v1/{table}", params=params, json=values,
                       headers={"Prefer": "return=representation"}, **({"timeout": timeout} if timeout else {}))
        if r.status_code not in (200, 204):
            self._fail(r)
        return r.json() if r.content else []

    def delete(self, table, params) -> None:
        r = self._send("DELETE", f"/rest/v1/{table}", params=params)
        if r.status_code not in (200, 204):
            self._fail(r)

    def rpc(self, fn, args):
        r = self._send("POST", f"/rest/v1/rpc/{fn}", json=args)
        if r.status_code not in (200, 204):
            self._fail(r)
        return r.json() if r.content else None

    # -- Storage
    def obj_path(self, bucket, key) -> str:
        return f"/storage/v1/object/{bucket}/{quote(key)}"


# ---------------------------------------------------------------- data
def eq(v) -> str:
    return f"eq.{v}"


class SupabaseRepo:
    def __init__(self, client: SupabaseClient):
        self.c = client

    @staticmethod
    def _profile(r):
        return Profile(r["user_id"], r["tz"], r["lang"], r.get("country"))

    @staticmethod
    def _project(r):
        # closed_at: engine_core; photos_purged_at: migration 20261219000001 (read with .get: a database without it
        # yet still lists jobs)
        return Project(r["id"], r["user_id"], r["title"], r["training_consent"], _ts(r["created_at"]), r["job_number"],
                       _ts(r.get("closed_at")), _ts(r.get("photos_purged_at")), int(r.get("map_tries_deleted") or 0))

    @staticmethod
    def _photo(r):
        return Photo(r["id"], r["user_id"], r["project_id"], r["width"], r["height"], r["small_override"],
                     r["request_id"], _ts(r["created_at"]))

    @staticmethod
    def _map(r):
        return MapVersion(r["photo_id"], r["user_id"], r["version"], r["source"], r["map"], _ts(r["saved_at"]))

    @staticmethod
    def _job(r):
        return Job(id=r["id"], user_id=r["user_id"], kind=r["kind"], request_id=r["request_id"],
                   fingerprint=r["fingerprint"], photo_id=r["photo_id"], params=r["params"] or {}, status=r["status"],
                   attempts=r["attempts"], result=r["result"], error=r["error"], ledger_id=r["ledger_id"],
                   created_at=_ts(r["created_at"]), started_at=_ts(r["started_at"]), finished_at=_ts(r["finished_at"]))

    @staticmethod
    def _job_row(j: Job) -> dict:
        return {"id": j.id, "user_id": j.user_id, "kind": j.kind, "request_id": j.request_id,
                "fingerprint": j.fingerprint, "photo_id": j.photo_id, "params": j.params, "status": j.status,
                "attempts": j.attempts, "result": j.result, "error": j.error, "ledger_id": j.ledger_id,
                "created_at": _iso(j.created_at), "started_at": _iso(j.started_at), "finished_at": _iso(j.finished_at)}

    def _one(self, table, params, conv):
        rows = self.c.select(table, {**params, "limit": "1"})
        return conv(rows[0]) if rows else None

    def get_profile(self, user_id):
        return self._one("profiles", {"user_id": eq(user_id)}, self._profile)

    def put_profile(self, p):
        row = {"user_id": p.user_id, "tz": p.tz, "lang": p.lang, "updated_at": datetime.now(timezone.utc).isoformat()}
        if p.country is not None:          # T-018 (migration 20261218000001): only sent once chosen, so a database
            row["country"] = p.country     # without the column yet still takes a first login
        self.c.insert("profiles", row, on_conflict="user_id", resolution="merge-duplicates")

    def add_project(self, p):
        """One call: the next per-account job number (profiles.jobs_created, never reused) + the row (migration
        20261217000002_job_numbers.sql)."""
        n = self.c.rpc("engine_add_project", {"p_id": p.id, "p_user": p.user_id, "p_title": p.title,
                                              "p_consent": p.training_consent, "p_created": _iso(p.created_at)})
        return Project(p.id, p.user_id, p.title, p.training_consent, p.created_at, int(n))

    def get_project(self, user_id, project_id):
        return self._one("projects", {"id": eq(project_id), "user_id": eq(user_id)}, self._project)

    def list_projects(self, user_id):
        return [self._project(r) for r in self.c.select("projects", {"user_id": eq(user_id), "order": "created_at.asc"})]

    def set_training_consent(self, user_id, project_id, consent):
        rows = self.c.update("projects", {"id": eq(project_id), "user_id": eq(user_id)},
                             {"training_consent": bool(consent)})
        return self._project(rows[0]) if rows else None

    def add_photo(self, p):
        self.c.insert("photos", {"id": p.id, "user_id": p.user_id, "project_id": p.project_id, "width": p.width,
                                 "height": p.height, "small_override": p.small_override, "request_id": p.request_id,
                                 "created_at": _iso(p.created_at)})

    def get_photo(self, user_id, photo_id):
        return self._one("photos", {"id": eq(photo_id), "user_id": eq(user_id)}, self._photo)

    def photo_by_request(self, user_id, request_id):
        return self._one("photos", {"user_id": eq(user_id), "request_id": eq(request_id)}, self._photo)

    def list_photos(self, user_id, project_id):
        return [self._photo(r) for r in self.c.select(
            "photos", {"user_id": eq(user_id), "project_id": eq(project_id), "order": "created_at.asc"})]

    def latest_map(self, user_id, photo_id):
        return self._one("map_versions", {"photo_id": eq(photo_id), "user_id": eq(user_id), "order": "version.desc"},
                         self._map)

    def get_map(self, user_id, photo_id, version):
        return self._one("map_versions", {"photo_id": eq(photo_id), "user_id": eq(user_id), "version": eq(int(version))},
                         self._map)

    def first_map_marked(self, user_id, photo_id, key, value):
        # T-154: one filtered read (photo + user, then the JSON field), at most one row back; key is a fixed mark name
        if key not in ("owner_checked", "carpenter_checked"):
            raise ValueError("not a check mark")
        return self._one("map_versions", {"photo_id": eq(photo_id), "user_id": eq(user_id), f"map->>{key}": eq(str(value)),
                                          "order": "version.asc"}, self._map)

    def save_map(self, user_id, photo_id, source, map_doc, base_version):
        try:
            rows = self.c.rpc("engine_save_map", {"p_user": user_id, "p_photo": photo_id, "p_source": source,
                                                  "p_map": map_doc, "p_base": base_version})
        except SupabaseError as e:
            m = re.match(r"MAP_CONFLICT:(\d+)", e.message or "")
            if m:
                raise MapConflict(int(m.group(1)))
            if e.message == "NOT_FOUND":
                raise KeyError("photo")
            raise
        row = rows[0]
        return MapVersion(photo_id, user_id, row["version"], source, map_doc, _ts(row["saved_at"]))

    def add_job_or_existing(self, job):
        rows = self.c.insert("jobs", self._job_row(job), on_conflict="user_id,kind,request_id",
                             resolution="ignore-duplicates")
        if rows:
            return self._job(rows[0]), True
        return self.job_by_request(job.user_id, job.kind, job.request_id), False

    def job_by_request(self, user_id, kind, request_id):
        return self._one("jobs", {"user_id": eq(user_id), "kind": eq(kind), "request_id": eq(request_id)}, self._job)

    def get_job(self, user_id, job_id):
        return self._one("jobs", {"id": eq(job_id), "user_id": eq(user_id)}, self._job)

    def auto_map_jobs(self, user_id, photo_id):
        return [self._job(r) for r in self.c.select(
            "jobs", {"user_id": eq(user_id), "kind": eq("auto_map"), "photo_id": eq(photo_id)})]

    def open_photo_jobs(self, user_id, kind, photo_id):
        """T-102: one read, own rows: queued / running jobs of one kind for one photo, oldest first."""
        return [self._job(r) for r in self.c.select("jobs", {
            "user_id": eq(user_id), "kind": eq(kind), "photo_id": eq(photo_id), "status": "in.(queued,running)",
            "order": "created_at.asc"})]

    def latest_renders(self, user_id, photo_ids):
        """T-041b: one read per call (a job has at most a few photos): this user's finished render jobs of these
        photos, newest first; the "align fronts" jobs are left out here (params mode), as in the memory repo."""
        ids = [i for i in photo_ids if i]
        if not ids:
            return {}
        rows = self.c.select("jobs", {"user_id": eq(user_id), "kind": eq("render"), "status": eq("done"),
                                      "photo_id": f"in.({','.join(ids)})", "order": "finished_at.desc"})
        return latest_by_photo(self._job(r) for r in rows)

    def latest_auto_maps(self, user_id, photo_ids):
        """T-094: one read per call: this user's finished automatic-map jobs of these photos."""
        ids = [i for i in photo_ids if i]
        if not ids:
            return {}
        rows = self.c.select("jobs", {"user_id": eq(user_id), "kind": eq("auto_map"), "status": eq("done"),
                                      "photo_id": f"in.({','.join(ids)})", "order": "finished_at.desc"})
        return latest_by_photo((self._job(r) for r in rows), is_done_auto_map)

    def latest_photo_jobs(self, user_id, photo_ids):
        """T-094 r2: the photo list's one jobs read: finished renders and automatic maps of these photos, own rows."""
        ids = [i for i in photo_ids if i]
        if not ids:
            return {}, {}
        rows = [self._job(r) for r in self.c.select("jobs", {
            "user_id": eq(user_id), "kind": "in.(render,auto_map)", "status": eq("done"),
            "photo_id": f"in.({','.join(ids)})", "order": "finished_at.desc"})]
        return latest_by_photo(rows), latest_by_photo(rows, is_done_auto_map)

    def update_job(self, job):
        row = self._job_row(job)
        for k in ("id", "user_id", "kind", "request_id", "fingerprint", "photo_id", "created_at"):
            row.pop(k)
        self.c.update("jobs", {"id": eq(job.id), "user_id": eq(job.user_id)}, row)

    def set_job_result_key(self, user_id, job_id, key, value, deadline=None, tries=3):
        """T-163: compare-and-set on the result column only, in one statement - PATCH jobs SET result = (what was read
        + this key) WHERE id AND user_id AND status = 'done' AND result = (what was read). Postgres compares (jsonb
        equality) and writes together, so a write made to the job after our read makes the PATCH match no row and we
        read again; no other column is sent. No migration: same table, same secret-key path as update_job."""
        def left():                                      # T-163 r2: each request's own timeout = time left
            return None if deadline is None else deadline - time.monotonic()
        for _ in range(tries):
            if (t := left()) is not None and t <= 0:
                return False
            rows = self.c.select("jobs", {"id": eq(job_id), "user_id": eq(user_id), "limit": "1"}, timeout=t)
            cur = self._job(rows[0]) if rows else None
            if cur is None or cur.status != "done":
                return False
            old = cur.result
            flt = {"id": eq(job_id), "user_id": eq(user_id), "status": eq("done"),
                   "result": "is.null" if old is None else eq(json.dumps(old, separators=(",", ":"), sort_keys=True))}
            if (t := left()) is not None and t <= 0:
                return False
            if self.c.update("jobs", flt, {"result": {**(old or {}), key: value}}, timeout=t):
                return True
        return False

    # -- T-025: delete a photo / a job (rows; the API deletes the files first)
    def delete_photo(self, user_id, photo_id):
        if self.get_photo(user_id, photo_id) is None:
            return False
        self.c.delete("photos", {"id": eq(photo_id), "user_id": eq(user_id)})        # cascades to map versions, jobs
        return True

    def delete_project(self, user_id, project_id):
        if self.get_project(user_id, project_id) is None:
            return False
        self.c.delete("projects", {"id": eq(project_id), "user_id": eq(user_id)})    # cascades to photos, maps, jobs
        return True

    # -- T-025: close / retention (cloud/retention.py)
    def set_closed(self, user_id, project_id, when, only_if_open=False, reset_purge=False):
        params = {"id": eq(project_id), "user_id": eq(user_id)}
        if only_if_open:
            params["closed_at"] = "is.null"
        values = {"closed_at": _iso(when), **({"photos_purged_at": None} if reset_purge else {})}
        rows = self.c.update("projects", params, values)
        return self._project(rows[0]) if rows else None

    def open_projects_created_before(self, before):
        """Engine-only, every user: open jobs older than `before` (inactivity candidates)."""
        return [self._project(r) for r in self.c.select("projects", {
            "closed_at": "is.null", "created_at": f"lt.{_iso(before)}", "order": "created_at.asc"})]

    def purge_candidates(self, closed_before):
        """Engine-only, every user: closed on or before `closed_before`, no training tick, photos not yet purged."""
        return [self._project(r) for r in self.c.select("projects", {
            "closed_at": f"lte.{_iso(closed_before)}", "training_consent": "eq.false", "photos_purged_at": "is.null",
            "order": "closed_at.asc"})]

    def mark_photos_purged(self, user_id, project_id, when, closed_at):
        """One conditional PATCH (QA M1): matches only while still closed with this closed_at, un-ticked, unmarked."""
        rows = self.c.update("projects", {"id": eq(project_id), "user_id": eq(user_id), "closed_at": eq(_iso(closed_at)),
                                          "training_consent": "eq.false", "photos_purged_at": "is.null"},
                             {"photos_purged_at": _iso(when)})
        return bool(rows)

    def last_activity(self, user_id, project_id):
        """The newest of: the job's creation, its photos, their map versions and their background jobs."""
        pr = self.get_project(user_id, project_id)
        if pr is None:
            return None
        times = [pr.created_at]
        for ph in self.list_photos(user_id, project_id):
            times.append(ph.created_at)
            mv = self.latest_map(user_id, ph.id)
            if mv:
                times.append(mv.saved_at)
            for r in self.c.select("jobs", {"user_id": eq(user_id), "photo_id": eq(ph.id), "order": "created_at.desc",
                                            "limit": "1"}):
                times += [_ts(r.get("created_at")), _ts(r.get("finished_at"))]
        return max(t for t in times if t is not None)

    # -- T-033
    def delete_photo_keep_tries(self, user_id, photo_id, tries, check=False):
        """T-035: one SQL function (migration 20261221000002, one transaction): deletes the photo row and adds `tries`
        to projects.map_tries_deleted (column of 20261221000001) only when this call deleted the row. A retried or
        parallel delete finds no row and adds nothing. Function or column missing → error: the photo delete fails
        closed. check=True: the same function with p_check = true changes nothing (True = the row is there); the API
        calls it before deleting any file, so a missing function or a database outage deletes nothing (QA F1)."""
        if int(tries) < 0:
            raise ValueError("tries must be >= 0")
        done = self.c.rpc("engine_delete_photo_keep_tries", {"p_user": user_id, "p_photo": photo_id,
                                                             "p_tries": int(tries), "p_check": bool(check)})
        if not isinstance(done, bool):
            raise SupabaseError(500, None, "engine_delete_photo_keep_tries: unexpected answer")
        return done

    def open_jobs_created_before(self, before):
        """Engine-only, every user: queued / running jobs made before `before` (lost by a restart?)."""
        out = []
        for status in ("queued", "running"):
            out += [self._job(r) for r in self.c.select("jobs", {"status": eq(status), "created_at": f"lt.{_iso(before)}",
                                                                 "order": "created_at.asc"})]
        return sorted(out, key=lambda j: j.created_at)

    # T-040 (migration 20261222000002_business_profiles.sql; T-040c logo names: 20261222000003_business_logo_names.sql)
    @staticmethod
    def _business(r):
        return BusinessProfile(r["user_id"], r.get("name") or "", r.get("phone") or "", r.get("email") or "",
                               r.get("address") or "", r.get("tax_id") or "", r.get("logo_path"), _ts(r.get("updated_at")))

    def get_business(self, user_id):
        return self._one("business_profiles", {"user_id": eq(user_id)}, self._business)

    def _write_business(self, user_id, cols: dict):
        """T-040b: one upsert of ONLY these columns (PostgREST merge-duplicates = INSERT … ON CONFLICT (user_id) DO
        UPDATE SET <the columns sent>), so the details and the logo path never overwrite each other."""
        row = {"user_id": user_id, **cols, "updated_at": datetime.now(timezone.utc).isoformat()}
        rows = self.c.insert("business_profiles", row, on_conflict="user_id", resolution="merge-duplicates")
        return self._business(rows[0]) if rows else self.get_business(user_id)

    def put_business_details(self, user_id, fields):
        return self._write_business(user_id, business_detail_cols(fields))

    def swap_business_logo(self, user_id, expected, logo_path):
        """T-040c: compare-and-set in one statement – PATCH … WHERE user_id = me AND logo_path = expected (or IS NULL):
        Postgres does the check and the write together, so of two writers that saw the same value only one changes
        it. From "no logo" a missing row is made first (only user_id, ignore-duplicates: an existing row is left
        as it is), then the same conditional PATCH."""
        if expected is None:
            self.c.insert("business_profiles", {"user_id": user_id}, on_conflict="user_id",
                          resolution="ignore-duplicates")
        rows = self.c.update("business_profiles",
                             {"user_id": eq(user_id), "logo_path": "is.null" if expected is None else eq(expected)},
                             {"logo_path": logo_path, "updated_at": datetime.now(timezone.utc).isoformat()})
        return self._business(rows[0]) if rows else None

    # T-056 (migration 20261223000003_quote_pins.sql): one row per account, engine only (no browser grant)
    @staticmethod
    def _pin(r):
        return QuotePin(r["user_id"], r["algo"], r["salt"], r["hash"], int(r.get("iterations") or 0),
                        int(r.get("fails") or 0), _ts(r.get("blocked_until")), _ts(r.get("updated_at")))

    @staticmethod
    def _pin_row(p: QuotePin) -> dict:
        return {"user_id": p.user_id, "algo": p.algo, "salt": p.salt, "hash": p.hash, "iterations": int(p.iterations),
                "fails": int(p.fails), "blocked_until": _iso(p.blocked_until) if p.blocked_until else None,
                "updated_at": datetime.now(timezone.utc).isoformat()}

    def get_quote_pin(self, user_id):
        return self._one("quote_pins", {"user_id": eq(user_id)}, self._pin)

    def create_quote_pin(self, pin):
        """INSERT … ON CONFLICT (user_id) DO NOTHING: an existing code is never overwritten here (empty answer)."""
        return bool(self.c.insert("quote_pins", self._pin_row(pin), on_conflict="user_id", resolution="ignore-duplicates"))

    def replace_quote_pin(self, expected, new):
        """One conditional PATCH (WHERE user_id AND hash AND fails = what was read): Postgres compares and writes
        together, so of two writers that read the same row only one wins."""
        row = self._pin_row(new)
        row.pop("user_id")
        rows = self.c.update("quote_pins", {"user_id": eq(expected.user_id), "hash": eq(expected.hash),
                                            "fails": eq(str(int(expected.fails)))}, row)
        return bool(rows)

    def delete_quote_pin(self, user_id):
        self.c.delete("quote_pins", {"user_id": eq(user_id)})

    # T-042 P1 (migration 20261223000001_kitchens.sql): versioned like map_versions; the primary key
    # (project_id, version) turns a race between two saves of the same base into a conflict
    @staticmethod
    def _kitchen(r):
        return KitchenVersion(r["project_id"], r["user_id"], int(r["version"]), r["doc"], _ts(r.get("saved_at")))

    def latest_kitchen(self, user_id, project_id):
        return self._one("kitchens", {"project_id": eq(project_id), "user_id": eq(user_id), "order": "version.desc"},
                         self._kitchen)

    def save_kitchen(self, user_id, project_id, doc, base_version):
        if self.get_project(user_id, project_id) is None:
            raise KeyError("project")
        cur = self.latest_kitchen(user_id, project_id)
        now = cur.version if cur else 0
        if base_version != now:
            raise KitchenConflict(now)
        row = {"project_id": project_id, "user_id": user_id, "version": now + 1, "doc": doc,
               "saved_at": datetime.now(timezone.utc).isoformat()}
        try:
            rows = self.c.insert("kitchens", row)
        except SupabaseError as e:
            if e.status == 409 or e.code == "23505":
                got = self.latest_kitchen(user_id, project_id)
                raise KitchenConflict(got.version if got else now)
            raise
        return self._kitchen(rows[0]) if rows else self.latest_kitchen(user_id, project_id)

    # T-047 (migration 20261223000002_feedback.sql): unique (user_id, client_id) makes a re-sent note one row
    @staticmethod
    def _feedback(r):
        return Feedback(id=r["id"], user_id=r["user_id"], client_id=r["client_id"], screen=r["screen"], text=r["text"],
                        project_id=r.get("project_id"), photo_id=r.get("photo_id"), job_id=r.get("job_id"),
                        app_version=r.get("app_version"), created_at=_ts(r.get("created_at")),
                        received_at=_ts(r.get("received_at")))

    def _feedback_by_client(self, user_id, client_id):
        return self._one("feedback", {"user_id": eq(user_id), "client_id": eq(client_id)}, self._feedback)

    def add_feedback(self, fb):
        row = {"id": fb.id, "user_id": fb.user_id, "client_id": fb.client_id, "screen": fb.screen, "text": fb.text,
               "project_id": fb.project_id, "photo_id": fb.photo_id, "job_id": fb.job_id,
               "app_version": fb.app_version, "created_at": _iso(fb.created_at)}
        rows = self.c.insert("feedback", row, on_conflict="user_id,client_id", resolution="ignore-duplicates")
        if rows:
            return self._feedback(rows[0]), True
        got = self._feedback_by_client(fb.user_id, fb.client_id)
        if got is None:                                  # ignored as a duplicate but not found: never a silent "ok"
            raise SupabaseUnavailable("feedback row neither stored nor found")
        return got, False

    def list_feedback(self, user_id):
        return [self._feedback(r) for r in self.c.select(
            "feedback", {"user_id": eq(user_id), "order": "received_at.asc"})]

    def delete_user(self, user_id):
        self.c.delete("feedback", {"user_id": eq(user_id)})          # T-047 (also on delete cascade from auth.users)
        self.c.delete("projects", {"user_id": eq(user_id)})          # cascades to photos, map versions, jobs
        self.c.delete("profiles", {"user_id": eq(user_id)})


# ---------------------------------------------------------------- storage
class SupabaseStorage:
    """Private buckets; object name = <owner>/<path>. Same path checks as LocalDiskStorage."""

    def __init__(self, client: SupabaseClient):
        self.c = client

    def _key(self, bucket, owner, path) -> str:
        _check(bucket, owner, path)
        return f"{owner}/{path}"

    def put(self, bucket, owner, path, data: bytes) -> None:
        r = self.c._send("POST", self.c.obj_path(bucket, self._key(bucket, owner, path)), content=data,
                         headers={"Content-Type": "image/jpeg", "x-upsert": "true", "Cache-Control": "no-store"})
        if r.status_code not in (200, 201):
            self.c._fail(r)

    def get(self, bucket, owner, path) -> bytes | None:
        r = self.c._send("GET", self.c.obj_path(bucket, self._key(bucket, owner, path)))
        if r.status_code == 200:
            return r.content
        if r.status_code in (400, 404):                    # Storage answers 400 "not_found" for a missing object
            return None
        self.c._fail(r)

    def signed_url(self, bucket, owner, path, seconds: int = 600) -> str:
        """A link the browser can open for ≤ 10 min (app-CLAUDE §3). Never logged."""
        seconds = max(1, min(int(seconds), 600))
        r = self.c._send("POST", f"/storage/v1/object/sign/{bucket}/{quote(self._key(bucket, owner, path))}",
                         json={"expiresIn": seconds})
        if r.status_code != 200:
            self.c._fail(r)
        return str(self.c.http.base_url).rstrip("/") + "/storage/v1" + r.json()["signedURL"]

    def _list(self, bucket, prefix) -> list[str]:
        names, offset = [], 0
        while True:
            r = self.c._send("POST", f"/storage/v1/object/list/{bucket}",
                             json={"prefix": prefix, "limit": 1000, "offset": offset})
            if r.status_code != 200:
                self.c._fail(r)
            items = r.json()
            for it in items:
                full = f"{prefix}{it['name']}"
                if it.get("id") is None:                   # a folder
                    names += self._list(bucket, full + "/")
                else:
                    names.append(full)
            if len(items) < 1000:
                return names
            offset += 1000

    def _delete(self, bucket, names) -> int:
        for i in range(0, len(names), 500):
            r = self.c._send("DELETE", f"/storage/v1/object/{bucket}", json={"prefixes": names[i:i + 500]})
            if r.status_code != 200:
                self.c._fail(r)
        return len(names)

    def delete(self, bucket, owner, path) -> int:
        """Delete one object (e.g. one photo's training copy). Returns how many Storage says it deleted (0 or 1)."""
        r = self.c._send("DELETE", f"/storage/v1/object/{bucket}", json={"prefixes": [self._key(bucket, owner, path)]})
        if r.status_code != 200:
            self.c._fail(r)
        body = r.json() if r.content else []
        return len(body) if isinstance(body, list) else 0

    def delete_prefix(self, bucket, owner, prefix) -> int:
        """Delete every object under `<owner>/<prefix>/` in one bucket (e.g. one job's training copies)."""
        return self._delete(bucket, self._list(bucket, self._key(bucket, owner, prefix) + "/"))

    def delete_owner(self, owner: str) -> int:
        uuid.UUID(owner)
        return sum(self._delete(bucket, self._list(bucket, f"{owner}/")) for bucket in BUCKETS)


# ---------------------------------------------------------------- spend guard
def tz_name(tz: tzinfo) -> str:
    """A name Postgres understands. Fixed whole-hour offsets map to Etc/GMT∓N (note: sign is inverted there)."""
    key = getattr(tz, "key", None)
    if key:
        return key
    off = tz.utcoffset(None) if tz is not timezone.utc else timedelta(0)
    if off is None or off == timedelta(0):
        return "UTC"
    hours, rest = divmod(off.total_seconds(), 3600)
    if rest:
        raise ValueError("only whole-hour fixed offsets can be sent to the database")
    return f"Etc/GMT{'-' if hours > 0 else '+'}{abs(int(hours))}"


class SupabaseSpendGuard:
    """Calls public.engine_reserve_v2 / engine_settle / engine_spend_status_v2 (migration 20261220000001). Limits live
    in billing.limits (the owner changes them with SQL). T-030 (billing review B2): the engine's own env settings
    (`env`: SPEND_KILL_SWITCH, CAP_*) apply too, the stricter one wins. SPEND_KILL_SWITCH=on refuses KILL here, before
    any database call (so also with the database down); the CAP_* values go with every call as p_env_* and the SQL
    uses the lower of each pair."""

    def __init__(self, client: SupabaseClient, env: Limits | None = None):
        self.c, self.env = client, env

    def _env_args(self) -> dict:
        e = self.env
        if e is None:
            return {}
        return {"p_env_kill": bool(e.kill_switch), "p_env_user_maps": int(e.per_user_daily_maps),
                "p_env_daily_usd": float(e.daily_usd), "p_env_monthly_usd": float(e.monthly_usd)}

    def reserve(self, *, user_id, job_id, request_id, service, kind, est_usd, user_tz, now, grace=False) -> Reservation:
        if self.env is not None and self.env.kill_switch:              # env first, fail closed (T-030)
            raise ApiError("KILL")
        args = {"p_user": user_id, "p_job": job_id, "p_request": request_id, "p_service": service, "p_kind": kind,
                "p_est": est_usd, "p_user_tz": tz_name(user_tz), **self._env_args()}
        if grace:   # D-151: only sent for a started job past the daily count (migration 20261217000001 adds p_grace)
            args["p_grace"] = True
        res = self.c.rpc("engine_reserve_v2", args)
        if not isinstance(res, dict):
            raise SupabaseUnavailable("engine_reserve: unexpected answer")   # fail closed
        if res.get("refused"):
            params = {"limit": res["limit"]} if res.get("limit") is not None else {}
            raise ApiError(res["refused"], _ts(res.get("resets_at")), **params)
        return Reservation(str(res["ledger_id"]), int(res["maps_left_today"]), _ts(res["user_resets_at"]),
                           bool(res["repeated"]))

    def settle(self, ledger_id, actual_usd, ok, now) -> None:
        if ledger_id:
            self.c.rpc("engine_settle", {"p_ledger": ledger_id, "p_actual": float(actual_usd), "p_ok": bool(ok)})

    def expire_stale(self, now, max_age: timedelta = timedelta(hours=1)) -> int:
        """T-033: open reservations older than max_age → failed at their estimate (engine_expire_stale; run by the
        engine's maintenance thread, cloud/maintenance.py)."""
        n = self.c.rpc("engine_expire_stale", {"p_max_age": f"{int(max_age.total_seconds())} seconds"})
        return int(n or 0)

    def status(self, *, user_id, user_tz, now) -> dict:
        if user_id is None and self.env is not None and self.env.kill_switch:   # /health shows KILL even with the DB down
            return {"paused": "KILL", "paused_until": None}
        res = self.c.rpc("engine_spend_status_v2", {"p_user": user_id, "p_user_tz": tz_name(user_tz),
                                                     **self._env_args()})
        if not isinstance(res, dict):
            raise SupabaseUnavailable("engine_spend_status: unexpected answer")
        out = {"paused": res.get("paused"), "paused_until": _iso(_ts(res.get("paused_until")))}
        if user_id is not None:
            out.update(maps_left_today=int(res["maps_left_today"]), maps_per_day=int(res["maps_per_day"]),
                       maps_reset_at=_iso(_ts(res["maps_reset_at"])))
        return out
