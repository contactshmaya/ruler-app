"""Ruler cloud engine API v1 (architecture §1a: the product boundary for the web app and the later native app).

Breaking changes go to /api/v2; /api/v1 keeps working while any app in the field uses it. The committed OpenAPI file
`server/openapi/v1.json` must equal this app's schema (test + scripts/export_openapi.py).
Every route except /health needs `Authorization: Bearer <Supabase access token>`; every row and file is the caller's.
"""
import logging
import math
import re
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool

from .accounts import MemoryAccounts, SupabaseAccounts
from .auth import FakeVerifier, Identity, SupabaseVerifier, Verifier
from .config import ConfigError, Settings, resolve_tz
from .elevation import ElevationError, elevation_json
from .dates import format_day
from .locale import COUNTRIES, pdf_pagesize, resolve_country
from . import openings as OP
from .elevation_pdf import MAX_MM, MIN_MM, ElevationTimeout, FontMissing, ScaleInvalid, TooManyFronts, build_pdf
from .errors import ApiError, pick_lang
from .jobs import JobRunner, photo_path, render_path
from .limits import BodyLimit, InFlight, RateLimiter
from .maintenance import Maintenance
from .mapdoc import MapInvalid, marks_digest, stale_marks, validate_map
from .photos import clean_photo
from .providers import make_map_provider, make_render_engine
from .straighten import make_straightener
from .repo import InMemoryRepo, Job, Photo, Profile, Project, MapConflict, map_unfinished, new_id, now_utc
from .spend import InMemorySpendGuard, Limits
from .storage import LocalDiskStorage
from .training import delete_copy as delete_training_copy, withdraw as withdraw_training
from . import retention
from . import business                                      # T-040
from . import quote_pin                                     # T-056
from . import kitchen                                       # T-042 P1
from . import feedback                                      # T-047
from . import sim as SIM                                    # T-073
from .supabase import SupabaseClient, SupabaseError, SupabaseRepo, SupabaseSpendGuard, SupabaseStorage, SupabaseUnavailable

API_VERSION = "1.0.0"
COMMIT_ENV = "RAILWAY_GIT_COMMIT_SHA"                       # T-087: set by Railway on every deploy
_SHA = re.compile(r"[0-9a-fA-F]{7,40}")


def deployed_commit(environ=None) -> str:
    """T-087: the short sha of the deployed commit for the open /health route, or "unknown". Only this one variable
    is read, and only its first 7 characters ever leave, after the whole value is checked to be a 7–40 char hex sha."""
    import os
    v = (os.environ if environ is None else environ).get(COMMIT_ENV)
    if not isinstance(v, str) or not _SHA.fullmatch(v):
        return "unknown"
    return v[:7]
log = logging.getLogger("ruler.engine.api")
COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
UPLOAD_PATH = re.compile(r"^/api/v1/projects/[^/]+/photos/?$")     # T-030 item 5: the one body that may be big
LOGIN_OK = "ruler.login_ok"     # T-035: set on the request scope once the login check passed (BodyLimit drain cap)
JPEG_HEADERS = {"Cache-Control": "private, no-store"}
PDF_HEADERS = {"Cache-Control": "private, no-store"}


# ---------------------------------------------------------------- response / request models (→ OpenAPI)
class ErrorBody(BaseModel):
    reason: str = Field(description="Reason code; the app shows its own he/en text for it (D-13)")
    message: str = Field(description="The server's text for the reason, in the caller's language (fallback)")
    resets_at: str | None = Field(None, description="When the limit ends (ISO time), where known")
    params: dict[str, Any] | None = None


ERRORS = {s: {"model": ErrorBody} for s in (401, 403, 404, 409, 413, 415, 422, 429, 500, 501, 502, 503, 504)}


class ServiceState(BaseModel):
    available: bool
    reason: str | None = None
    paused_until: str | None = None


class Health(BaseModel):
    ok: bool
    api: str
    env: str | None = Field(None, description="The engine's RULER_ENV outside production; null in production (T-033: "
                                              "no environment detail on the open route)")
    auto_map: ServiceState
    render: ServiceState = Field(description="T-049: available + RENDER_OFF only; why it is off (asset gate / "
                                                "self-test code) is in the engine's log, never on this open route")
    straighten: ServiceState | None = Field(None, description="T-023: the \"align fronts\" preview step (D-176); "
                                            "off unless STRAIGHTEN_PREVIEW is set and, for the engine, the pack has it on")
    commit: str = Field("unknown", description="T-087: the deployed commit, the first 7 characters of "
                        "RAILWAY_GIT_COMMIT_SHA; \"unknown\" when it is not set or not a 7–40 character hex sha")


class Limit(BaseModel):
    maps_left_today: int
    maps_per_day: int
    maps_reset_at: str
    paused: str | None = None
    paused_until: str | None = None


# T-018: the account countries (schema/locales.json; US first). Adding one there adds it here.
Country = Literal[COUNTRIES]  # type: ignore[valid-type]


class Me(BaseModel):
    user_id: str
    tz: str
    lang: Literal["he", "en"]
    country: Country | None = Field(None, description="The account's country (dates, currency of new quotes, PDF paper); "
                                                      "null until the carpenter chose it (first sign-in)")
    limits: Limit


class MeUpdate(BaseModel):
    tz: str | None = Field(None, max_length=64, description="IANA time zone; the daily map quota resets at its midnight")
    lang: Literal["he", "en"] | None = None
    country: Country | None = Field(None, description="The account's country. Display only: no stored money changes; "
                                                      "existing quotes keep their own currency")


class ProjectIn(BaseModel):
    title: str = Field("", max_length=120, description="Carpenter's own label; never logged")
    training_consent: bool = Field(False, description="Photos may also be used for internal quality control (off by default)")


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    training_consent: bool | None = Field(None, description="The carpenter's per-job tick on the photo-upload screen "
                                          "(D-156, opt-in). false deletes every training copy of this job")
    closed: bool | None = Field(None, description="T-025: close the job (true) or open it again (false). A closed job "
                                "without the training tick has its photos and renders deleted "
                                f"{retention.PHOTO_RETENTION_DAYS} days after closing (D-17). At least one field is needed")


class LatestRender(BaseModel):
    job_id: str = Field(description="The render job; its image is GET /api/v1/jobs/{job_id}/image (owner only)")
    color: str = Field(description="The colour it was painted in (#RRGGBB)")
    finished_at: str
    map_version: int = Field(description="The map version it was painted from")
    worktop_trimmed: list[str] = Field(default_factory=list, description=(
        "T-145: ids of the fronts T-144's worktop band trimmed in this render (the photo stays over the worktop's "
        "lip; the map's top line - and so the quoted size - is still too high, so the carpenter checks it); "
        "empty when none, or for a render from before T-144"))


class PhotoOut(BaseModel):
    photo_id: str
    project_id: str
    width: int
    height: int
    small_override: bool
    created_at: str
    latest_render: LatestRender | None = Field(None, description="T-041b: the photo's newest finished colour preview "
                                               "(\"align fronts\" jobs not included), so it shows after a reload and on "
                                               "every device; null = none yet, or the job's photos were deleted (D-17)")
    map_unfinished: Literal["deadline", "turns"] | None = Field(
        None, description="T-094: the photo's newest automatic map came back unfinished ('deadline' = it ran out of "
                          "time, 'turns' = it stopped early) and has not been marked checked (POST "
                          "/api/v1/photos/{photo_id}/map/checked); map edits do not clear it; null = none")


class MapCheckedOut(BaseModel):
    photo_id: str
    map_unfinished: Literal["deadline", "turns"] | None = Field(None, description="T-094: always null after the mark")


class ProjectOut(BaseModel):
    project_id: str
    job_number: int = Field(description="Per-account job number from 1, never reused; shown when the job has no name")
    title: str
    training_consent: bool
    created_at: str
    closed_at: str | None = Field(None, description="T-025: when the job was closed (by the carpenter, or "
                                  f"{retention.INACTIVE_CLOSE_MONTHS} months after its last activity); null = open")
    photos_delete_at: str | None = Field(None, description="T-025: when the retention purge will delete this job's "
                                         "photos and renders; null = not planned (open, training tick, or done)")
    photos_deleted_at: str | None = Field(None, description="T-025: when the retention purge deleted them (the job, "
                                          "maps and photo sizes stay)")
    photos: list[PhotoOut] = []


class MapIn(BaseModel):
    map: dict[str, Any]
    base_version: int | None = Field(None, description="Version this edit started from; another version now → 409 MAP_CONFLICT")
    openings_signed: bool = Field(False, description="D-159: the customer signed this job's estimate, so openings, hinges and "
                                  "handles may be set. Without it a save that sets or changes them → 403 OPENINGS_LOCKED. "
                                  "The client's word until the engine keeps a signed-quote record (as D-113)")


class MapOut(BaseModel):
    photo_id: str
    version: int
    source: Literal["auto", "edit"]
    saved_at: str
    map: dict[str, Any] | None = None


