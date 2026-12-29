"""Rows behind an adapter: in memory now, Supabase Postgres with RLS later (architecture §5, app-CLAUDE §4).

Every row has `user_id`; every read takes the caller's user id and returns None for another user's row (the API
answers 404, so it doesn't even tell whether the row exists). Mirrors the future RLS policies; the cross-user test
(tests/test_cloud_api.py) covers every table here.
TODO(data-supabase): `SupabaseRepo` (tables profiles, projects, photos, maps, jobs + RLS migration in
supabase/migrations/) – needs an HTTP client package, awaiting the owner. The engine will use the secret key, which
bypasses RLS, so these same per-user checks stay in the engine (architecture §3).
"""
import copy
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Protocol


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid.uuid4())


@dataclass
class Profile:
    user_id: str
    tz: str
    lang: str = "he"
    country: str | None = None    # T-018: US / IL (schema/locales.json); None until the carpenter chose it


@dataclass
class BusinessProfile:
    """T-040: the carpenter's business details for the customer's estimate (table business_profiles, one per account).
    `logo_path`: `<user_id>/business/logo-<token>.png|jpg` in the private `photos` bucket (T-040c: a new name per
    upload; the older `logo.png|jpg` form is still read), None = no logo."""
    user_id: str
    name: str = ""
    phone: str = ""
    email: str = ""
    address: str = ""
    tax_id: str = ""
    logo_path: str | None = None
    updated_at: datetime | None = None


@dataclass
class QuotePin:
    """T-056: the carpenter's price-screen code, one per account (table quote_pins, engine only, no browser grant).
    Never the code itself: `algo` pbkdf2-sha256 (salt, iterations, hash) or device-sha256 (a code that was set on a
    device before T-056 and moved here as its salted hash: sha256("<salt>:<code>"); turned into pbkdf2 at its first
    right check). `fails` / `blocked_until`: the wrong tries (cloud/quote_pin.py, same rule as web core/quoteFlow)."""
    user_id: str
    algo: str
    salt: str
    hash: str
    iterations: int = 0
    fails: int = 0
    blocked_until: datetime | None = None
    updated_at: datetime | None = None


BUSINESS_DETAILS = ("name", "phone", "email", "address", "tax_id")


def business_detail_cols(fields: dict) -> dict:
    """T-040b: the details write takes the text fields only – never logo_path (a ValueError, so a caller can't slip it
    in)."""
    bad = set(fields) - set(BUSINESS_DETAILS)
    if bad:
        raise ValueError(f"not business detail fields: {sorted(bad)}")
    return {k: str(v) for k, v in fields.items()}


@dataclass
class KitchenVersion:
    """T-042 P1 (D-211): one saved version of a job's kitchen document (table kitchens, versioned like map_versions)."""
    project_id: str
    user_id: str
    version: int
    doc: dict
    saved_at: datetime


@dataclass
class Feedback:
    """T-047 (D-101): one feedback note (table feedback). `client_id` = the note's id from the device (a re-send is the
    same note); `created_at` = the note's own time (clamped by the engine), `received_at` = when the server took it.
    Never a photo or a map: ids only besides the screen id and the text."""
    id: str
    user_id: str
    client_id: str
    screen: str
    text: str
    project_id: str | None = None
    photo_id: str | None = None
    job_id: str | None = None
    app_version: str | None = None
    created_at: datetime | None = None
    received_at: datetime | None = None


class KitchenConflict(Exception):
    def __init__(self, current: int):
        super().__init__(current)
        self.current = current


@dataclass
class Project:
    id: str
    user_id: str
    title: str
    training_consent: bool
    created_at: datetime
    number: int = 0               # per-account job number, set by the repo on add_project; never reused
    closed_at: datetime | None = None         # T-025: closed by the carpenter or by inactivity (cloud/retention.py)
    photos_purged_at: datetime | None = None  # T-025: when the retention purge deleted its photos (rows stay)
    map_tries_deleted: int = 0    # T-033: D-151 cap tries of this job's deleted photos; only goes up, so deleting
                                  # and re-uploading a photo never gives the grace back


