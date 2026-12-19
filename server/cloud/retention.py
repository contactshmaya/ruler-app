"""Photo retention (D-17, D-181 item 3, T-025): the ONE place for the retention numbers and the daily purge.

The two numbers (the owner may change them – here only):
  PHOTO_RETENTION_DAYS   – photos and renders of a CLOSED job without the training tick are deleted this many days
                           after the job's `closed_at` (D-17).
  INACTIVE_CLOSE_MONTHS  – an open job with no activity for this many months counts as closed, with
                           closed_at = last activity + this many months (CTO 2026-12-19), so the purge always fires.

What the purge deletes: every object of the job in the `photos`, `renders` and `training` buckets (a job without the
tick has no training copy; one left behind by mistake goes too). The job, its photo rows (sizes), maps and job
records stay, so the job, its quote and its elevation (map only) still open; the job is marked `photos_purged_at`.
Jobs WITH the training tick keep their photos. Open jobs are kept.

Idempotent: a purged job is never picked again (`photos_purged_at` set), an auto-closed job is closed once. Logs carry
ids and counts only. Run daily: `server/scripts/retention_purge.py` (see its docstring for the schedule proposal).
"""
import calendar
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .storage import Storage

PHOTO_RETENTION_DAYS = 90
INACTIVE_CLOSE_MONTHS = 6

log = logging.getLogger("ruler.engine.retention")


def add_months(d: datetime, months: int) -> datetime:
    """Calendar months; the day is clipped to the month's length (31 Aug + 6 months = 28/29 Feb)."""
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))


def inactive_closed_at(last_activity: datetime) -> datetime:
    return add_months(last_activity, INACTIVE_CLOSE_MONTHS)


def photos_delete_at(closed_at: datetime | None, training_consent: bool, purged_at: datetime | None) -> datetime | None:
    """When the purge will delete this job's photos; None = not planned (open, ticked, or already done)."""
    if closed_at is None or training_consent or purged_at is not None:
        return None
    return closed_at + timedelta(days=PHOTO_RETENTION_DAYS)


@dataclass
class PurgeReport:
    auto_closed: list[str] = field(default_factory=list)   # project ids
    purged: list[str] = field(default_factory=list)        # project ids
    objects: int = 0
    failed: list[str] = field(default_factory=list)        # project ids whose delete failed (tried again next run)


def run(repo, storage: Storage, now: datetime, *, dry_run: bool = False) -> PurgeReport:
    """1. Close open jobs inactive for INACTIVE_CLOSE_MONTHS (closed_at = last activity + that).
    2. Delete the photos / renders / training objects of closed, un-ticked, not yet purged jobs whose closed_at is at
    least PHOTO_RETENTION_DAYS ago, then mark them purged (objects first: a failure leaves the job to the next run)."""
    rep = PurgeReport()
    for pr in repo.open_projects_created_before(add_months(now, -INACTIVE_CLOSE_MONTHS)):
        last = repo.last_activity(pr.user_id, pr.id) or pr.created_at
        when = inactive_closed_at(last)
        if when <= now:
            if not dry_run:
                repo.set_closed(pr.user_id, pr.id, when, only_if_open=True)
            rep.auto_closed.append(pr.id)
    for pr in repo.purge_candidates(now - timedelta(days=PHOTO_RETENTION_DAYS)):
        if pr.training_consent or pr.closed_at is None or pr.photos_purged_at is not None:
            continue                                         # belt and braces: the query already excludes these
        if dry_run:
            rep.purged.append(pr.id)
            continue
        try:
            n = sum(storage.delete_prefix(b, pr.user_id, pr.id) for b in ("photos", "renders", "training"))
            repo.mark_photos_purged(pr.user_id, pr.id, now)
        except Exception as e:                               # noqa: BLE001 – ids and the error type only
            log.error("retention project %s purge failed: %s", pr.id, type(e).__name__)
            rep.failed.append(pr.id)
            continue
        rep.objects += n
        rep.purged.append(pr.id)
        log.info("retention project %s photos purged, %d objects", pr.id, n)
    log.info("retention run: %d auto-closed, %d purged, %d objects, %d failed%s", len(rep.auto_closed),
             len(rep.purged), rep.objects, len(rep.failed), " (dry run)" if dry_run else "")
    return rep