class AutoMapIn(BaseModel):
    photo_id: str
    request_id: str = Field(description="Client UUID; a repeat returns the same job and is charged once")
    provider_consent: bool = Field(False, description="T-039 (D-209): the carpenter tapped the notice that a blurred "
                                   "copy of this photo goes to the AI provider (Anthropic). False or missing → 403 "
                                   "PROVIDER_CONSENT_REQUIRED, nothing reserved or sent. Strict: only the JSON "
                                   "value true counts (\"true\", 1, \"yes\" … are no consent → 403)")
    consent_version: str | None = Field(None, max_length=40, description="Version of the notice text the carpenter "
                                        "saw (the app sends its date, e.g. 2026-12-22); stored on the job")

    @field_validator("provider_consent", mode="before")
    @classmethod
    def _strict_consent(cls, v):
        """T-039 QA (Vera): consent is the JSON value true and nothing else. Any other value (a string, a number,
        null) is no consent: it becomes False here, so the route answers 403 PROVIDER_CONSENT_REQUIRED, never 422."""
        return v is True


class RenderIn(BaseModel):
    photo_id: str
    request_id: str
    color: str = Field(description="#RRGGBB")
    map_version: int | None = Field(None, description="Default: the latest map")
    paint_included_glass: bool = Field(False, description="T-024 (D-178), the app's `glass` flag: a glass front the "
                                       "carpenter included (quote true, or quote false + not_quoted paint_only) is "
                                       "painted like a solid front. False (default): glass is never painted")


class ElevationIn(BaseModel):
    map_version: int | None = None


class ElevationPdfIn(BaseModel):
    model_config = ConfigDict(extra="forbid")          # the customer copy takes no scale: no mm can slip in (D-91)
    map_version: int | None = None
    lang: Literal["he", "en"] | None = Field(None, description="Default: the caller's language")
    country: Country | None = Field(None, description="Date format and paper size (T-018). Default: the account's "
                                                      "stored country, else the language's home country")


class ScaleIn(BaseModel):
    front_id: str = Field(min_length=1, max_length=64, description="A front in a drawn wall of the elevation")
    width_mm: float = Field(ge=MIN_MM, le=MAX_MM, description="Its real width in mm, typed by the carpenter (D-111)")


class MeasureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    w_mm: float = Field(ge=MIN_MM, le=MAX_MM, description="The quote's typed / measured width (mm)")
    h_mm: float = Field(ge=MIN_MM, le=MAX_MM, description="The quote's typed / measured height (mm)")


class ElevationMmPdfIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    map_version: int | None = None
    lang: Literal["he", "en"] | None = None
    country: Country | None = Field(None, description="As in ElevationPdfIn (date format and paper only)")
    units: Literal["mm", "in"] | None = Field(None, description="T-020 r2: the quote's units stamp – 'in' = inches to "
                                              "1/16\", no snapping; missing = mm (quotes made before T-020 too). "
                                              "Never taken from the account's country")
    measures: dict[str, MeasureIn] | None = Field(None, max_length=400,
                                                  description="T-020 r2: front id → the quote's typed / measured size; "
                                                              "such a front's order size is this size, not the photo's")
    final_quote_signed: bool = Field(False, description="The customer signed the final quote (D-113); else 403. "
                                     "Not trusted alone: the route is off (501 ELEVATION_MM_OFF) until the server "
                                     "keeps a signed-final-quote record")
    scale: ScaleIn | None = Field(None, description="Required (D-111); else 422 ELEVATION_SCALE_REQUIRED")


class ElevationFront(BaseModel):
    id: str
    label: str | None
    category: str = Field(description="B base · W wall · T tall · P panel · G glass")
    gid: int | None = Field(None, description="T-042 P1b: the front's kitchen-wide number when the job has a kitchen "
                                              "(saved, two photos or more); null otherwise")
    box: list[float] = Field(description="[x0, y0, x1, y1], relative (not mm, not to scale)")


class ElevationHole(BaseModel):
    name: str
    box: list[float]


class ElevationUnits(BaseModel):
    low: int
    high: int


class ElevationCounter(BaseModel):
    x0: float
    x1: float
    y: float = Field(description="top of the base parts under this piece; the slab is drawn from y - t to y")
    t: float


class ElevationWall(BaseModel):
    drawn: bool = Field(description="False = seen at too sharp an angle; needs one more photo facing it")
    view_deg: float | None
    fronts: list[ElevationFront]
    holes: list[ElevationHole]
    base: dict[str, float | None] | None
    counters: list[ElevationCounter] = Field(default=[], description="T-040: countertop pieces left to right, one per "
                                             "level (a lowered cooktop section steps); base.ct_* is the main one")
    counts: dict[str, int]
    units: ElevationUnits


class ElevationOut(BaseModel):
    photo_id: str
    map_version: int
    measurements: bool = Field(description="Always false: elevation without mm (D-91)")
    to_scale: bool
    walls: list[ElevationWall]
    seconds: float


class JobError(BaseModel):
    reason: str
    message: str
    resets_at: str | None = None
    params: dict[str, Any] | None = None


class JobOut(BaseModel):
    job_id: str
    kind: Literal["auto_map", "render"]
    status: Literal["queued", "running", "done", "failed"]
    request_id: str
    photo_id: str
    attempts: int
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    result: dict[str, Any] | None = None
    error: JobError | None = None
    maps_left_today: int | None = Field(None, description="On auto-map submit: automatic maps left today")
    over_daily_limit: bool | None = Field(None, description="On auto-map submit: true when this map runs past the user's "
                                          "daily limit because its job was already started (D-151 grace, up to the "
                                          "per-job photo cap)")


# ---------------------------------------------------------------- app factory
ACCESS_CACHE_S = 60.0       # T-030: how long an "invited" answer is kept per user (removing an invite: ≤ 60 s)


def _make_accounts(s: Settings, sb, transport):
    """T-030: the invite check + account delete adapter. A real login (Supabase Auth) with the secret key → the
    Supabase one (deletes the auth user too); the fake login → in memory (INVITE_ALLOWLIST when INVITES=list)."""
    if s.invites == "supabase" or (s.auth_mode == "supabase" and s.supabase_url and s.supabase_secret_key):
        return SupabaseAccounts(sb or SupabaseClient(s.supabase_url, s.supabase_secret_key, transport=transport))
    return MemoryAccounts(s.invite_allowlist if s.invites == "list" else None,
                          s.raw_upload_allowlist if s.invites == "list" else None)


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


def _uuid_or(reason: str, s: str) -> str:
    try:
        return str(uuid.UUID(s))
    except (ValueError, TypeError, AttributeError):
        raise ApiError(reason)


def _id(s: str) -> str:
    """T-033 (security nit N1): a row id from a path or body that is not a UUID can't be anyone's row → 404, before
    the database sees it (it used to answer 500 and fill the error log)."""
    return _uuid_or("NOT_FOUND", s)


def _cap_tries(jobs) -> int:
    """D-151 cap: the automatic-map jobs that count against the job's cap – every grace try (failed ones too, each was
    paid) and every accepted (not failed) map within the limit."""
    return sum(1 for j in jobs if (j.params or {}).get("grace") or j.status != "failed")


