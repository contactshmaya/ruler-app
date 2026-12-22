"""Cloud engine settings, read from environment variables (set by the owner in Railway; app-CLAUDE §2).

Only variable NAMES appear in code, logs and errors – never values. Production refuses to start with a fake or
in-memory adapter (fail closed): those exist for local development, tests and staging demos only.
RULER_ENV must be set explicitly (no default, T-027 audit fix 1): a missing, empty or unknown value refuses to start.
The fake (test) login is allowed only with RULER_ENV=development or test, and never next to a real Supabase adapter.
"""
import os
import uuid
from dataclasses import dataclass, field
from datetime import timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ENVS = ("development", "test", "staging", "production")
FAKE_LOGIN_ENVS = ("development", "test")   # the only places AUTH_MODE=fake may start (T-027 audit fix 1)
REAL_DATA_ENVS = ("staging", "production")  # real carpenters' photos may be there

# T-033 (T-030 item 11, privacy review F3): automatic maps send the work image to the AI provider. They stay OFF by
# default everywhere, and AUTO_MAP_PROVIDER=agent is refused in staging / production until BOTH exist: the blur of
# personal data before any photo leaves us (D-184) and the per-photo consent check on the way to the provider. These
# are code facts, not settings: flip one only in the change that builds it (with the privacy text naming the
# provider and the owner's OK, review F3). Development / test keep `agent` for owner-approved paid runs (D-93).
AUTO_MAP_PRECONDITIONS = {"blur": False, "consent_check": False}

# T-036: in staging / production the renderer's assets (colour library + textures, never in git) are downloaded at
# start-up from the private Supabase Storage bucket `render-assets` into this folder (inside the container), each file
# checked against the bucket's manifest (SHA-256). No owner variable needed; RENDER_ASSETS_DIR overrides the folder.
DEFAULT_RENDER_ASSETS_DIR = "/data/render-assets"

DEFAULT_MAINTENANCE_INTERVAL_S = 900.0      # T-033: lost jobs, stale reservations, retention (cloud/maintenance.py)

# Bundled elevation-PDF font (D-121): Noto Sans Hebrew 3.001, SIL OFL 1.1 (fonts/NotoSansHebrew/OFL.txt, docs/licences.md).
FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", "NotoSansHebrew")
DEFAULT_FONT_PATH = os.path.join(FONT_DIR, "NotoSansHebrew-Regular.ttf")
DEFAULT_FONT_BOLD_PATH = os.path.join(FONT_DIR, "NotoSansHebrew-Bold.ttf")


class ConfigError(RuntimeError):
    """Startup refused. The message names the variable, never its value."""


def resolve_tz(name: str) -> tzinfo:
    """IANA name (needs a tz database: the OS one in Docker, the `tzdata` package on Windows), or `UTC`, or a fixed
    offset `+HH:MM` / `-HH:MM` (no daylight saving – for tests and development only)."""
    if name == "UTC":
        return timezone.utc
    if len(name) == 6 and name[0] in "+-" and name[3] == ":" and name[1:3].isdigit() and name[4:].isdigit():
        sign = 1 if name[0] == "+" else -1
        return timezone(sign * timedelta(hours=int(name[1:3]), minutes=int(name[4:])))
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise ConfigError(f"unknown time zone in a setting or profile (no tz database? see handover): {type(e).__name__}") from e


def _get(env, name, default=None):
    v = env.get(name)
    return default if v is None or v == "" else v


def _get_secret(env, name):
    """T-037: a secret / URL setting. Surrounding whitespace and newlines are stripped (a common paste slip in the
    Railway screen); anything inside the value is left as it is and checked by `check_supabase_settings`."""
    v = env.get(name)
    v = v.strip() if isinstance(v, str) else v
    return v or None


# T-037 (incident 2026-12-22, deploy be528f1): a garbled SUPABASE_SECRET_KEY (a '→' inside) crashed start-up deep in
# httpx (`UnicodeEncodeError` on the `apikey` header) with a traceback that never named the variable. These checks run
# before any client is made; the message names the variable and the rule, never the value or a part of it.
_B64URL = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
_KEY_BODY = _B64URL                         # sb_secret_ keys: letters, digits, '-' and '_'
DEV_HOSTS = ("localhost", "127.0.0.1")