@dataclass
class Photo:
    id: str
    user_id: str
    project_id: str
    width: int
    height: int
    small_override: bool          # D-37: carpenter chose "use it anyway" on a < 1600 px photo (logged on the job)
    request_id: str
    created_at: datetime


@dataclass
class MapVersion:
    photo_id: str
    user_id: str
    version: int
    source: str                   # auto | edit
    map: dict
    saved_at: datetime


@dataclass
class Job:
    id: str
    user_id: str
    kind: str                     # auto_map | render
    request_id: str
    fingerprint: str              # what was asked; a reused request id with another fingerprint is refused
    photo_id: str
    params: dict
    status: str = "queued"        # queued | running | done | failed
    attempts: int = 0
    result: dict | None = None
    error: dict | None = None     # {"reason", "params", "resets_at"}
    ledger_id: str | None = None
    created_at: datetime = field(default_factory=now_utc)
    started_at: datetime | None = None
    finished_at: datetime | None = None


def is_preview_render(j: "Job") -> bool:
    """T-041b: a finished colour preview (POST /jobs/render). Kind "render" also holds the "align fronts" jobs (params
    mode "straighten", T-023); those are a separate view, not the photo's preview."""
    return j.kind == "render" and j.status == "done" and (j.params or {}).get("mode") != "straighten"


def latest_by_photo(jobs, keep=None) -> dict[str, "Job"]:
    """T-041b: the newest finished preview per photo (by finished_at, then created_at), from any list of jobs.
    `keep` (T-094): another test for which jobs count (default: a finished preview render)."""
    out: dict[str, Job] = {}
    for j in jobs:
        if not (keep or is_preview_render)(j):
            continue
        key = (j.finished_at or j.created_at, j.created_at)
        cur = out.get(j.photo_id)
        if cur is None or key > (cur.finished_at or cur.created_at, cur.created_at):
            out[j.photo_id] = j
    return out


def is_done_auto_map(j: "Job") -> bool:
    return j.kind == "auto_map" and j.status == "done"


def map_unfinished(j: "Job | None") -> str | None:
    """T-094: the photo's newest finished automatic map came back unfinished (result finished false) and the
    carpenter has not marked it checked (result checked_at): 'deadline' / 'turns'; else None. Kept on the job row,
    so it survives a reload, map edits (new map versions) and other devices; only the explicit mark clears it."""
    r = (j.result or {}) if j is not None else {}
    if r.get("finished") is not False or r.get("checked_at"):
        return None
    return "deadline" if r.get("reason") == "deadline" else "turns"