def create_app(settings: Settings | None = None, *, repo=None, storage=None, spend=None, map_provider=None,
               render_engine=None, verifier: Verifier | None = None, clock=None, sleep=time.sleep, straightener=None,
               plinth_step=None, edge_step=None,
               supabase_transport=None, jwk_client=None, accounts=None, sim=None) -> FastAPI:
    s = settings or Settings.from_env()
    s.check_login_mode()          # also for settings built in code: no fake login outside development / test (T-027)
    s.check_auto_map()            # T-033: no automatic maps on real photos before blur + consent check
    s.check_web_origins()         # T-033: CORS origins required and checked in production
    s.check_supabase_settings()   # T-037: key + URL shape before any client is made (names the variable only)
    clock = clock or (lambda: datetime.now(timezone.utc))
    sb = None
    if "supabase" in (s.data_mode, s.spend_mode, s.storage_mode) and None in (repo, storage, spend):
        sb = SupabaseClient(s.supabase_url, s.supabase_secret_key, transport=supabase_transport)
    if repo is None:
        repo = SupabaseRepo(sb) if s.data_mode == "supabase" else InMemoryRepo()
    if storage is None:
        storage = SupabaseStorage(sb) if s.storage_mode == "supabase" else LocalDiskStorage(s.local_storage_dir)
    if spend is None:
        env_limits = Limits(s.kill_switch, s.cap_user_daily_maps, s.cap_daily_usd, s.cap_monthly_usd)
        # T-030 (billing B2): in Supabase mode the env kill switch / caps apply too (stricter of env and billing.limits)
        spend = SupabaseSpendGuard(sb, env_limits) if s.spend_mode == "supabase" else InMemorySpendGuard(
            env_limits, resolve_tz(s.app_tz))
    map_provider = map_provider or make_map_provider(s.auto_map_provider, s)
    if render_engine is None:
        assets = None
        if s.downloads_render_assets:   # T-036: staging / production fetch the assets from the private bucket (fail closed)
            from .render_assets import RenderAssets
            assets = RenderAssets.from_settings(s, transport=supabase_transport)
        render_engine = make_render_engine(s.render_engine, s.render_timeout_s, assets)
    render_assets = getattr(render_engine, "assets", None)
    straightener = straightener or make_straightener(s.straighten_preview)      # T-023 (off | stub | engine)
    accounts = accounts or _make_accounts(s, sb, supabase_transport)     # T-030: invite list + account delete
    if verifier is None:
        verifier = (SupabaseVerifier(s.supabase_url, s.supabase_jwt_secret, jwk_client=jwk_client)
                    if s.auth_mode == "supabase" else FakeVerifier())
    runner = JobRunner(repo=repo, storage=storage, spend=spend, map_provider=map_provider,
                       render_engine=render_engine, settings=s, clock=clock, sleep=sleep, straightener=straightener,
                       plinth_step=plinth_step, edge_step=edge_step)
    submit_lock = threading.Lock()
    maintenance = Maintenance(repo=repo, storage=storage, spend=spend, runner=runner, settings=s, clock=clock)

    @asynccontextmanager
    async def lifespan(_app):
        maintenance.start()          # T-033: MAINTENANCE_INTERVAL_S > 0 (off for RULER_ENV=test unless set)
        if callable(getattr(render_engine, "start", None)):
            render_engine.start()    # T-036 + T-046: assets download + check, then the render self-test (background)
        elif render_assets is not None:
            render_assets.start()    # T-036: background download + check; renderer RENDER_OFF until ready
        try:
            yield
        finally:
            maintenance.stop()

    prod = s.env == "production"     # T-033 (security nit N2): no interactive docs / schema route in production
    app = FastAPI(title="Ruler engine API", version=API_VERSION, lifespan=lifespan,
                  docs_url=None if prod else "/docs", redoc_url=None if prod else "/redoc",
                  openapi_url=None if prod else "/openapi.json",
                  description="Cloud engine for the Ruler carpenter app (architecture §1a). Errors carry a reason "
                              "code and, where known, when the limit ends (D-13).")
    app.state.runner, app.state.repo, app.state.spend, app.state.storage = runner, repo, spend, storage
    app.state.accounts, app.state.maintenance, app.state.render_assets = accounts, maintenance, render_assets
    # T-030 items 5 + 6: request limits (cloud/limits.py). Body size before the login (inside CORS, so a refusal
    # still reaches the app with its reason); per-user rates and parallel uploads; the job queue cap in submit.
    s.check_limits()
    app.state.rate = RateLimiter({"upload": ((s.rate_upload[0], 60.0), (s.rate_upload[1], 3600.0)),
                                  "render": ((s.rate_render[0], 60.0), (s.rate_render[1], 3600.0)),
                                  "straighten": ((s.rate_straighten[0], 60.0), (s.rate_straighten[1], 3600.0)),
                                  "pdf": ((s.rate_pdf[0], 60.0), (s.rate_pdf[1], 3600.0)),
                                  "feedback": ((s.rate_feedback[0], 60.0), (s.rate_feedback[1], 3600.0))})   # T-047
    app.state.uploads = InFlight(s.uploads_per_user)
    app.add_middleware(BodyLimit, max_bytes=s.max_body_kb * 1024, upload_max_bytes=int(s.max_upload_mb * 1024 * 1024),
                       upload=lambda sc: sc.get("method") == "POST" and (
                           UPLOAD_PATH.match(sc.get("path", "")) or SIM.SIM_UPLOAD_PATH.match(sc.get("path", ""))) is not None,
                       trusted=lambda sc: sc.get(LOGIN_OK) is True, log=log)
    if s.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=list(s.cors_origins), allow_credentials=False,
                           allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                           allow_headers=["Authorization", "Content-Type", "Accept-Language",
                                          "X-Sim-Code", "X-Sim-Visitor",   # T-073: the simulator's code + visitor id
                                          "X-Sim-Pass"])                   # T-119: the simulator's code pass

    # -- errors (reason code + message in the caller's language)
    def _lang(request: Request) -> str:
        return getattr(request.state, "lang", None) or pick_lang(request.headers.get("accept-language"))

    def _tz(request: Request):
        """T-034 / D-200: the clock a daily limit's reset time is told on = the caller's profile zone (Israel by default,
        as the app never sets it); no login read yet = the default user zone."""
        try:
            return resolve_tz(getattr(request.state, "tz", None) or s.default_user_tz)
        except ConfigError:
            return resolve_tz(s.default_user_tz)

    @app.exception_handler(ApiError)
    async def _api_error(request: Request, e: ApiError):
        return JSONResponse(status_code=e.status, content=e.body(_lang(request), clock(), _tz(request)))

    @app.exception_handler(RequestValidationError)
    async def _bad_request(request: Request, e: RequestValidationError):
        first = (e.errors() or [{}])[0]
        detail = ".".join(str(x) for x in first.get("loc", ())[1:]) or "body"
        err = ApiError("REQUEST_INVALID", detail=detail)
        return JSONResponse(status_code=err.status, content=err.body(_lang(request), clock()))

    @app.exception_handler(SupabaseUnavailable)
    async def _db_down(request: Request, e: SupabaseUnavailable):
        log.error("%s %s database / storage not answering", request.method, request.url.path)
        err = ApiError("ENGINE_DOWN")
        return JSONResponse(status_code=err.status, content=err.body(_lang(request), clock()))

    @app.exception_handler(SupabaseError)
    async def _db_error(request: Request, e: SupabaseError):
        log.error("%s %s supabase %s %s", request.method, request.url.path, e.status, e.code)
        err = ApiError("SERVER_ERROR")
        return JSONResponse(status_code=500, content=err.body(_lang(request), clock()))

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, e: Exception):
        log.error("%s %s unexpected %s", request.method, request.url.path, type(e).__name__)
        err = ApiError("SERVER_ERROR")
        return JSONResponse(status_code=500, content=err.body(_lang(request), clock()))

    @app.middleware("http")
    async def _access_log(request: Request, call_next):
        t0 = time.time()
        response = await call_next(request)
        route = request.scope.get("route")
        log.info("%s %s %d ms=%d", request.method, getattr(route, "path", "-"), response.status_code,
                 int(1000 * (time.time() - t0)))                     # route template only: no ids, no query
        return response

    @app.middleware("http")
    async def _sim_noindex(request: Request, call_next):
        """T-073: every simulator answer (refusals too) is unlisted: noindex + no-store."""
        response = await call_next(request)
        if request.url.path.startswith(SIM.SIM_PREFIX):
            for k, v in SIM.ROBOTS.items():
                response.headers.setdefault(k, v)
            response.headers["X-Robots-Tag"] = SIM.ROBOTS["X-Robots-Tag"]
        return response

    # -- login
    def current_user(request: Request, authorization: str | None = Header(None)) -> Profile:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise ApiError("AUTH_REQUIRED")
        ident: Identity = verifier.verify(authorization[7:].strip())
        check_access(ident.user_id)                       # T-030: invited users only, before any profile is made
        request.scope[LOGIN_OK] = True                    # T-035: BodyLimit may drain this upload's body in full
        prof = repo.get_profile(ident.user_id)
        if prof is None:
            prof = Profile(ident.user_id, s.default_user_tz, pick_lang(request.headers.get("accept-language")))
            repo.put_profile(prof)
        request.state.tz = prof.tz                        # T-034: reset times in refusals on the account's clock
        request.state.lang = prof.lang if "accept-language" not in request.headers else \
            pick_lang(request.headers.get("accept-language"))
        return prof

    # -- T-030: pilot = invite only (blocker 3) and account delete (blocker 4)
    access_ok: dict[str, float] = {}                       # user id -> until (monotonic); "ok" answers only
    access_lock = threading.Lock()

    def check_access(user_id: str) -> None:
        """INVITES=list / supabase: refuse a login whose user is not invited (NOT_INVITED, 403) or was deleted
        (AUTH_INVALID). A yes is kept ACCESS_CACHE_S seconds; a no is never kept (a new invite works at once)."""
        if s.invites == "off":
            return
        now = time.monotonic()
        with access_lock:
            if access_ok.get(user_id, 0.0) > now:
                return
        state = accounts.access(user_id)
        if state == "no_user":
            raise ApiError("AUTH_INVALID")
        if state != "ok":
            log.info("login refused: not invited user=%s", user_id)
            raise ApiError("NOT_INVITED")
        with access_lock:
            access_ok[user_id] = now + ACCESS_CACHE_S

    def check_raw_upload(user_id: str) -> None:
        """D-196: until the blur (D-184) exists only flagged accounts (the owner's) may store a customer photo.
        Asked on every upload (never cached), before the body is read. INVITES=off: no check (dev / test)."""
        if s.invites == "off":
            return
        if not accounts.may_upload_raw(user_id):
            log.info("photo upload refused: no raw-upload flag user=%s", user_id)
            raise ApiError("UPLOAD_NOT_ALLOWED")

    def token_user(authorization: str | None = Header(None)) -> str:
        """The token's user id, without the invite check and without making a profile: DELETE /me only, so an
        account can always be deleted (also a half-deleted one, or one that was never invited)."""
        if not authorization or not authorization.lower().startswith("bearer "):
            raise ApiError("AUTH_REQUIRED")
        return verifier.verify(authorization[7:].strip()).user_id

    # -- T-030 items 5 + 6: per-user limits (dependencies, so each route needs one line)
    def rate(action: str):
        def check(p: Profile = Depends(current_user)) -> None:
            wait = app.state.rate.wait(p.user_id, action)
            if wait is not None:
                log.info("%s refused: rate limit user=%s", action, p.user_id)
                raise ApiError(f"RATE_{action.upper()}", clock() + timedelta(seconds=wait),
                               minutes=max(1, math.ceil(wait / 60)))
        return check

    def upload_slot(p: Profile = Depends(current_user)):
        """At most UPLOADS_PER_USER uploads of one user at once; the slot goes back on every path (finally)."""
        if not app.state.uploads.enter(p.user_id):
            log.info("photo upload refused: %d at once user=%s", s.uploads_per_user, p.user_id)
            raise ApiError("UPLOADS_BUSY", max=s.uploads_per_user)
        try:
            yield
        finally:
            app.state.uploads.leave(p.user_id)

    def check_queue(user_id: str) -> None:
        """New background work (paid map, render, straighten): refused while this user has USER_OPEN_JOBS open or the
        engine has JOB_QUEUE_MAX open – before any reservation, so nothing is charged."""
        if runner.open_jobs(user_id) >= s.user_open_jobs:
            raise ApiError("JOBS_BUSY", max=s.user_open_jobs)
        if runner.open_jobs() >= s.job_queue_max:
            log.warning("job queue full (%d open), new job refused", s.job_queue_max)
            raise ApiError("QUEUE_FULL")

    def user_tz(p: Profile):
        try:
            return resolve_tz(p.tz)
        except ConfigError:
            return resolve_tz(s.default_user_tz)

    def own_photo(p: Profile, photo_id: str) -> Photo:
        ph = repo.get_photo(p.user_id, _id(photo_id))
        if ph is None:
            raise ApiError("NOT_FOUND")
        return ph

    def guard_status(user_id, tz):
        try:
            return spend.status(user_id=user_id, user_tz=tz, now=clock())
        except Exception as e:                                        # noqa: BLE001 – fail closed
            log.error("spend status failed %s", type(e).__name__)
            raise ApiError("ENGINE_DOWN")

    # ---------------------------------------------------------------- routes
    @app.get("/api/v1/health", response_model=Health, tags=["status"],
             summary="Engine health + paused flags (the app reads it on load and every minute; no login)")
    def health():
        try:
            st = spend.status(user_id=None, user_tz=resolve_tz(s.app_tz), now=clock())
            guard_ok = True
        except Exception:                                             # noqa: BLE001
            st, guard_ok = {"paused": "ENGINE_DOWN", "paused_until": None}, False
        if not map_provider.ready:
            am = ServiceState(available=False, reason="AUTO_MAP_OFF")
        elif st["paused"]:
            am = ServiceState(available=False, reason=st["paused"], paused_until=st["paused_until"])
        else:
            am = ServiceState(available=True)
        r_ok = render_engine.ready                    # T-049: no internal code here (open route); it is logged
        rd = ServiceState(available=r_ok, reason=None if r_ok else "RENDER_OFF")
        if not straightener.ready:
            sr = ServiceState(available=False, reason="STRAIGHTEN_OFF")
        else:
            sr = ServiceState(available=r_ok, reason=None if r_ok else "RENDER_OFF")
        return Health(ok=guard_ok, api=API_VERSION, env=None if prod else s.env, auto_map=am, render=rd, straighten=sr,
                      commit=deployed_commit())

    @app.get("/api/v1/me", response_model=Me, responses=ERRORS, tags=["account"],
             summary="My profile and automatic maps left today")
    def get_me(p: Profile = Depends(current_user)):
        return Me(user_id=p.user_id, tz=p.tz, lang=p.lang, country=p.country,
                  limits=Limit(**guard_status(p.user_id, user_tz(p))))

    @app.put("/api/v1/me", response_model=Me, responses=ERRORS, tags=["account"],
             summary="Set my time zone (quota resets at its midnight), language and country")
    def put_me(body: MeUpdate, p: Profile = Depends(current_user)):
        if body.tz is not None:
            try:                                   # a real IANA name only (fixed offsets are for tests / development)
                ZoneInfo(body.tz)
            except (ZoneInfoNotFoundError, ValueError):
                raise ApiError("TZ_INVALID")
            p.tz = body.tz
        if body.lang is not None:
            p.lang = body.lang
        if body.country is not None:                 # T-018: display only (dates, paper, currency of NEW quotes)
            p.country = body.country
        repo.put_profile(p)
        return get_me(p)

    @app.delete("/api/v1/me", status_code=204, responses=ERRORS, tags=["account"],
                summary="Delete my account: photos, renders, training copies, maps, jobs, projects, profile and the "
                        "login itself (email, invite). Billing records stay (no user data). Safe to call again",
                description="Files first, then rows, then the login account (Supabase Auth admin API, engine's secret "
                            "key), then the invite row (last: if the login delete fails the user stays invited and "
                            "can try again from the app). Each step is safe to repeat, so a call that failed half-way can be sent again with "
                            "the same token: it answers 204 once everything is gone. Afterwards the same token is "
                            "refused (AUTH_INVALID) wherever invites are checked; the app signs out and clears its "
                            "device copies. Needs only a valid token (no invite check).")
    def delete_me(user_id: str = Depends(token_user)):
        n = storage.delete_owner(user_id)
        repo.delete_user(user_id)
        # T-033 (server QA 8): a render that was being written while the files went has no row now and would stay;
        # a second sweep after the rows removes it (a render written after this finds its photo row gone, jobs.py)
        n += storage.delete_owner(user_id)
        accounts.delete(user_id)
        with access_lock:
            access_ok.pop(user_id, None)
        log.info("account deleted user=%s files=%s", user_id, n)
        return Response(status_code=204)

    def _photo_jobs(user_id: str, photos, purged_at) -> tuple[dict[str, LatestRender], dict[str, str]]:
        """T-041b + T-094 r2, one jobs read: the newest finished preview per photo (own rows; a render from before
        the retention purge has no image any more, D-17, so it is not offered) and the unfinished-map flags."""
        if not photos:
            return {}, {}
        renders, autos = repo.latest_photo_jobs(user_id, [x.id for x in photos])
        return _latest_from(renders, purged_at), {k: u for k, j in autos.items() if (u := map_unfinished(j))}

    def _trimmed(result) -> list[str]:
        """T-145: the front ids in the job result's worktop_band.trimmed (T-144, jobs.py); [] when absent."""
        wt = result.get("worktop_band") if isinstance(result, dict) else None
        rows = wt.get("trimmed") if isinstance(wt, dict) else None
        return [str(t["id"]) for t in rows or [] if isinstance(t, dict) and t.get("id")]

    def _latest_from(got, purged_at) -> dict[str, LatestRender]:
        return {k: LatestRender(job_id=j.id, color=str(j.params.get("color", "")), finished_at=_iso(j.finished_at or j.created_at),
                                map_version=int(j.params.get("map_version") or 0), worktop_trimmed=_trimmed(j.result))
                for k, j in got.items() if purged_at is None or (j.finished_at or j.created_at) > purged_at}

    # T-040 item 4: business details + logo (cloud/business.py)
    business.add_routes(app, repo=repo, storage=storage, current_user=current_user, errors=ERRORS)
    # T-042 P1 (D-211, D-212): the job's kitchen – one numbering across its photos (cloud/kitchen.py)
    kitchen.add_routes(app, repo=repo, current_user=current_user, errors=ERRORS, own_id=_id)
    # T-047 (D-101): feedback notes from any screen (cloud/feedback.py)
    feedback.add_routes(app, repo=repo, current_user=current_user, errors=ERRORS, rate=rate, clock=clock)
    # T-056: the price-screen code per account, hashed (cloud/quote_pin.py)
    quote_pin.add_routes(app, repo=repo, current_user=current_user, errors=ERRORS, clock=clock)

    def _project_out(pr: Project, photos=()) -> ProjectOut:
        latest, unf = _photo_jobs(pr.user_id, photos, pr.photos_purged_at)
        return ProjectOut(project_id=pr.id, job_number=pr.number, title=pr.title, training_consent=pr.training_consent,
                          created_at=_iso(pr.created_at), closed_at=_iso(pr.closed_at),
                          photos_delete_at=_iso(retention.photos_delete_at(pr.closed_at, pr.training_consent,
                                                                           pr.photos_purged_at)),
                          photos_deleted_at=_iso(pr.photos_purged_at), photos=[_photo_out(x, latest.get(x.id), unf.get(x.id)) for x in photos])

    def reopen_on_work(p: Profile, project_id: str) -> None:
        """New work on a closed job (photo, map save, map / preview job) opens it again: its photos are in use, so
        the retention clock stops (it starts again at the next close)."""
        pr = repo.get_project(p.user_id, project_id)
        if pr is not None and pr.closed_at is not None:
            now_open = repo.set_closed(p.user_id, project_id, None, reset_purge=pr.photos_purged_at is not None)
            if now_open is not None and now_open.photos_purged_at is not None:
                # QA M1: the purge marked it between our read and our write: an open job is never left marked
                repo.set_closed(p.user_id, project_id, None, reset_purge=True)
            log.info("project %s opened again by new work", project_id)

    def _photo_out(ph: Photo, latest: LatestRender | None | bool = False, unfinished: str | None | bool = False) -> PhotoOut:
        """latest / unfinished False = read it now (one photo); otherwise already read (the job's photo list)."""
        if latest is False or unfinished is False:
            pr = repo.get_project(ph.user_id, ph.project_id)
            got_l, got_u = _photo_jobs(ph.user_id, [ph], pr.photos_purged_at if pr else None)
            latest = got_l.get(ph.id) if latest is False else latest
            unfinished = got_u.get(ph.id) if unfinished is False else unfinished
        return PhotoOut(photo_id=ph.id, project_id=ph.project_id, width=ph.width, height=ph.height,
                        small_override=ph.small_override, created_at=_iso(ph.created_at), latest_render=latest,
                        map_unfinished=unfinished)

    @app.post("/api/v1/photos/{photo_id}/map/checked", response_model=MapCheckedOut, responses=ERRORS, tags=["maps"],
              summary="T-094: the carpenter marks an unfinished automatic map as checked (clears map_unfinished; "
                      "map edits never clear it). Own photos only; repeating it is harmless")
    def mark_map_checked(photo_id: str, p: Profile = Depends(current_user)):
        ph = own_photo(p, photo_id)                  # someone else's photo: 404, nothing read or changed
        j = repo.latest_auto_maps(p.user_id, [ph.id]).get(ph.id)
        if j is not None and map_unfinished(j):
            j.result = {**(j.result or {}), "checked_at": _iso(clock())}
            repo.update_job(j)
            log.info("photo %s unfinished map marked checked (job %s)", ph.id, j.id)
        return MapCheckedOut(photo_id=ph.id, map_unfinished=None)

    @app.post("/api/v1/projects", response_model=ProjectOut, status_code=201, responses=ERRORS, tags=["projects"],
              summary="Start a kitchen job")
    def create_project(body: ProjectIn, p: Profile = Depends(current_user)):
        pr = Project(new_id(), p.user_id, body.title, body.training_consent, clock())
        pr = repo.add_project(pr)
        return _project_out(pr)

    @app.get("/api/v1/projects", response_model=list[ProjectOut], responses=ERRORS, tags=["projects"])
    def list_projects(p: Profile = Depends(current_user)):
        return [_project_out(pr) for pr in sorted(repo.list_projects(p.user_id), key=lambda x: x.created_at)]

    @app.get("/api/v1/projects/{project_id}", response_model=ProjectOut, responses=ERRORS, tags=["projects"])
    def get_project(project_id: str, p: Profile = Depends(current_user)):
        project_id = _id(project_id)                 # T-033: not a UUID → 404
        pr = repo.get_project(p.user_id, project_id)
        if pr is None:
            raise ApiError("NOT_FOUND")
        return _project_out(pr, repo.list_photos(p.user_id, pr.id))

    @app.patch("/api/v1/projects/{project_id}", response_model=ProjectOut, responses=ERRORS, tags=["projects"],
               summary="Set the job's photo-use tick (un-ticking deletes its training copies) and / or close or open it again "
                       "(a closed job's photos are deleted later unless ticked, D-17)")
    def update_project(project_id: str, body: ProjectUpdate, p: Profile = Depends(current_user)):
        project_id = _id(project_id)                 # T-033: not a UUID → 404
        if body.training_consent is None and body.closed is None:
            raise ApiError("REQUEST_INVALID", detail="body")
        pr = repo.get_project(p.user_id, project_id)
        if pr is None:
            raise ApiError("NOT_FOUND")
        if body.closed is not None and (pr.closed_at is not None) != body.closed:
            pr = repo.set_closed(p.user_id, project_id, clock() if body.closed else None,
                                 reset_purge=not body.closed and pr.photos_purged_at is not None)
            if pr is not None and not body.closed and pr.photos_purged_at is not None:
                pr = repo.set_closed(p.user_id, project_id, None, reset_purge=True)   # QA M1, as reopen_on_work
            if pr is None:
                raise ApiError("NOT_FOUND")
            log.info("project %s %s", pr.id, "closed" if body.closed else "opened again")
        if body.training_consent is None:
            return _project_out(pr, repo.list_photos(p.user_id, pr.id))
        pr = repo.set_training_consent(p.user_id, project_id, body.training_consent)
        if pr is None:
            raise ApiError("NOT_FOUND")
        if not pr.training_consent:                # withdraw rule (app-CLAUDE §3): no training copy stays
            # the un-tick is already saved (no new copy can go in); a failed delete is reported, and sending
            # false again retries it. The app then re-reads the job and shows the stored state.
            try:
                n = withdraw_training(storage, pr)
            except Exception as e:                 # noqa: BLE001 – ids and the error type only in the log
                log.error("project %s training consent off, training copy delete failed: %s", pr.id, type(e).__name__)
                raise ApiError("SERVER_ERROR")
            log.info("project %s training consent off, %d training copies deleted", pr.id, n)
        return _project_out(pr, repo.list_photos(p.user_id, pr.id))

    @app.delete("/api/v1/projects/{project_id}", status_code=204, responses=ERRORS, tags=["projects"],
                summary="Delete a job: its photos, renders, training copies, maps and map / preview jobs (owner only)")
    def delete_project(project_id: str, p: Profile = Depends(current_user)):
        project_id = _id(project_id)                 # T-033: not a UUID → 404
        pr = repo.get_project(p.user_id, project_id)
        if pr is None:
            raise ApiError("NOT_FOUND")
        # files first: if a delete fails nothing is gone from the job list and the carpenter can try again
        try:
            n = sum(storage.delete_prefix(b, p.user_id, pr.id) for b in ("photos", "renders", "training"))
        except Exception as e:                     # noqa: BLE001 – ids and the error type only in the log
            log.error("project %s delete: files failed: %s", pr.id, type(e).__name__)
            raise ApiError("SERVER_ERROR")
        repo.delete_project(p.user_id, pr.id)
        log.info("project %s deleted, %d objects", pr.id, n)
        return Response(status_code=204)

    @app.post("/api/v1/projects/{project_id}/photos", response_model=PhotoOut, status_code=201, responses=ERRORS,
              tags=["photos"], summary="Upload the work image (raw JPEG / PNG / HEIC body); cleaned on the server",
              openapi_extra={"requestBody": {"required": True, "content": {
                  "image/jpeg": {"schema": {"type": "string", "format": "binary"}},
                  "image/png": {"schema": {"type": "string", "format": "binary"}},
                  "image/heic": {"schema": {"type": "string", "format": "binary"}}}}})
    async def upload_photo(request: Request, response: Response, project_id: str,
                           request_id: str = Query(..., description="Client UUID; a repeat returns the same photo"),
                           homeowner_consent: bool = Query(False, description="Deprecated, ignored (D-156: the upload "
                                                           "screen's tick is the job's training_consent)"),
                           allow_small: bool = Query(False, description="Use a < 1600 px photo anyway (D-37; logged)"),
                           p: Profile = Depends(current_user), _rate: None = Depends(rate("upload")),
                           _slot: None = Depends(upload_slot, scope="function")):    # T-030: one slot, body not read yet
        # T-033 join: scope="function" returns the slot when this function ends, before BodyLimit drains the body
        await run_in_threadpool(check_raw_upload, p.user_id)       # D-196, first: nothing stored, body not read
        rid = _uuid_or("REQUEST_ID_INVALID", request_id)
        project_id = _id(project_id)                 # T-033: not a UUID → 404
        pr = repo.get_project(p.user_id, project_id)
        if pr is None:
            raise ApiError("NOT_FOUND")
        again = repo.photo_by_request(p.user_id, rid)
        if again is not None:
            response.status_code = 200
            return _photo_out(again)
        if len(repo.list_photos(p.user_id, pr.id)) >= s.max_photos_per_project:
            raise ApiError("PHOTO_LIMIT", max=s.max_photos_per_project)
        limit = int(s.max_upload_mb * 1024 * 1024)
        chunks, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise ApiError("PHOTO_TOO_LARGE", max_mb=int(s.max_upload_mb))
            chunks.append(chunk)
        jpeg, w, h, small = await run_in_threadpool(clean_photo, b"".join(chunks), allow_small, s.max_upload_mb,
                                                    int(s.max_photo_mp * 1_000_000))
        ph = Photo(new_id(), p.user_id, pr.id, w, h, small, rid, clock())
        reopen_on_work(p, pr.id)
        await run_in_threadpool(storage.put, "photos", p.user_id, photo_path(pr.id, ph.id), jpeg)
        try:
            repo.add_photo(ph)
        except Exception:
            # QA L4: the job was deleted while this upload ran (Supabase refuses the row: no job): no file may stay
            drop_upload(p, ph)
            if repo.get_project(p.user_id, pr.id) is None:
                raise ApiError("NOT_FOUND")
            raise
        if repo.get_project(p.user_id, pr.id) is None:          # deleted meanwhile (the in-memory repo takes the row)
            drop_upload(p, ph)
            raise ApiError("NOT_FOUND")
        log.info("photo %s stored %dx%d small_override=%s", ph.id, w, h, small)
        return _photo_out(ph, None)                  # a new photo: no preview yet

    def drop_upload(p: Profile, ph: Photo) -> None:
        """QA L4: an upload that overlapped deleting its job: its file (and row, if one went in) go."""
        try:
            storage.delete_prefix("photos", p.user_id, f"{ph.project_id}/{ph.id}")
            repo.delete_photo(p.user_id, ph.id)
        except Exception as e:                     # noqa: BLE001 – ids and the error type only in the log
            log.error("photo %s upload after its job was deleted: cleanup failed: %s", ph.id, type(e).__name__)
        log.info("photo %s upload dropped: its job was deleted meanwhile", ph.id)

    @app.get("/api/v1/photos/{photo_id}", response_model=PhotoOut, responses=ERRORS, tags=["photos"])
    def get_photo(photo_id: str, p: Profile = Depends(current_user)):
        return _photo_out(own_photo(p, photo_id))

    @app.delete("/api/v1/photos/{photo_id}", status_code=204, responses=ERRORS, tags=["photos"],
                summary="Delete a photo: the work image, its renders, its training copy, maps and jobs (owner only)")
    def delete_photo(photo_id: str, p: Profile = Depends(current_user)):
        ph = own_photo(p, photo_id)
        prefix = f"{ph.project_id}/{ph.id}"
        # T-035 (QA F1): first check, without changing anything, that the database step below can run (database up,
        # migration 20261221000002 applied). If not: 500 and NOTHING is deleted (row and files stay). Files then go
        # before the rows (T-025: a failed file delete keeps the rows, the carpenter can try again).
        repo.delete_photo_keep_tries(p.user_id, ph.id, 0, check=True)
        try:
            n = storage.delete_prefix("photos", p.user_id, prefix) + storage.delete_prefix("renders", p.user_id, prefix)
            n += delete_training_copy(storage, p.user_id, ph.project_id, ph.id)
        except Exception as e:                     # noqa: BLE001 – ids and the error type only in the log
            log.error("photo %s delete: files failed: %s", ph.id, type(e).__name__)
            raise ApiError("SERVER_ERROR")
        # T-033 (D-151): its automatic-map tries stay counted on the job when the rows go (a failure here stops the
        # delete: never a free grace; sending the delete again finishes it). T-035: the row delete and the add are one
        # step that adds only when it deleted the row, so a retried or parallel delete never counts the tries twice.
        tries = _cap_tries(repo.auto_map_jobs(p.user_id, ph.id))
        if not repo.delete_photo_keep_tries(p.user_id, ph.id, tries):
            log.info("photo %s already deleted by another request: tries not added again", ph.id)
        log.info("photo %s deleted, %d objects", ph.id, n)
        return Response(status_code=204)

    @app.get("/api/v1/photos/{photo_id}/image", responses={**ERRORS, 200: {"content": {"image/jpeg": {}}}},
             response_class=Response, tags=["photos"],
             summary="The cleaned work image (owner only; later a signed URL ≤ 10 min from Supabase Storage)")
    def get_photo_image(photo_id: str, p: Profile = Depends(current_user)):
        ph = own_photo(p, photo_id)
        data = storage.get("photos", p.user_id, photo_path(ph.project_id, ph.id))
        if data is None:
            raise ApiError("NOT_FOUND")
        return Response(data, media_type="image/jpeg", headers=JPEG_HEADERS)

    def _map_out(mv, with_map=True) -> MapOut:
        return MapOut(photo_id=mv.photo_id, version=mv.version, source=mv.source, saved_at=_iso(mv.saved_at),
                      map=mv.map if with_map else None)

    @app.get("/api/v1/photos/{photo_id}/map", response_model=MapOut, responses=ERRORS, tags=["maps"],
             summary="The photo's map (latest, or ?version=n)")
    def get_map(photo_id: str, version: int | None = Query(None, ge=1), p: Profile = Depends(current_user)):
        ph = own_photo(p, photo_id)
        mv = repo.get_map(p.user_id, ph.id, version) if version else repo.latest_map(p.user_id, ph.id)
        if mv is None:
            raise ApiError("NOT_FOUND")
        return _map_out(mv)

    @app.put("/api/v1/photos/{photo_id}/map", response_model=MapOut, responses=ERRORS, tags=["maps"],
             summary="Save the carpenter's map (new version; checked against schema/map.schema.json)")
    def put_map(photo_id: str, body: MapIn, p: Profile = Depends(current_user)):
        ph = own_photo(p, photo_id)
        try:
            doc = validate_map(body.map)
        except MapInvalid as e:
            raise ApiError("MAP_INVALID", detail=str(e))
        if not body.openings_signed:              # D-159: the core gate, on the engine too (guesses and removals pass)
            prev = repo.latest_map(p.user_id, ph.id)
            if OP.person_changes(prev.map if prev else None, doc):
                raise ApiError("OPENINGS_LOCKED")

        def first_seen(key, value):               # T-154 r4: the first version that carried this mark value
            mv0 = repo.first_map_marked(p.user_id, ph.id, key, value)
            return marks_digest(mv0.map) if mv0 else None

        # T-154 (a2): a mark seen before is kept only on the map it was set on (mapdoc.stale_marks); a new one is kept
        for k in stale_marks(doc, first_seen):
            doc.pop(k, None)
            log.info("check mark dropped on a changed map photo=%s mark=%s", ph.id, k)
        try:
            mv = repo.save_map(p.user_id, ph.id, "edit", doc, body.base_version)
        except MapConflict as e:
            raise ApiError("MAP_CONFLICT", current=e.current)
        reopen_on_work(p, ph.project_id)
        return _map_out(mv, with_map=False)

    @app.post("/api/v1/photos/{photo_id}/elevation", response_model=ElevationOut, responses=ERRORS,
              tags=["elevation"], summary="Elevation without measurements (D-91), from Yuval's שרטוט-2 analysis ($0)")
    def elevation(photo_id: str, body: ElevationIn | None = None, p: Profile = Depends(current_user)):
        ph = own_photo(p, photo_id)
        ver = body.map_version if body else None
        mv = repo.get_map(p.user_id, ph.id, ver) if ver else repo.latest_map(p.user_id, ph.id)
        if mv is None:
            raise ApiError("NOT_FOUND")
        try:
            e = elevation_json(mv.map, ph.width, ph.height, numbers=_kitchen_numbers(p, ph))
        except ElevationError as err:
            raise ApiError("ELEVATION_TOO_FEW" if str(err) == "TOO_FEW_FRONTS" else "ELEVATION_FAILED")
        return ElevationOut(photo_id=ph.id, map_version=mv.version, **e)

    def _kitchen_numbers(p: Profile, ph) -> dict[str, int] | None:
        """T-042 P1b (D-211): the job's kitchen numbers of this photo's fronts, or None (no kitchen: codes as before).
        A kitchen that can't be read leaves the drawing as before – it never blocks the drawing or its PDF."""
        try:
            kv = repo.latest_kitchen(p.user_id, ph.project_id)
        except Exception:                            # noqa: BLE001 – ids only in the log
            log.warning("kitchen not read for the drawing project=%s", ph.project_id)
            return None
        return kitchen.photo_numbers(kv.doc if kv else None, ph.id)

    def _photo_no(p: Profile, ph) -> int | None:
        """The photo's number in its job (capture order, as the app's "Photo N") when the job has 2+ photos, else None
        (one photo: its counts are the whole kitchen's, "Kitchen" as before)."""
        ids = [x.id for x in repo.list_photos(p.user_id, ph.project_id)]
        return ids.index(ph.id) + 1 if len(ids) >= 2 and ph.id in ids else None

    def _elevation_pdf(request: Request, p: Profile, photo_id: str, map_version, lang, scale, country=None,
                       units: str = "mm", measures: dict | None = None) -> Response:
        ph = own_photo(p, photo_id)
        mv = repo.get_map(p.user_id, ph.id, map_version) if map_version else repo.latest_map(p.user_id, ph.id)
        if mv is None:
            raise ApiError("NOT_FOUND")
        proj = repo.get_project(p.user_id, ph.project_id)
        lang = lang or request.state.lang
        # F16 + T-018: the date and the paper follow the account's country (the request's, else the stored one, else the
        # language's home country), the same format the app shows (core/dates.ts); the language only picks the words
        where = resolve_country(country, p.country, lang)
        date_text = format_day(clock().astimezone(user_tz(p)).date(), where)
        try:
            pdf, _ = build_pdf(mv.map, ph.width, ph.height, lang, title=proj.title if proj else "", date_text=date_text,
                               font_path=s.elevation_font_path, bold_path=s.elevation_font_bold_path, scale=scale,
                               max_fronts=s.elevation_max_fronts, timeout_s=s.elevation_timeout_s,
                               customer_openings=s.elevation_customer_openings, pagesize=pdf_pagesize(where),
                               units=units, measures=measures,   # T-020 r2: the quote's own units and sizes
                               numbers=_kitchen_numbers(p, ph),   # T-042 P1b: kitchen-wide numbers
                               photo_no=_photo_no(p, ph))         # P1b FIX 4: "Photo N" counts in a 2+ photo job
        except FontMissing:
            raise ApiError("ELEVATION_FONT_MISSING")
        except ScaleInvalid:
            raise ApiError("ELEVATION_SCALE_INVALID")
        except TooManyFronts:
            raise ApiError("ELEVATION_TOO_MANY", max=s.elevation_max_fronts)
        except ElevationTimeout:
            log.warning("elevation pdf over %s s photo=%s", s.elevation_timeout_s, ph.id)
            raise ApiError("TIMEOUT", seconds=int(s.elevation_timeout_s))
        except ElevationError as err:
            raise ApiError("ELEVATION_TOO_FEW" if str(err) == "TOO_FEW_FRONTS" else "ELEVATION_FAILED")
        kind = "mm" if scale else "customer"
        return Response(pdf, media_type="application/pdf", headers={
            **PDF_HEADERS, "Content-Disposition": f'attachment; filename="elevation-{kind}-{lang}.pdf"'})

    PDF_OK = {**ERRORS, 200: {"content": {"application/pdf": {}}}}

    @app.post("/api/v1/photos/{photo_id}/elevation/pdf", responses=PDF_OK, response_class=Response,
              tags=["elevation"], summary="Customer copy: numbered elevation PDF, no measurements (D-91), he / en ($0)")
    def elevation_pdf(request: Request, photo_id: str, body: ElevationPdfIn | None = None,
                      p: Profile = Depends(current_user), _rate: None = Depends(rate("pdf"))):
        body = body or ElevationPdfIn()
        return _elevation_pdf(request, p, photo_id, body.map_version, body.lang, None, body.country)

    @app.post("/api/v1/photos/{photo_id}/elevation/pdf-mm", responses=PDF_OK, response_class=Response,
              tags=["elevation"],
              summary="Elevation PDF with mm: only after the final quote is signed (D-113) and with a scale (D-111)")
    def elevation_pdf_mm(request: Request, photo_id: str, body: ElevationMmPdfIn, p: Profile = Depends(current_user),
                         _rate: None = Depends(rate("pdf"))):
        own_photo(p, photo_id)                       # someone else's photo: 404 before anything else
        if not s.elevation_mm_enabled:               # D-113: the client's flag alone is not proof of a signature
            raise ApiError("ELEVATION_MM_OFF")
        if not body.final_quote_signed:
            raise ApiError("ELEVATION_MM_LOCKED")
        if body.scale is None:
            raise ApiError("ELEVATION_SCALE_REQUIRED")
        measures = {k: (m.w_mm, m.h_mm) for k, m in (body.measures or {}).items()}
        return _elevation_pdf(request, p, photo_id, body.map_version, body.lang, body.scale.model_dump(), body.country,
                              units=body.units or "mm", measures=measures)

    def _job_out(j: Job, request: Request, maps_left=None, over=None) -> JobOut:
        lang = request.state.lang
        err = None
        if j.error:
            e = ApiError(j.error["reason"], datetime.fromisoformat(j.error["resets_at"]) if j.error.get("resets_at")
                         else None, **(j.error.get("params") or {}))
            err = JobError(**e.body(lang, clock(), _tz(request)))
        return JobOut(job_id=j.id, kind=j.kind, status=j.status, request_id=j.request_id, photo_id=j.photo_id,
                      attempts=j.attempts, created_at=_iso(j.created_at), started_at=_iso(j.started_at),
                      finished_at=_iso(j.finished_at), result=j.result, error=err, maps_left_today=maps_left,
                      over_daily_limit=over)

    def _existing(p: Profile, kind: str, rid: str, fingerprint: str) -> Job | None:
        j = repo.job_by_request(p.user_id, kind, rid)
        if j is not None and j.fingerprint != fingerprint:
            raise ApiError("REQUEST_ID_REUSED")
        return j

    def open_job(p: Profile, kind: str, photo_id: str, same=None) -> Job | None:
        """T-102 (app-CLAUDE §5): the photo's open (queued / running) job of this kind – for a render, one that makes
        the same image (`same`, see same_render) – that a new request with ANOTHER request id gets back instead of a
        new job and reservation (a second device, a new login). A job lost by a restart (maintenance's lost-job rule,
        `stale_after_s`) no longer blocks: the existing timeout, no new one. Own rows only (the photo was already
        checked: else 404)."""
        now = clock()
        for j in repo.open_photo_jobs(p.user_id, kind, photo_id):
            if (same is None or same(j)) and not maintenance.is_lost(j, now):
                return j
        return None

    def same_render(color: str, version: int, glass: bool, mode: str | None):
        """T-102 r2 (Vera): an open render makes the same image only for the same colour, glass, mode AND the map
        version the server resolved for this request – never the request's own map_version, which the app's preview
        leaves out (else a render of an older map would be handed back after another device saved a new one)."""
        return lambda j: ((j.params or {}).get("color") == color and int((j.params or {}).get("map_version") or 0) == version
                          and bool((j.params or {}).get("paint_included_glass")) == glass
                          and (j.params or {}).get("mode") == mode)

    def started_job(p: Profile, ph: Photo, tz, now) -> bool:
        """D-151 – a STARTED job may finish past the user's daily map limit; a new job waits for the next day.

        Started (same day, T-013d r2): at least one of the job's OTHER photos got an automatic map the engine accepted
        within the limit (not a grace map; queued, running or done, not failed) TODAY – the user's day in their time
        zone, as the daily count uses. A job from an earlier day is not started today. Grace maps never start a job,
        so the first accepted map of the day was made before the limit was hit.
        Cap (attempts, not successes): the job's accepted non-grace maps plus EVERY grace attempt (also failed ones,
        each was paid) must stay under MAX_PHOTOS_PER_PROJECT (8). The photo itself must have no accepted map (no
        second map of a photo past the limit); a failed grace map may be tried again only while the cap allows.
        T-033 (billing review 3): the tries of the job's DELETED photos still count (projects.map_tries_deleted, added
        by DELETE /photos/{id}), so deleting and re-uploading a photo never gives the grace back."""
        today = now.astimezone(tz).date()
        mine = repo.auto_map_jobs(p.user_id, ph.id)
        if any(j.status != "failed" for j in mine):
            return False
        pr = repo.get_project(p.user_id, ph.project_id)
        started, used = False, (pr.map_tries_deleted if pr else 0)
        for x in repo.list_photos(p.user_id, ph.project_id):
            jobs = mine if x.id == ph.id else repo.auto_map_jobs(p.user_id, x.id)
            used += _cap_tries(jobs)                                  # every grace try counts, failed or not
            if x.id != ph.id and any(not (j.params or {}).get("grace") and j.status != "failed" and j.created_at
                                     and j.created_at.astimezone(tz).date() == today for j in jobs):
                started = True
        return started and used < s.max_photos_per_project

    @app.post("/api/v1/jobs/auto-map", response_model=JobOut, status_code=202, responses=ERRORS, tags=["jobs"],
              summary="Start an automatic map for a photo (paid: spend guard D-11; 429 = limit, with reason + reset). "
                      "A map the agent did not finish (T-094) is done with result.finished false and result.reason "
                      "'deadline' or 'turns': the app says it needs checking")
    def submit_auto_map(request: Request, response: Response, body: AutoMapIn, p: Profile = Depends(current_user)):
        rid = _uuid_or("REQUEST_ID_INVALID", body.request_id)
        ph = own_photo(p, body.photo_id)                   # someone else's / no photo: 404 first (cross-user test)
        if body.provider_consent is not True:          # T-039 (D-209): before any reservation, job or call
            raise ApiError("PROVIDER_CONSENT_REQUIRED")
        tz = user_tz(p)
        with submit_lock:
            j = _existing(p, "auto_map", rid, ph.id) or open_job(p, "auto_map", ph.id)   # T-102: one map per photo
            if j is not None:
                response.status_code = 200
                return _job_out(j, request)
            if not map_provider.ready:
                raise ApiError("AUTO_MAP_OFF")
            check_queue(p.user_id)                          # T-030 item 6: before the reservation (nothing charged)
            job_id = new_id()
            over = None
            reserve = lambda grace=False: spend.reserve(  # noqa: E731
                user_id=p.user_id, job_id=job_id, request_id=rid, service=map_provider.service, kind="map",
                est_usd=s.auto_map_est_usd, user_tz=tz, now=clock(), **({"grace": True} if grace else {}))
            try:
                try:
                    res = reserve()
                except ApiError as e:
                    # D-151: past the daily count, a started job may still finish (new jobs keep the hard stop)
                    if e.reason != "USER_DAILY" or not started_job(p, ph, tz, clock()):
                        raise
                    res, over = reserve(grace=True), True
            except ApiError:
                raise
            except Exception as e:                                    # noqa: BLE001 – fail closed, no call
                log.error("spend reserve failed %s", type(e).__name__)
                raise ApiError("ENGINE_DOWN")
            if res.repeated:     # T-030 (billing B1): no job holds this request id, so an earlier reservation never
                raise ApiError("REQUEST_ID_REUSED")      # covers a new paid call (the guard refuses this too)
            job = Job(job_id, p.user_id, "auto_map", rid, ph.id, ph.id,
                      {"est_usd": s.auto_map_est_usd, "small_override": ph.small_override,
                       "provider_consent": True, "consent_version": body.consent_version,   # T-039, jobs.params
                       **({"grace": True} if over else {})},           # D-151: a grace try (counts against the cap)
                      ledger_id=res.ledger_id, created_at=clock())
            job, _ = repo.add_job_or_existing(job)
        reopen_on_work(p, ph.project_id)
        runner.submit(job)
        return _job_out(job, request, res.maps_left_today, over)

    @app.post("/api/v1/jobs/render", response_model=JobOut, status_code=202, responses=ERRORS, tags=["jobs"],
              summary="Start a recolour render (photo + map + colour; $0; refused if any pixel outside the fronts changes)")
    def submit_render(request: Request, response: Response, body: RenderIn, p: Profile = Depends(current_user),
                      _rate: None = Depends(rate("render"))):
        rid = _uuid_or("REQUEST_ID_INVALID", body.request_id)
        if not COLOR.match(body.color):
            raise ApiError("COLOR_INVALID")
        ph = own_photo(p, body.photo_id)
        color = body.color.upper()
        key = f"{ph.id}|{color}|{body.map_version}" + ("|glass" if body.paint_included_glass else "")
        with submit_lock:
            j = _existing(p, "render", rid, key)
            if j is not None:
                response.status_code = 200
                return _job_out(j, request)
            if not render_engine.ready:
                raise ApiError("RENDER_OFF")
            mv = repo.get_map(p.user_id, ph.id, body.map_version) if body.map_version else repo.latest_map(p.user_id, ph.id)
            if mv is None:
                raise ApiError("NOT_FOUND")
            j = open_job(p, "render", ph.id, same_render(color, mv.version, bool(body.paint_included_glass), None))
            if j is not None:                               # T-102: the same image is already being made
                response.status_code = 200
                app.state.rate.refund(p.user_id, "render")   # T-107: handed back, nothing started: no token
                return _job_out(j, request)
            check_queue(p.user_id)                          # T-030 item 6
            job = Job(new_id(), p.user_id, "render", rid, key, ph.id,
                      {"color": color, "map_version": mv.version, **({"paint_included_glass": True} if body.paint_included_glass else {})},
                      created_at=clock())
            job, _ = repo.add_job_or_existing(job)
        reopen_on_work(p, ph.project_id)
        runner.submit(job)
        return _job_out(job, request)

    @app.post("/api/v1/jobs/straighten", response_model=JobOut, status_code=202, responses=ERRORS, tags=["jobs"],
              summary="Start an \"align fronts\" preview (D-176 step 2; checked maps only, D-177): a render job with "
                      "result.mode 'straighten', result.shown and, when not shown, result.reason_code (the image is "
                      "then the as-is render)")
    def submit_straighten(request: Request, response: Response, body: RenderIn, p: Profile = Depends(current_user),
                          _rate: None = Depends(rate("straighten"))):
        # T-023: one route; the engine's contract (Ruler t10-straighten RESULT.md) is mirrored in cloud/straighten.py and
        # web/src/core/straighten.ts only. Kind stays "render" (the jobs table allows auto_map | render; no migration).
        if not straightener.ready:
            raise ApiError("STRAIGHTEN_OFF")
        rid = _uuid_or("REQUEST_ID_INVALID", body.request_id)
        if not COLOR.match(body.color):
            raise ApiError("COLOR_INVALID")
        ph = own_photo(p, body.photo_id)
        color = body.color.upper()
        fp = f"straighten|{ph.id}|{color}|{body.map_version}" + ("|glass" if body.paint_included_glass else "")   # T-024: as the render route
        with submit_lock:
            j = _existing(p, "render", rid, fp)
            if j is not None:
                response.status_code = 200
                return _job_out(j, request)
            if not render_engine.ready:
                raise ApiError("RENDER_OFF")
            mv = repo.get_map(p.user_id, ph.id, body.map_version) if body.map_version else repo.latest_map(p.user_id, ph.id)
            if mv is None:
                raise ApiError("NOT_FOUND")
            m = mv.map or {}
            if not (m.get("owner_checked") or m.get("carpenter_checked")):   # D-177: owner- or carpenter-checked only
                raise ApiError("MAP_NOT_CHECKED")
            j = open_job(p, "render", ph.id, same_render(color, mv.version, bool(body.paint_included_glass), "straighten"))
            if j is not None:                               # T-102: as the render route
                response.status_code = 200
                app.state.rate.refund(p.user_id, "straighten")   # T-107: as the render route
                return _job_out(j, request)
            check_queue(p.user_id)                          # T-030 item 6
            job = Job(new_id(), p.user_id, "render", rid, fp, ph.id,
                      {"color": color, "map_version": mv.version, "mode": "straighten",
                       **({"paint_included_glass": True} if body.paint_included_glass else {})}, created_at=clock())
            job, _ = repo.add_job_or_existing(job)
        reopen_on_work(p, ph.project_id)   # T-028: as the render route
        runner.submit(job)
        return _job_out(job, request)

    @app.get("/api/v1/jobs/{job_id}", response_model=JobOut, responses=ERRORS, tags=["jobs"],
             summary="Job status (poll until done / failed; a failure carries the exact reason)")
    def get_job(request: Request, job_id: str, p: Profile = Depends(current_user)):
        job_id = _id(job_id)                         # T-033: not a UUID → 404
        j = repo.get_job(p.user_id, job_id)
        if j is None:
            raise ApiError("NOT_FOUND")
        return _job_out(j, request)

    @app.get("/api/v1/jobs/{job_id}/image", responses={**ERRORS, 200: {"content": {"image/jpeg": {}}}},
             response_class=Response, tags=["jobs"], summary="A finished render (owner only)")
    def get_job_image(job_id: str, p: Profile = Depends(current_user)):
        job_id = _id(job_id)                         # T-033: not a UUID → 404
        j = repo.get_job(p.user_id, job_id)
        if j is None or j.kind != "render" or j.status != "done":
            raise ApiError("NOT_FOUND")
        ph = own_photo(p, j.photo_id)
        data = storage.get("renders", p.user_id, render_path(ph.project_id, ph.id, j.id))
        if data is None:
            raise ApiError("NOT_FOUND")
        return Response(data, media_type="image/jpeg", headers=JPEG_HEADERS)

    # -- T-073: the maker-site simulator (cloud/sim.py): its own memory store, the same engine pipeline and spend guard
    sim = sim or SIM.Sim(settings=s, spend=spend, map_provider=map_provider, render_engine=render_engine, clock=clock,
                         sleep=sleep, leads=_sim_leads(s, sb, storage, supabase_transport))
    app.state.sim = sim
    SIM.add_sim_routes(app, sim, ERRORS, LOGIN_OK)

    return app


def _sim_leads(s: Settings, sb, storage, transport):
    """T-073: where leads are stored (never sent anywhere): memory (demo default) or the sim_leads table."""
    if s.sim_leads != "supabase":
        return SIM.MemoryLeads()
    client = sb or SupabaseClient(s.supabase_url, s.supabase_secret_key, transport=transport)
    return SIM.SupabaseLeads(client, storage if s.storage_mode == "supabase" else SupabaseStorage(client))
