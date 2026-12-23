"""T-047 (D-101): feedback notes from any screen of the app reach us (table feedback, migration 20261223000002).

Route (added by `add_routes`, so api.py only gains a line):
  POST /api/v1/feedback   one note: screen id, text, the note's own time and its device id (`client_id`); the job
                          (project), photo or background-job id it was written on where there is one.
Idempotent on `client_id`: the app keeps a note in its device outbox until the server says OK and sends it again
after a failure, so the same client_id from the same user is the same note (200, duplicate true, stored once).
Checks and clamps (the app is not trusted): control characters except tab / new line removed, text trimmed, empty → REQUEST_INVALID, over MAX_TEXT characters cut;
screen cut to MAX_SCREEN; the note's time clamped to [now - MAX_AGE_DAYS, now] (missing / unreadable → now); ids
must be UUIDs (anything else is dropped, never stored). `ref` (the id an older app version kept as "kitchen": a photo
id or a job id, not said which) is looked up among the caller's own photos and jobs; not found → dropped.
Never a photo, never a map: a note that carries a map or image data has it dropped here (only the fields below are
read). Rate-limited per user (RATE_FEEDBACK, limits.py). Logs: ids only, never the text. $0, no outside call.
"""
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .errors import ApiError
from .repo import Feedback, Profile, new_id, now_utc

log = logging.getLogger("ruler.feedback")

MAX_TEXT = 5000            # characters, as the table's check and the app's text box
MAX_SCREEN = 64
MAX_APP_VERSION = 32
MAX_AGE_DAYS = 400         # a note can wait in a device outbox for a long time; older times are clamped to this
CLIENT_ID = r"^[A-Za-z0-9_.:-]{1,64}$"
# T-047 r2: C0 controls (U+0000..U+001F) and DEL, except tab and new line, are removed from the note's text (a CR LF
# line end becomes LF); the same rule as the app (web/src/core/feedback.ts cleanText)
CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _uuid_or_none(v) -> str | None:
    if v is None or v == "":
        return None
    try:
        return str(uuid.UUID(str(v)))
    except (ValueError, AttributeError, TypeError):
        return None


class FeedbackIn(BaseModel):
    # extra="ignore": an older app sends `kitchen` / `base` and the local editor may attach more; nothing else is read,
    # so a map or image data a note might carry is dropped, never stored
    model_config = ConfigDict(extra="ignore")
    client_id: str = Field(pattern=CLIENT_ID, description="the note's id made on the device; a re-send with the same "
                                                          "id is the same note (stored once)")
    screen: str = Field(min_length=1, max_length=4096, description=f"screen id (cut to {MAX_SCREEN} characters)")
    text: str = Field(min_length=1, max_length=4 * MAX_TEXT, description=f"the note (trimmed; cut to {MAX_TEXT} "
                                                                       f"characters); never logged")
    t: str | None = Field(None, max_length=64, description="the note's own time on the device (ISO); clamped to the "
                                                         f"last {MAX_AGE_DAYS} days, never later than now")
    project_id: str | None = Field(None, max_length=64, description="the job the note was written on (UUID)")
    photo_id: str | None = Field(None, max_length=64, description="the photo the note was written on (UUID)")
    job_id: str | None = Field(None, max_length=64, description="a background job id (UUID)")
    ref: str | None = Field(None, max_length=64, description="an older app's attached id (a photo or a job, not "
                                                           "said which): kept only if it is one of the caller's own")
    app_version: str | None = Field(None, max_length=256, description=f"the app's version (cut to {MAX_APP_VERSION})")

    @field_validator("text")
    @classmethod
    def _text(cls, v: str) -> str:
        v = CONTROLS.sub("", v).strip()          # T-047 r2: U+0000 etc. out (Postgres text can't hold U+0000)
        if not v:
            raise ValueError("empty note")
        return v[:MAX_TEXT].rstrip() or v[:MAX_TEXT]


class FeedbackOut(BaseModel):
    id: str = Field(description="the stored note's id")
    client_id: str
    received_at: str
    duplicate: bool = Field(description="true = this note was already stored (a re-send); nothing new was stored")


def clamp_time(t: str | None, now: datetime) -> datetime:
    """The note's own time, clamped to [now - MAX_AGE_DAYS, now]; missing or unreadable = now."""
    if not t:
        return now
    try:
        d = datetime.fromisoformat(t.strip().replace("Z", "+00:00"))
    except ValueError:
        return now
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return min(max(d, now - timedelta(days=MAX_AGE_DAYS)), now)


def _clean_label(v: str | None, n: int) -> str | None:
    if v is None:
        return None
    v = re.sub(r"[\x00-\x1f\x7f]", "", v).strip()[:n]
    return v or None


def add_routes(app, *, repo, current_user, errors, rate, clock=now_utc):
    """`rate`: the API's per-user rate-limit dependency factory (api.py `rate`)."""

    def resolve_ref(p: Profile, ref: str | None) -> tuple[str | None, str | None]:
        """(project_id, photo_id) for an older app's `ref`: own photo → its job too; own job → that job; else none."""
        rid = _uuid_or_none(ref)
        if rid is None:
            return None, None
        ph = repo.get_photo(p.user_id, rid)
        if ph is not None:
            return ph.project_id, ph.id
        pr = repo.get_project(p.user_id, rid)
        return (pr.id, None) if pr is not None else (None, None)

    @app.post("/api/v1/feedback", response_model=FeedbackOut, responses=errors, tags=["feedback"],
              dependencies=[Depends(rate("feedback"))],
              summary="T-047: a feedback note from any screen (never a photo); a re-sent client_id is stored once")
    def post_feedback(body: FeedbackIn, p: Profile = Depends(current_user)):
        now = clock()
        project_id, photo_id = _uuid_or_none(body.project_id), _uuid_or_none(body.photo_id)
        if body.ref and not (project_id or photo_id):
            project_id, photo_id = resolve_ref(p, body.ref)
        fb = Feedback(id=new_id(), user_id=p.user_id, client_id=body.client_id,
                      screen=_clean_label(body.screen, MAX_SCREEN) or "unknown", text=body.text,
                      project_id=project_id, photo_id=photo_id, job_id=_uuid_or_none(body.job_id),
                      app_version=_clean_label(body.app_version, MAX_APP_VERSION), created_at=clamp_time(body.t, now))
        stored, created = repo.add_feedback(fb)
        log.info("feedback %s id=%s user=%s client=%s project=%s photo=%s", "stored" if created else "repeat",
                 stored.id, p.user_id, body.client_id, project_id, photo_id)
        received = stored.received_at or now
        return FeedbackOut(id=stored.id, client_id=stored.client_id, received_at=received.isoformat(),
                           duplicate=not created)
