"""Reason codes and user-facing messages (D-13, architecture §4).

Every refusal carries a reason code (the web app shows its own text for it from web/messages) plus, as a fallback,
the server's message in the caller's language from cloud/messages/{he,en}.json – never a hard-coded sentence.
"""
import json
from datetime import datetime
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
    "NOT_FOUND": 404,
    "PHOTO_TOO_SMALL": 422, "PHOTO_TOO_LARGE": 413, "PHOTO_TYPE": 415, "PHOTO_LIMIT": 409,
    "CONSENT_REQUIRED": 422, "REQUEST_ID_REUSED": 409, "REQUEST_ID_INVALID": 422,
    "MAP_INVALID": 422, "MAP_CONFLICT": 409, "OPENINGS_LOCKED": 403, "STRAIGHTEN_OFF": 501, "MAP_NOT_CHECKED": 409, "COLOR_INVALID": 422, "TZ_INVALID": 422,
    "REQUEST_INVALID": 422, "SERVER_ERROR": 500,
    # T-030 items 5 + 6 (request limits, cloud/limits.py)
    "REQUEST_TOO_LARGE": 413, "PHOTO_PIXELS": 413, "UPLOADS_BUSY": 429,
    "RATE_UPLOAD": 429, "RATE_RENDER": 429, "RATE_STRAIGHTEN": 429, "RATE_PDF": 429,
    "JOBS_BUSY": 429, "QUEUE_FULL": 503,
}
REASONS = tuple(STATUS)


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

    def body(self, lang: str, now: datetime | None = None) -> dict:
        params = dict(self.params)
        if self.resets_at is not None and now is not None and self.reason == "USER_DAILY":
            mins = max(0, int((self.resets_at - now).total_seconds() // 60))
            params.setdefault("hours", mins // 60)
            params.setdefault("minutes", mins % 60)
        out = {"reason": self.reason, "message": message(self.reason, lang, **params),
               "resets_at": self.resets_at.isoformat() if self.resets_at else None}
        public = {k: v for k, v in self.params.items() if k in ("limit", "max", "current", "seconds", "attempts", "minutes")}
        if public:
            out["params"] = public
        return out