class Repo(Protocol):
    def get_profile(self, user_id: str) -> Profile | None: ...
    def put_profile(self, p: Profile) -> None: ...
    def add_project(self, p: Project) -> Project: ...
    def get_project(self, user_id: str, project_id: str) -> Project | None: ...
    def list_projects(self, user_id: str) -> list[Project]: ...
    def set_training_consent(self, user_id: str, project_id: str, consent: bool) -> Project | None: ...
    def add_photo(self, p: Photo) -> None: ...
    def get_photo(self, user_id: str, photo_id: str) -> Photo | None: ...
    def photo_by_request(self, user_id: str, request_id: str) -> Photo | None: ...
    def list_photos(self, user_id: str, project_id: str) -> list[Photo]: ...
    def latest_map(self, user_id: str, photo_id: str) -> MapVersion | None: ...
    def get_map(self, user_id: str, photo_id: str, version: int) -> MapVersion | None: ...
    def first_map_marked(self, user_id: str, photo_id: str, key: str, value: str) -> MapVersion | None:
        """T-154: the oldest saved version of this photo's map whose `key` (a check mark) equals `value`, or None."""
        ...
    def save_map(self, user_id: str, photo_id: str, source: str, map_doc: dict, base_version: int | None) -> MapVersion: ...
    def add_job_or_existing(self, job: Job) -> tuple[Job, bool]: ...
    def job_by_request(self, user_id: str, kind: str, request_id: str) -> Job | None: ...
    def get_job(self, user_id: str, job_id: str) -> Job | None: ...
    def update_job(self, job: Job) -> None: ...
    def set_job_result_key(self, user_id: str, job_id: str, key: str, value, deadline: float | None = None) -> bool:
        """T-163: set ONE key of a finished (done) job's result and nothing else: no other key, column or status is
        written, and a write made to the job meanwhile is never lost (key-level merge / compare-and-set). False when
        the job is gone, not done or kept changing. r2: `deadline` (time.monotonic()): no request starts after it and
        none waits past it (False)."""
        ...
    def auto_map_jobs(self, user_id: str, photo_id: str) -> list[Job]:
        """Every automatic-map job of this photo (any status), for the D-151 grace rule."""
        ...
    def open_photo_jobs(self, user_id: str, kind: str, photo_id: str) -> list[Job]:
        """T-102: this user's queued / running jobs of one kind for one photo (own rows only), oldest first."""
        ...
    def latest_renders(self, user_id: str, photo_ids: list[str]) -> dict[str, Job]:
        """T-041b: this user's newest finished preview render per photo (photos without one are left out). Own rows
        only: another user's photo ids give nothing."""
        ...
    def latest_auto_maps(self, user_id: str, photo_ids: list[str]) -> dict[str, Job]:
        """T-094: this user's newest finished automatic-map job per photo (own rows only)."""
        ...
    def latest_photo_jobs(self, user_id: str, photo_ids: list[str]) -> tuple[dict[str, Job], dict[str, Job]]:
        """T-094 r2: (latest_renders, latest_auto_maps) of these photos in ONE read (the photo list stays one jobs read)."""
        ...
    def delete_user(self, user_id: str) -> None: ...
    def get_business(self, user_id: str) -> BusinessProfile | None: ...
    # T-040b: column-limited writes – the details never touch logo_path and the logo never touches the details, so
    # a details save and a logo upload running at the same time can't overwrite each other (row made if missing)
    def put_business_details(self, user_id: str, fields: dict[str, str]) -> BusinessProfile: ...
    # T-040c: compare-and-set – logo_path becomes `logo_path` only if it is still `expected` (no row = None); else
    # nothing changes and None is returned. Each upload has its own file name, so a path once replaced is never named
    # again and its file can be deleted safely.
    def swap_business_logo(self, user_id: str, expected: str | None, logo_path: str | None) -> BusinessProfile | None: ...
    # T-042 P1: the job's kitchen (latest version or None; a save is version base + 1, another base → KitchenConflict)
    def latest_kitchen(self, user_id: str, project_id: str) -> KitchenVersion | None: ...
    def save_kitchen(self, user_id: str, project_id: str, doc: dict, base_version: int) -> KitchenVersion: ...
    # T-056: the price-screen code. create = only when the account has none (False: one exists); replace = only if
    # the row is still `expected` (same hash and wrong-try count: a compare-and-set, so two checks at once can't lose a
    # wrong try or bring back a replaced code); False = it changed meanwhile.
    def get_quote_pin(self, user_id: str) -> QuotePin | None: ...
    def create_quote_pin(self, pin: QuotePin) -> bool: ...
    def replace_quote_pin(self, expected: QuotePin, new: QuotePin) -> bool: ...
    def delete_quote_pin(self, user_id: str) -> None: ...
    # T-047: feedback notes. Same user + client_id → the stored note and False (a re-send is stored once).
    def add_feedback(self, fb: Feedback) -> tuple[Feedback, bool]: ...
    def list_feedback(self, user_id: str) -> list[Feedback]: ...
    # T-025: delete a photo / a job (rows only; the API deletes the files first). False = not this user's / not found.
    def delete_photo(self, user_id: str, photo_id: str) -> bool: ...
    def delete_project(self, user_id: str, project_id: str) -> bool: ...
    # T-025: close and retention (cloud/retention.py). The three "every user" calls are engine-only (the purge).
    def set_closed(self, user_id: str, project_id: str, when: datetime | None,
                   only_if_open: bool = False, reset_purge: bool = False) -> Project | None:
        """reset_purge: an opened-again job that was purged becomes a candidate again (its new photos get the same
        retention); only sent when the job WAS purged, so a database without the column still opens jobs."""
        ...
    def open_projects_created_before(self, before: datetime) -> list[Project]: ...
    def purge_candidates(self, closed_before: datetime) -> list[Project]: ...
    def mark_photos_purged(self, user_id: str, project_id: str, when: datetime, closed_at: datetime) -> bool:
        """Conditional (QA M1): only while the job is still closed with this closed_at and not yet marked. True =
        marked."""
        ...
    def last_activity(self, user_id: str, project_id: str) -> datetime | None: ...
    # T-033: D-151 cap tries kept when a photo is deleted; jobs lost by a restart (engine-only, every user)
    def delete_photo_keep_tries(self, user_id: str, photo_id: str, tries: int, check: bool = False) -> bool:
        """T-035: delete the photo row (cascade: maps, jobs) AND add `tries` to its job's map_tries_deleted in one
        step: both or neither. True = this call deleted the row (and added); False = the row was already gone (a
        retried or parallel delete), nothing added. So a retried delete can never count the tries twice.
        check=True (QA F1): change nothing, only run the same step's check (True = the row is there); it fails the
        same way the real step would (database down, function missing), so the API can stop before deleting files."""
        ...
    def open_jobs_created_before(self, before: datetime) -> list[Job]: ...