def _ascii_problem(v: str) -> str | None:
    """Printable ASCII with no whitespace (a value that goes into an HTTP header or a URL). Position only, no text."""
    for i, ch in enumerate(v):
        if ord(ch) > 126:
            return f"non-ASCII character at position {i}"
        if ch.isspace():
            return f"whitespace inside at position {i}"
        if ord(ch) < 32 or ord(ch) == 127:
            return f"control character at position {i}"
    return None


def secret_key_problem(v: str) -> str | None:
    """None when `v` looks like a Supabase secret key: `sb_secret_` + letters / digits / '-' / '_', or a legacy
    secret-key JWT (`eyJ…`, three dot-separated base64url parts). Otherwise the broken rule (never the value)."""
    bad = _ascii_problem(v)
    if bad:
        return bad
    if v.startswith("sb_secret_"):
        body = v[len("sb_secret_"):]
        if not body or any(ch not in _KEY_BODY for ch in body):
            return "sb_secret_ must be followed by letters, digits, '-' or '_' only"
        return None
    if v.startswith("eyJ"):
        parts = v.split(".")
        if len(parts) != 3 or not all(parts) or any(ch not in _B64URL for p in parts for ch in p):
            return "a legacy JWT key needs three dot-separated base64url parts"
        return None
    if v.startswith("sb_publishable_"):
        return "this is a publishable key; the engine needs the secret key (sb_secret_…)"
    return "must start with sb_secret_ or be a legacy JWT (eyJ…)"


def url_problem(v: str) -> str | None:
    """None when `v` is https://<host> (optional port, optional trailing '/'), or http://localhost / 127.0.0.1 for
    development and tests. Otherwise the broken rule (never the value)."""
    from urllib.parse import urlsplit
    bad = _ascii_problem(v)
    if bad:
        return bad
    try:
        u = urlsplit(v)
        host, _port = u.hostname, u.port                    # .port raises ValueError on a bad port
    except ValueError:
        return "not a valid URL"
    if u.scheme not in ("https", "http") or not host:
        return "must be https://<project>.supabase.co"
    if u.scheme == "http" and host not in DEV_HOSTS:
        return "must use https:// (http only for localhost / 127.0.0.1)"
    if u.username or u.password or u.query or u.fragment or u.path not in ("", "/"):
        return "must be the project's base URL only (https://<project>.supabase.co, no path, query or login)"
    return None


def _choice(env, name, options, default):
    v = _get(env, name, default)
    if v not in options:
        raise ConfigError(f"{name} must be one of {', '.join(options)}")
    return v


def _num(env, name, default, cast=float):
    try:
        return cast(_get(env, name, default))
    except (TypeError, ValueError) as e:
        raise ConfigError(f"{name} must be a number") from e


def _required_env(env) -> str:
    v = _get(env, "RULER_ENV")
    if v is None:
        raise ConfigError("RULER_ENV is not set: set it to one of " + ", ".join(ENVS) + " (no default; fail closed)")
    if v not in ENVS:
        raise ConfigError("RULER_ENV must be one of " + ", ".join(ENVS))
    return v


