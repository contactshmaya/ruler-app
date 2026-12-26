"""Reason codes and user-facing messages (D-13, architecture §4).

Every refusal carries a reason code (the web app shows its own text for it from web/messages) plus, as a fallback,
the server's message in the caller's language from cloud/messages/{he,en}.json – never a hard-coded sentence.
"""
import json
from datetime import datetime, timedelta, tzinfo
from pathlib import Path

MSG_DIR = Path(__file__).resolve().parent / "messages"
LANGS = ("he", "en")
DEFAULT_LANG = "he"                         # Israel first (app-CLAUDE §6)
_MESSAGES = {lang: json.loads((MSG_DIR / f"{lang}.json").read_text(encoding="utf-8")) for lang in LANGS}

# reason -> HTTP status
STATUS = {
    "USER_DAILY": 429, "APP_DAILY": 429, "APP_MONTHLY": 429, "KILL": 429,
    "ENGINE_DOWN": 503, "PROVIDER_DOWN": 502, "AUTO_MAP_OFF": 503, "RENDER_OFF": 503,
    "TIMEOUT": 504, "JOB_FAILED": 500, "RENDER_QA_FAILED": 422,
    "ELEVATION_TOO_FEW": 422, "ELEVATION_FAILED": 422, "ELEVATION_FONT_MISSING": 503,
    "ELEVATION_MM_LOCKED": 403, "ELEVATION_MM_OFF": 501, "ELEVATION_TOO_MANY": 422, "ELEVATION_SCALE_REQUIRED": 422, "ELEVATION_SCALE_INVALID": 422,
    "AUTH_REQUIRED": 401, "AUTH_INVALID": 401, "AUTH_EXPIRED": 401,
    "NOT_INVITED": 403,                     # T-030: pilot = invite only (login fine, email not on the invite list)
    "UPLOAD_NOT_ALLOWED": 403,              # D-196: customer photo upload only for flagged accounts (until blur)
    "PROVIDER_CONSENT_REQUIRED": 403,       # T-039: automatic map without the carpenter's tap on the provider notice
    "BLUR_FAILED": 500,                     # T-039: the privacy blur failed, the photo was not sent ($0)
    "NOT_FOUND": 404,
    "PHOTO_TOO_SMALL": 422, "PHOTO_TOO_LARGE": 413, "PHOTO_TYPE": 415, "PHOTO_LIMIT": 409,
    "CONSENT_REQUIRED": 422, "REQUEST_ID_REUSED": 409, "REQUEST_ID_INVALID": 422,
    "MAP_INVALID": 422, "MAP_CONFLICT": 409, "OPENINGS_LOCKED": 403, "STRAIGHTEN_OFF": 501, "MAP_NOT_CHECKED": 409, "COLOR_INVALID": 422, "TZ_INVALID": 422,
    "REQUEST_INVALID": 422, "SERVER_ERROR": 500,
    # T-030 items 5 + 6 (request limits, cloud/limits.py)
    "REQUEST_TOO_LARGE": 413, "PHOTO_PIXELS": 413, "UPLOADS_BUSY": 429,
    "RATE_UPLOAD": 429, "RATE_RENDER": 429, "RATE_STRAIGHTEN": 429, "RATE_PDF": 429,
    "JOBS_BUSY": 429, "QUEUE_FULL": 503,
    # T-040: the business logo (cloud/business.py)
    "LOGO_TYPE": 415, "LOGO_TOO_LARGE": 413,
    # T-042 P1: the job's kitchen (cloud/kitchen.py)
    "KITCHEN_INVALID": 422, "KITCHEN_CONFLICT": 409, "KITCHEN_TOO_LARGE": 422,
    # T-047: feedback notes (cloud/feedback.py)
    "RATE_FEEDBACK": 429,
    # T-073: the maker-site simulator (cloud/sim.py)
    "SIM_OFF": 404, "SIM_CODE": 403, "SIM_CODE_LOCKED": 429, "SIM_CODE_PAUSED": 429, "SIM_PHOTOS_DAILY": 429, "SIM_RENDERS_DAILY": 429,
    "SIM_CAP": 429, "SIM_LEAD_INVALID": 422, "SIM_VISITOR_INVALID": 422, "SIM_CONSENT_REQUIRED": 403,
}
REASONS = tuple(STATUS)
# T-034: the daily limits' texts name the real reset time ({time} {zone}, on the account's clock: Israel time for every
# account in the Israel pilot, D-200); without a known reset time the text without a time is used - never a fixed 00:00.
# These two are the only message keys besides REASONS.
NO_TIME = {"USER_DAILY": "USER_DAILY_short", "APP_DAILY": "APP_DAILY_short"}


def clock_time(at: datetime, tz: tzinfo | None = None) -> tuple[str, str]:
    """A reset moment as ("06:30", "GMT+2") on `tz` (default: the moment's own zone). The server can't know the device's
    zone, so its texts always name the zone (the app's own texts name it only when it differs from the device's)."""
    local = at.astimezone(tz) if tz is not None else at
    off = int((local.utcoffset() or timedelta(0)).total_seconds() // 60)
    h, m = divmod(abs(off), 60)
    zone = "GMT" if off == 0 else f"GMT{'+' if off > 0 else '-'}{h}" + (f":{m:02d}" if m else "")
    return local.strftime("%H:%M"), zone


def pick_lang(accept_language: str | None, profile_lang: str | None = None) -> str:
    if profile_lang in LANGS:
        return profile_lang
    for part in (accept_language or "").split(","):
        code = part.split(";")[0].strip().lower()[:2]
        if code in LANGS:
            return code
        if code == "iw":
            return "he"
    return DEFAULT_LANG


def message(reason: str, lang: str, **params) -> str:
    text = _MESSAGES.get(lang, _MESSAGES[DEFAULT_LANG]).get(reason) or _MESSAGES[DEFAULT_LANG]["SERVER_ERROR"]
    try:
        return text.format(**params)
    except (KeyError, IndexError):
        return text


class ApiError(Exception):
    """A refusal with a reason code. `resets_at` = when it ends (aware datetime), where known."""

    def __init__(self, reason: str, resets_at: datetime | None = None, **params):
        assert reason in STATUS, reason
        super().__init__(reason)
        self.reason, self.resets_at, self.params = reason, resets_at, params

    @property
    def status(self) -> int:
        return STATUS[self.reason]

    def body(self, lang: str, now: datetime | None = None, tz: tzinfo | None = None) -> dict:
        """`tz`: the account's time zone (profile `tz`), the clock the daily limits' reset time is told on."""
        params = dict(self.params)
        key = self.reason
        if self.reason in NO_TIME:
            ready = self.resets_at is not None and (now is not None or self.reason != "USER_DAILY")
            if ready:
                params["time"], params["zone"] = clock_time(self.resets_at, tz)
            else:
                key = NO_TIME[self.reason]
        if self.resets_at is not None and now is not None and self.reason == "USER_DAILY":
            mins = max(0, int((self.resets_at - now).total_seconds() // 60))
            params.setdefault("hours", mins // 60)
            params.setdefault("minutes", mins % 60)
        out = {"reason": self.reason, "message": message(key, lang, **params),
               "resets_at": self.resets_at.isoformat() if self.resets_at else None}
        public = {k: v for k, v in self.params.items() if k in ("limit", "max", "current", "seconds", "attempts", "minutes")}
        if public:
            out["params"] = public
        return out