class MapConflict(Exception):
    def __init__(self, current: int):
        super().__init__(current)
        self.current = current


class InMemoryRepo:
    def __init__(self):
        self._lock = threading.RLock()
        self._profiles: dict[str, Profile] = {}
        self._projects: dict[str, Project] = {}
        self._photos: dict[str, Photo] = {}
        self._maps: dict[str, list[MapVersion]] = {}
        self._jobs: dict[str, Job] = {}
        self._business: dict[str, BusinessProfile] = {}     # T-040: user id -> business details
        self._kitchens: dict[str, list[KitchenVersion]] = {}  # T-042: project id -> kitchen versions
        self._feedback: dict[tuple[str, str], Feedback] = {}    # T-047: (user id, client id) -> note
        self._pins: dict[str, QuotePin] = {}                    # T-056: user id -> price-screen code (hashed)
        self._jobs_created: dict[str, int] = {}     # per-account job counter (only goes up; like profiles.jobs_created)

    @staticmethod
    def _own(row, user_id):
        return copy.deepcopy(row) if row is not None and row.user_id == user_id else None

    def get_profile(self, user_id):
        with self._lock:
            return copy.deepcopy(self._profiles.get(user_id))

    def put_profile(self, p):
        with self._lock:
            self._profiles[p.user_id] = copy.deepcopy(p)

    def add_project(self, p):
        with self._lock:
            n = self._jobs_created.get(p.user_id, 0) + 1
            self._jobs_created[p.user_id] = n
            p = copy.deepcopy(p)
            p.number = n
            self._projects[p.id] = p
            return copy.deepcopy(p)

    def get_project(self, user_id, project_id):
        with self._lock:
            return self._own(self._projects.get(project_id), user_id)

    def list_projects(self, user_id):
        with self._lock:
            return [copy.deepcopy(p) for p in self._projects.values() if p.user_id == user_id]

    def set_training_consent(self, user_id, project_id, consent):
        with self._lock:
            pr = self._projects.get(project_id)
            if pr is None or pr.user_id != user_id:
                return None
            pr.training_consent = bool(consent)
            return copy.deepcopy(pr)

    def add_photo(self, p):
        with self._lock:
            self._photos[p.id] = copy.deepcopy(p)

    def get_photo(self, user_id, photo_id):
        with self._lock:
            return self._own(self._photos.get(photo_id), user_id)

    def photo_by_request(self, user_id, request_id):
        with self._lock:
            return next((copy.deepcopy(p) for p in self._photos.values()
                         if p.user_id == user_id and p.request_id == request_id), None)

    def list_photos(self, user_id, project_id):
        with self._lock:
            return sorted((copy.deepcopy(p) for p in self._photos.values()
                           if p.user_id == user_id and p.project_id == project_id), key=lambda p: p.created_at)

    def latest_map(self, user_id, photo_id):
        with self._lock:
            vs = [v for v in self._maps.get(photo_id, []) if v.user_id == user_id]
            return copy.deepcopy(vs[-1]) if vs else None

    def get_map(self, user_id, photo_id, version):
        with self._lock:
            return next((copy.deepcopy(v) for v in self._maps.get(photo_id, [])
                         if v.user_id == user_id and v.version == version), None)

    def first_map_marked(self, user_id, photo_id, key, value):
        with self._lock:
            return next((copy.deepcopy(v) for v in self._maps.get(photo_id, [])
                         if v.user_id == user_id and isinstance(v.map, dict) and v.map.get(key) == value), None)

    def save_map(self, user_id, photo_id, source, map_doc, base_version):
        with self._lock:
            photo = self._photos.get(photo_id)
            if photo is None or photo.user_id != user_id:
                raise KeyError("photo")
            vs = self._maps.setdefault(photo_id, [])
            cur = vs[-1].version if vs else 0
            if base_version is not None and base_version != cur:
                raise MapConflict(cur)
            v = MapVersion(photo_id, user_id, cur + 1, source, copy.deepcopy(map_doc), now_utc())
            vs.append(v)
            return copy.deepcopy(v)

    def add_job_or_existing(self, job):
        """Same user + kind + request id → the existing job (double tap / retry runs once, app-CLAUDE §5)."""
        with self._lock:
            for j in self._jobs.values():
                if j.user_id == job.user_id and j.kind == job.kind and j.request_id == job.request_id:
                    return copy.deepcopy(j), False
            self._jobs[job.id] = copy.deepcopy(job)
            return copy.deepcopy(job), True

    def job_by_request(self, user_id, kind, request_id):
        with self._lock:
            return next((copy.deepcopy(j) for j in self._jobs.values()
                         if j.user_id == user_id and j.kind == kind and j.request_id == request_id), None)

    def get_job(self, user_id, job_id):
        with self._lock:
            return self._own(self._jobs.get(job_id), user_id)

    def auto_map_jobs(self, user_id, photo_id):
        with self._lock:
            return [copy.deepcopy(j) for j in self._jobs.values()
                    if j.user_id == user_id and j.kind == "auto_map" and j.photo_id == photo_id]

    def open_photo_jobs(self, user_id, kind, photo_id):
        with self._lock:
            return sorted((copy.deepcopy(j) for j in self._jobs.values() if j.user_id == user_id and j.kind == kind
                           and j.photo_id == photo_id and j.status in ("queued", "running")),
                          key=lambda j: j.created_at)

    def latest_renders(self, user_id, photo_ids):
        want = set(photo_ids)
        with self._lock:
            return {k: copy.deepcopy(v) for k, v in latest_by_photo(
                j for j in self._jobs.values() if j.user_id == user_id and j.photo_id in want).items()}

    def latest_auto_maps(self, user_id, photo_ids):
        want = set(photo_ids)
        with self._lock:
            return {k: copy.deepcopy(v) for k, v in latest_by_photo(
                (j for j in self._jobs.values() if j.user_id == user_id and j.photo_id in want), is_done_auto_map).items()}

    def latest_photo_jobs(self, user_id, photo_ids):
        return self.latest_renders(user_id, photo_ids), self.latest_auto_maps(user_id, photo_ids)

    def update_job(self, job):
        with self._lock:
            if job.id in self._jobs and self._jobs[job.id].user_id == job.user_id:
                self._jobs[job.id] = copy.deepcopy(job)

    def set_job_result_key(self, user_id, job_id, key, value, deadline=None):
        if deadline is not None and time.monotonic() >= deadline:
            return False
        with self._lock:                                 # one key merged under the lock: nothing else is written
            j = self._jobs.get(job_id)
            if j is None or j.user_id != user_id or j.status != "done":
                return False
            j.result = {**(j.result or {}), key: copy.deepcopy(value)}
            return True

    def _drop_photos(self, ids):
        for pid in ids:
            self._photos.pop(pid, None)
            self._maps.pop(pid, None)
        for k in [k for k, j in self._jobs.items() if j.photo_id in ids]:
            del self._jobs[k]

    def delete_photo(self, user_id, photo_id):
        with self._lock:
            ph = self._photos.get(photo_id)
            if ph is None or ph.user_id != user_id:
                return False
            self._drop_photos({photo_id})
            return True

    def delete_project(self, user_id, project_id):
        with self._lock:
            pr = self._projects.get(project_id)
            if pr is None or pr.user_id != user_id:
                return False
            self._drop_photos({k for k, p in self._photos.items() if p.project_id == project_id})
            self._kitchens.pop(project_id, None)        # T-042: on delete cascade
            del self._projects[project_id]
            return True

    def set_closed(self, user_id, project_id, when, only_if_open=False, reset_purge=False):
        with self._lock:
            pr = self._projects.get(project_id)
            if pr is None or pr.user_id != user_id or (only_if_open and pr.closed_at is not None):
                return None
            pr.closed_at = when
            if reset_purge:
                pr.photos_purged_at = None
            return copy.deepcopy(pr)

    def open_projects_created_before(self, before):
        with self._lock:
            return sorted((copy.deepcopy(p) for p in self._projects.values()
                           if p.closed_at is None and p.created_at < before), key=lambda p: p.created_at)

    def purge_candidates(self, closed_before):
        with self._lock:
            return sorted((copy.deepcopy(p) for p in self._projects.values()
                           if p.closed_at is not None and p.closed_at <= closed_before and not p.training_consent
                           and p.photos_purged_at is None), key=lambda p: p.closed_at)

    def mark_photos_purged(self, user_id, project_id, when, closed_at):
        with self._lock:
            pr = self._projects.get(project_id)
            if (pr is None or pr.user_id != user_id or pr.closed_at is None or pr.closed_at != closed_at
                    or pr.photos_purged_at is not None or pr.training_consent):
                return False
            pr.photos_purged_at = when
            return True

    def last_activity(self, user_id, project_id):
        with self._lock:
            pr = self._projects.get(project_id)
            if pr is None or pr.user_id != user_id:
                return None
            times = [pr.created_at]
            for ph in (p for p in self._photos.values() if p.project_id == project_id):
                times.append(ph.created_at)
                times += [v.saved_at for v in self._maps.get(ph.id, [])]
                for j in self._jobs.values():
                    if j.photo_id == ph.id:
                        times += [j.created_at, j.finished_at]
            return max(t for t in times if t is not None)

    def delete_photo_keep_tries(self, user_id, photo_id, tries, check=False):
        if int(tries) < 0:
            raise ValueError("tries must be >= 0")
        with self._lock:                                    # one lock: the row delete and the add are one step
            ph = self._photos.get(photo_id)
            if ph is None or ph.user_id != user_id:
                return False
            if check:
                return True
            pr = self._projects.get(ph.project_id)
            self._drop_photos({photo_id})
            if pr is not None and pr.user_id == user_id:
                pr.map_tries_deleted += int(tries)
            return True

    def open_jobs_created_before(self, before):
        with self._lock:
            return sorted((copy.deepcopy(j) for j in self._jobs.values() if j.status in ("queued", "running")
                           and j.created_at is not None and j.created_at < before), key=lambda j: j.created_at)

    def get_business(self, user_id):
        with self._lock:
            return copy.deepcopy(self._business.get(user_id))

    def _write_business(self, user_id, cols: dict):
        with self._lock:                                 # one row, only these columns changed
            b = self._business.get(user_id) or BusinessProfile(user_id)
            for k, v in cols.items():
                setattr(b, k, v)
            b.updated_at = now_utc()
            self._business[user_id] = b
            return copy.deepcopy(b)

    def put_business_details(self, user_id, fields):
        return self._write_business(user_id, business_detail_cols(fields))

    def swap_business_logo(self, user_id, expected, logo_path):
        with self._lock:                                 # the read and the write under one lock: a compare-and-set
            b = self._business.get(user_id)
            if (b.logo_path if b else None) != expected:
                return None
            return self._write_business(user_id, {"logo_path": logo_path})

    def latest_kitchen(self, user_id, project_id):
        with self._lock:
            vs = [v for v in self._kitchens.get(project_id, []) if v.user_id == user_id]
            return copy.deepcopy(vs[-1]) if vs else None

    def save_kitchen(self, user_id, project_id, doc, base_version):
        with self._lock:
            pr = self._projects.get(project_id)
            if pr is None or pr.user_id != user_id:
                raise KeyError("project")
            vs = self._kitchens.setdefault(project_id, [])
            cur = vs[-1].version if vs else 0
            if base_version != cur:
                raise KitchenConflict(cur)
            v = KitchenVersion(project_id, user_id, cur + 1, copy.deepcopy(doc), now_utc())
            vs.append(v)
            return copy.deepcopy(v)

    def get_quote_pin(self, user_id):
        with self._lock:
            return copy.deepcopy(self._pins.get(user_id))

    def create_quote_pin(self, pin):
        with self._lock:                                 # primary key user_id: one code per account
            if pin.user_id in self._pins:
                return False
            pin = copy.deepcopy(pin)
            pin.updated_at = now_utc()
            self._pins[pin.user_id] = pin
            return True

    def replace_quote_pin(self, expected, new):
        with self._lock:                                 # the compare and the write under one lock
            cur = self._pins.get(expected.user_id)
            if cur is None or (cur.hash, cur.fails) != (expected.hash, expected.fails) or new.user_id != expected.user_id:
                return False
            new = copy.deepcopy(new)
            new.updated_at = now_utc()
            self._pins[new.user_id] = new
            return True

    def delete_quote_pin(self, user_id):
        with self._lock:
            self._pins.pop(user_id, None)

    def add_feedback(self, fb):
        with self._lock:                                 # unique (user_id, client_id), like the table
            key = (fb.user_id, fb.client_id)
            if key in self._feedback:
                return copy.deepcopy(self._feedback[key]), False
            fb = copy.deepcopy(fb)
            fb.received_at = fb.received_at or now_utc()
            self._feedback[key] = fb
            return copy.deepcopy(fb), True

    def list_feedback(self, user_id):
        with self._lock:
            return sorted((copy.deepcopy(f) for (u, _), f in self._feedback.items() if u == user_id),
                          key=lambda f: f.received_at)

    def delete_user(self, user_id):
        with self._lock:
            self._profiles.pop(user_id, None)
            for k in [k for k in self._feedback if k[0] == user_id]:
                del self._feedback[k]                   # T-047: auth.users on delete cascade
            for pid in [k for k, vs in self._kitchens.items() if vs and vs[0].user_id == user_id]:
                del self._kitchens[pid]                 # T-042: with the account's jobs
            self._business.pop(user_id, None)           # T-040: goes with the profile (on delete cascade)
            self._pins.pop(user_id, None)               # T-056: the price-screen code too (on delete cascade)
            self._jobs_created.pop(user_id, None)       # the account is gone (its profile and counter too)
            for d in (self._projects, self._photos, self._jobs):
                for k in [k for k, v in d.items() if v.user_id == user_id]:
                    del d[k]
            for pid in list(self._maps):
                self._maps[pid] = [v for v in self._maps[pid] if v.user_id != user_id]
                if not self._maps[pid]:
                    del self._maps[pid]