@dataclass
class Settings:
    env: str = "development"
    auth_mode: str = "fake"                 # supabase | fake
    supabase_url: str | None = None
    supabase_jwt_secret: str | None = field(default=None, repr=False)
    supabase_secret_key: str | None = field(default=None, repr=False)   # engine only: bypasses RLS
    storage_mode: str = "local"             # local | supabase
    local_storage_dir: str = "data/cloud-storage"
    data_mode: str = "memory"               # memory | supabase
    spend_mode: str = "memory"              # memory | supabase
    kill_switch: bool = False
    cap_daily_usd: float = 15.0             # D-11, raised by D-117
    cap_monthly_usd: float = 200.0          # D-11
    cap_user_daily_maps: int = 5            # D-11, lowered by D-196
    auto_map_est_usd: float | None = None   # reservation per map; None → 1.50 for the agent (T7 max $0.70 + one
                                            # worst-case turn ≤ ~$0.50, T-011 QA 2), 1.00 otherwise
    app_tz: str = "Asia/Jerusalem"          # app-wide caps use Israel time (spend-guard design)
    default_user_tz: str = "Asia/Jerusalem"
    auto_map_provider: str = "off"          # off | fake | agent
    render_engine: str = "off"              # off | fake | yuval
    render_assets_dir: str = ""             # yuval: colours + textures folder (never in git); dev falls back to Ruler;
                                            # staging / production: DEFAULT_RENDER_ASSETS_DIR, filled at start-up from
                                            # the private bucket `render-assets` (T-036, cloud/render_assets.py)
    cors_origins: tuple = ()
    max_photos_per_project: int = 8         # architecture §2; D-98 (5-8 photos per job), D-140
    max_upload_mb: float = 25.0
    job_workers: int = 2
    map_timeout_s: float | None = None      # None → 300 s for the agent (T7: up to 209 s, T-011 QA 5), 180 s otherwise
    render_timeout_s: float = 90.0
    job_retries: int = 2                    # $0 steps only; a paid call is never retried (app-CLAUDE §5)
    elevation_font_path: str | None = DEFAULT_FONT_PATH  # TTF with Hebrew, embeddable licence (docs/licences.md); None = no Hebrew PDF
    elevation_font_bold_path: str | None = DEFAULT_FONT_BOLD_PATH
    elevation_mm_enabled: bool = False      # D-113: off until a server-side signed-final-quote record exists
    elevation_customer_openings: bool = True  # T-009, D-160 (tentative): openings + handles on the customer copy; one switch
    elevation_max_fronts: int = 400         # a real kitchen has < 100; measured 12-15: 400 fronts ≈ 8 s per PDF, 2000 ≈ 37–48 s
    elevation_timeout_s: float = 20.0       # per PDF
    invites: str | None = None              # T-030: off | list | supabase (pilot = invite only; production: supabase);
                                            # None → supabase when DATA_MODE=supabase, else off
    invite_allowlist: tuple = ()            # T-030, INVITES=list (fake login only): user ids allowed in
    raw_upload_allowlist: tuple = ()        # D-196, INVITES=list: user ids that may upload customer photos (until blur)
    straighten_preview: str = "off"         # T-023 (D-176/D-177): off | stub (as-is render, marked) | engine (ready only
                                            # when the kitchens pack has straighten.enabled; cloud/straighten.py)
    # T-030 items 5 + 6 (cloud/limits.py). Every value must be >= 1.
    max_body_kb: int = 3072                 # any body except the photo upload: a map is <= 2 MB (mapdoc.MAX_BYTES)
    max_photo_mp: float = 25.0              # decoded pixels (million): a 24 MP phone photo (5712 x 4284) still opens;
                                            # the app sends <= 2016 px (4.1 MP). 7745 x 7745 (60 MP, 242 KB PNG) is refused
    uploads_per_user: int = 2               # photo uploads at the same time per user (the app sends one at a time)
    rate_upload: tuple = (20, 120)          # photo uploads per user: per minute, per hour (8 photos per job)
    rate_render: tuple = (20, 300)          # recolour previews per user: per minute, per hour
    rate_straighten: tuple = (10, 100)      # align-fronts previews per user: per minute, per hour
    rate_pdf: tuple = (10, 120)             # elevation PDFs (both kinds) per user: per minute, per hour
    user_open_jobs: int = 12                # queued + running jobs per user (8 photo maps of one job + previews)
    job_queue_max: int = 40                 # queued + running jobs in this engine; new paid / background work refused
    maintenance_interval_s: float | None = None  # T-033: seconds between in-engine maintenance runs; 0 = off;
                                            # None → 0 for RULER_ENV=test, else DEFAULT_MAINTENANCE_INTERVAL_S

    @classmethod
    def from_env(cls, env=None) -> "Settings":
        env = os.environ if env is None else env
        s = cls(
            env=_required_env(env),
            auth_mode=_choice(env, "AUTH_MODE", ("supabase", "fake"), "fake"),
            supabase_url=_get_secret(env, "SUPABASE_URL"),
            supabase_jwt_secret=_get_secret(env, "SUPABASE_JWT_SECRET"),
            supabase_secret_key=_get_secret(env, "SUPABASE_SECRET_KEY"),
            storage_mode=_choice(env, "STORAGE_MODE", ("local", "supabase"), "local"),
            local_storage_dir=_get(env, "LOCAL_STORAGE_DIR", "data/cloud-storage"),
            data_mode=_choice(env, "DATA_MODE", ("memory", "supabase"), "memory"),
            spend_mode=_choice(env, "SPEND_MODE", ("memory", "supabase"), "memory"),
            kill_switch=_choice(env, "SPEND_KILL_SWITCH", ("on", "off"), "off") == "on",
            cap_daily_usd=_num(env, "CAP_DAILY_USD", 15.0),
            cap_monthly_usd=_num(env, "CAP_MONTHLY_USD", 200.0),
            cap_user_daily_maps=_num(env, "CAP_USER_DAILY_MAPS", 5, int),
            auto_map_est_usd=_num(env, "AUTO_MAP_EST_USD", None) if _get(env, "AUTO_MAP_EST_USD") else None,
            app_tz=_get(env, "APP_TZ", "Asia/Jerusalem"),
            default_user_tz=_get(env, "DEFAULT_USER_TZ", "Asia/Jerusalem"),
            auto_map_provider=_choice(env, "AUTO_MAP_PROVIDER", ("off", "fake", "agent"), "off"),
            render_engine=_choice(env, "RENDER_ENGINE", ("off", "fake", "yuval"), "off"),
            render_assets_dir=_get(env, "RENDER_ASSETS_DIR", ""),
            cors_origins=tuple(o.strip() for o in _get(env, "CORS_ORIGINS", "").split(",") if o.strip()),
            max_photos_per_project=_num(env, "MAX_PHOTOS_PER_PROJECT", 8, int),
            max_upload_mb=_num(env, "MAX_UPLOAD_MB", 25.0),
            job_workers=_num(env, "JOB_WORKERS", 2, int),
            map_timeout_s=_num(env, "MAP_TIMEOUT_S", None) if _get(env, "MAP_TIMEOUT_S") else None,
            render_timeout_s=_num(env, "RENDER_TIMEOUT_S", 90.0),
            job_retries=_num(env, "JOB_RETRIES", 2, int),
            # bundled Noto Sans Hebrew unless overridden; a custom regular font without a bold one draws bold with it too
            elevation_font_path=_get(env, "ELEVATION_FONT_PATH", DEFAULT_FONT_PATH),
            elevation_font_bold_path=_get(env, "ELEVATION_FONT_BOLD_PATH",
                                          None if _get(env, "ELEVATION_FONT_PATH") else DEFAULT_FONT_BOLD_PATH),
            elevation_mm_enabled=_choice(env, "ELEVATION_MM_ENABLED", ("on", "off"), "off") == "on",
            elevation_customer_openings=_choice(env, "ELEVATION_CUSTOMER_OPENINGS", ("on", "off"), "on") == "on",
            elevation_max_fronts=_num(env, "ELEVATION_MAX_FRONTS", 400, int),
            elevation_timeout_s=_num(env, "ELEVATION_TIMEOUT_S", 20.0),
            straighten_preview=_choice(env, "STRAIGHTEN_PREVIEW", ("off", "stub", "engine"), "off"),
            # T-030: invite only; default on wherever the data is in Supabase (production refuses anything else)
            invites=_choice(env, "INVITES", ("off", "list", "supabase"),
                            "supabase" if _get(env, "DATA_MODE") == "supabase" else "off"),
            invite_allowlist=tuple(u.strip() for u in _get(env, "INVITE_ALLOWLIST", "").split(",") if u.strip()),
            raw_upload_allowlist=tuple(u.strip() for u in _get(env, "RAW_UPLOAD_ALLOWLIST", "").split(",")
                                       if u.strip()),
            max_body_kb=_num(env, "MAX_BODY_KB", 3072, int),
            max_photo_mp=_num(env, "MAX_PHOTO_MP", 25.0),
            uploads_per_user=_num(env, "UPLOADS_PER_USER", 2, int),
            rate_upload=(_num(env, "RATE_UPLOAD_PER_MIN", 20, int), _num(env, "RATE_UPLOAD_PER_HOUR", 120, int)),
            rate_render=(_num(env, "RATE_RENDER_PER_MIN", 20, int), _num(env, "RATE_RENDER_PER_HOUR", 300, int)),
            rate_straighten=(_num(env, "RATE_STRAIGHTEN_PER_MIN", 10, int),
                             _num(env, "RATE_STRAIGHTEN_PER_HOUR", 100, int)),
            rate_pdf=(_num(env, "RATE_PDF_PER_MIN", 10, int), _num(env, "RATE_PDF_PER_HOUR", 120, int)),
            user_open_jobs=_num(env, "USER_OPEN_JOBS", 12, int),
            job_queue_max=_num(env, "JOB_QUEUE_MAX", 40, int),
            maintenance_interval_s=(_num(env, "MAINTENANCE_INTERVAL_S", None)
                                    if _get(env, "MAINTENANCE_INTERVAL_S") else None),
        )
        s.validate()
        return s

    def __post_init__(self):
        if self.invites is None:
            self.invites = "supabase" if self.data_mode == "supabase" else "off"
        agent = self.auto_map_provider == "agent"
        if self.auto_map_est_usd is None:
            self.auto_map_est_usd = 1.5 if agent else 1.0
        if self.map_timeout_s is None:
            self.map_timeout_s = 300.0 if agent else 180.0
        if self.maintenance_interval_s is None:
            self.maintenance_interval_s = 0.0 if self.env == "test" else DEFAULT_MAINTENANCE_INTERVAL_S
        if self.downloads_render_assets and not self.render_assets_dir:
            self.render_assets_dir = DEFAULT_RENDER_ASSETS_DIR     # T-036: no new owner variable

    @property
    def downloads_render_assets(self) -> bool:
        """T-036: staging / production with Yuval's renderer fetch the assets from the private bucket at start-up
        (development / test keep the local folder: RENDER_ASSETS_DIR or the Ruler copy)."""
        return self.render_engine == "yuval" and self.env in REAL_DATA_ENVS

    def check_auto_map(self) -> None:
        """T-033 (item 11): no automatic maps on real photos before the blur and the consent check exist."""
        if self.auto_map_provider == "agent" and self.env in REAL_DATA_ENVS:
            missing = [k for k, ok in AUTO_MAP_PRECONDITIONS.items() if not ok]
            if missing:
                raise ConfigError(f"AUTO_MAP_PROVIDER=agent is not allowed when RULER_ENV={self.env}: "
                                  f"not built yet: {', '.join(missing)} (privacy review F3, D-184)")

    def check_web_origins(self) -> None:
        """T-033 (security nit N4): CORS_ORIGINS never '*' in staging / production; in production at least one origin,
        each https://. Checked when the app is made (also for settings built in code)."""
        if self.env in REAL_DATA_ENVS and any(o == "*" or "*" in o for o in self.cors_origins):
            raise ConfigError(f"CORS_ORIGINS may not contain '*' when RULER_ENV={self.env}")
        if self.env == "production":
            if not self.cors_origins:
                raise ConfigError("CORS_ORIGINS is required when RULER_ENV=production (the web app's https origin)")
            if any(not o.startswith("https://") or o.rstrip("/") != o or o.count("/") != 2 for o in self.cors_origins):
                raise ConfigError("CORS_ORIGINS must be https origins (https://host, no path) when RULER_ENV=production")

    def check_login_mode(self) -> None:
        """Fail closed on the fake (test) login: `Bearer fake:<any uuid>` lets anyone act as any user, so it may run
        only where RULER_ENV says development or test, and never with a real Supabase adapter (T-027 audit fix 1)."""
        if self.env not in ENVS:
            raise ConfigError("RULER_ENV must be one of " + ", ".join(ENVS))
        if self.auth_mode != "fake":
            return
        if self.env not in FAKE_LOGIN_ENVS:
            raise ConfigError(f"AUTH_MODE=fake is not allowed when RULER_ENV={self.env} "
                              f"(only with RULER_ENV={' or '.join(FAKE_LOGIN_ENVS)})")
        if "supabase" in (self.data_mode, self.spend_mode, self.storage_mode):
            raise ConfigError("AUTH_MODE=fake is not allowed with DATA_MODE / SPEND_MODE / STORAGE_MODE=supabase")

    def check_invites(self) -> None:
        """T-030 (pilot = invite only): `supabase` = the access.invites table (needs the secret key), `list` = the
        INVITE_ALLOWLIST user ids (fake login only), `off` = everyone (development / test only). The D-196 photo-upload
        flag follows the same mode: invites.raw_upload_allowed / RAW_UPLOAD_ALLOWLIST; `off` = no upload check."""
        if self.invites not in ("off", "list", "supabase"):
            raise ConfigError("INVITES must be one of off, list, supabase")
        if self.env == "production" and self.invites != "supabase":
            raise ConfigError(f"INVITES={self.invites} is not allowed when RULER_ENV=production (invite only: supabase)")
        if self.invites == "supabase" and not (self.supabase_url and self.supabase_secret_key):
            raise ConfigError("INVITES=supabase needs SUPABASE_URL and SUPABASE_SECRET_KEY")
        if self.invites == "list" and self.auth_mode != "fake":
            raise ConfigError("INVITES=list is only for AUTH_MODE=fake (a real login uses INVITES=supabase)")
        for name, ids in (("INVITE_ALLOWLIST", self.invite_allowlist), ("RAW_UPLOAD_ALLOWLIST", self.raw_upload_allowlist)):
            for u in ids:
                try:
                    uuid.UUID(str(u))
                except ValueError:
                    raise ConfigError(f"{name} must be user ids (uuid), comma-separated") from None

    def validate(self) -> None:
        if self.auth_mode == "supabase" and not (self.supabase_url or self.supabase_jwt_secret):
            raise ConfigError("AUTH_MODE=supabase needs SUPABASE_URL (signing keys) and/or SUPABASE_JWT_SECRET (HS256)")
        if self.auth_mode == "supabase" and self.supabase_jwt_secret and not self.supabase_url:
            raise ConfigError("SUPABASE_JWT_SECRET needs SUPABASE_URL too (the token issuer is checked)")
        uses_db = "supabase" in (self.data_mode, self.spend_mode, self.storage_mode)
        if uses_db and not (self.supabase_url and self.supabase_secret_key):
            raise ConfigError("DATA_MODE / SPEND_MODE / STORAGE_MODE=supabase need SUPABASE_URL and SUPABASE_SECRET_KEY")
        self.check_login_mode()
        self.check_invites()
        self.check_auto_map()
        if self.maintenance_interval_s < 0 or 0 < self.maintenance_interval_s < 60:
            raise ConfigError("MAINTENANCE_INTERVAL_S must be 0 (off) or at least 60")
        if self.env == "production" and not self.maintenance_interval_s:
            raise ConfigError("MAINTENANCE_INTERVAL_S=0 is not allowed when RULER_ENV=production (retention and the "
                              "stale-reservation sweep run in the engine)")
        if self.env == "production":
            for name, val, bad in (("AUTH_MODE", self.auth_mode, "fake"), ("DATA_MODE", self.data_mode, "memory"),
                                   ("SPEND_MODE", self.spend_mode, "memory"), ("STORAGE_MODE", self.storage_mode, "local"),
                                   ("AUTO_MAP_PROVIDER", self.auto_map_provider, "fake"),
                                   ("RENDER_ENGINE", self.render_engine, "fake")):
                if val == bad:
                    raise ConfigError(f"{name}={bad} is not allowed when RULER_ENV=production")
            # T-036: RENDER_ENGINE=yuval no longer needs RENDER_ASSETS_DIR here: the folder defaults to
            # DEFAULT_RENDER_ASSETS_DIR and is filled from the private bucket at start-up. Fail closed there: until every
            # file matches the manifest the renderer is not ready (health: render RENDER_OFF), the rest of the engine runs.
        if min(self.cap_daily_usd, self.cap_monthly_usd, self.auto_map_est_usd) < 0 or self.cap_user_daily_maps < 0:
            raise ConfigError("caps and AUTO_MAP_EST_USD must be >= 0")
        resolve_tz(self.app_tz)
        resolve_tz(self.default_user_tz)
        for name, path in (("ELEVATION_FONT_PATH", self.elevation_font_path),
                           ("ELEVATION_FONT_BOLD_PATH", self.elevation_font_bold_path)):
            if path and not os.path.isfile(path):
                raise ConfigError(f"{name} is not a readable font file")
        if self.env == "production" and self.elevation_mm_enabled:
            raise ConfigError("ELEVATION_MM_ENABLED=on is not allowed when RULER_ENV=production "
                              "(D-113: needs a server-side signed-final-quote record first)")
        if self.env == "production" and self.straighten_preview == "stub":
            raise ConfigError("STRAIGHTEN_PREVIEW=stub is not allowed when RULER_ENV=production")
        if self.elevation_max_fronts < 2 or self.elevation_timeout_s <= 0:
            raise ConfigError("ELEVATION_MAX_FRONTS must be >= 2 and ELEVATION_TIMEOUT_S > 0")
        if self.elevation_font_bold_path and not self.elevation_font_path:
            raise ConfigError("ELEVATION_FONT_BOLD_PATH needs ELEVATION_FONT_PATH too")
        self.check_limits()
        self.check_supabase_settings()     # last, so the existing checks keep their order (T-037)

    def check_supabase_settings(self) -> None:
        """T-037: the values that go into an HTTP header (SUPABASE_SECRET_KEY: `apikey` / `Authorization`) or a base URL
        (SUPABASE_URL: REST, Storage, Auth admin, JWKS, token issuer) are checked when a configured mode uses them, so a
        garbled value stops start-up with one line naming the variable instead of a traceback inside httpx.
        SUPABASE_JWT_SECRET (HS256 login check) is not sent anywhere but must be printable ASCII too: a garbled one would
        refuse every login. Also run from create_app for settings built in code."""
        uses_db = "supabase" in (self.data_mode, self.spend_mode, self.storage_mode)
        uses_key = uses_db or self.invites == "supabase" or self.downloads_render_assets or (
            self.auth_mode == "supabase" and bool(self.supabase_secret_key))      # the Auth admin API (account delete)
        uses_url = uses_key or self.auth_mode == "supabase"
        if uses_url and self.supabase_url:
            bad = url_problem(self.supabase_url)
            if bad:
                raise ConfigError(f"SUPABASE_URL is not a Supabase project URL ({bad})")
        if uses_key and self.supabase_secret_key:
            bad = secret_key_problem(self.supabase_secret_key)
            if bad:
                raise ConfigError(f"SUPABASE_SECRET_KEY is not a Supabase secret key ({bad})")
        if self.auth_mode == "supabase" and self.supabase_jwt_secret:
            bad = _ascii_problem(self.supabase_jwt_secret)
            if bad:
                raise ConfigError(f"SUPABASE_JWT_SECRET is not a usable JWT secret ({bad})")

    def check_limits(self) -> None:
        """T-030 items 5 + 6: every request limit is a positive number (no 'unlimited' value: fail closed)."""
        for name, val in (("MAX_BODY_KB", self.max_body_kb), ("MAX_PHOTO_MP", self.max_photo_mp),
                          ("MAX_UPLOAD_MB", self.max_upload_mb), ("UPLOADS_PER_USER", self.uploads_per_user),
                          ("RATE_UPLOAD_PER_MIN", self.rate_upload[0]), ("RATE_UPLOAD_PER_HOUR", self.rate_upload[1]),
                          ("RATE_RENDER_PER_MIN", self.rate_render[0]), ("RATE_RENDER_PER_HOUR", self.rate_render[1]),
                          ("RATE_STRAIGHTEN_PER_MIN", self.rate_straighten[0]),
                          ("RATE_STRAIGHTEN_PER_HOUR", self.rate_straighten[1]),
                          ("RATE_PDF_PER_MIN", self.rate_pdf[0]), ("RATE_PDF_PER_HOUR", self.rate_pdf[1]),
                          ("USER_OPEN_JOBS", self.user_open_jobs), ("JOB_QUEUE_MAX", self.job_queue_max)):
            if not val > 0:
                raise ConfigError(f"{name} must be > 0")
