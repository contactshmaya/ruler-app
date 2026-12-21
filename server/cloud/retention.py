"""Photo retention (D-17, D-181 item 3, T-025): the ONE place for the retention numbers and the daily purge.

The two numbers (the owner may change them – here only):
  PHOTO_RETENTION_DAYS   – photos and renders of a CLOSED job without the training tick are deleted this many days
                           after the job's `closed_at` (D-17).
  INACTIVE_CLOSE_MONTHS  – an open job with no activity for this many months counts as closed, with
                           closed_at = last activity + this many months (CTO 2026-12-19), so the purge always fires.

What the purge deletes: for every photo the job had when it was closed (photo created_at <= closed_at), its work
image, its renders and its training copy (a job without the tick has none; one left behind by mistake goes too). The
job, its photo rows (sizes), maps and job records stay, so the job, its quote and its elevation (map only) still open;
the job is marked `photos_purged_at`. Jobs WITH the training tick keep their photos. Open jobs are kept.

Race with new work (QA M1, T-025 r2): new work opens a job again at any moment, also while this run is on it. So
  - each job is read again just before its files go: no longer closed with the same closed_at → skipped;
  - only photos from before the close are deleted (a photo uploaded meanwhile has a new id and a later created_at);
  - the purged mark is a CONDITIONAL write (still closed with the same closed_at, not yet marked): a job opened again
    during the run is never marked, so its next close makes it a candidate again;
  - the API's reopen clears a mark that slipped in between its read and its write (cloud/api.py reopen_on_work).
Files without a photo row (none are made by the engine; see the upload / delete-job overlap note in api.py) are not
the purge's: they are left to a later orphan sweep.

Idempotent: a purged job is never picked again (`photos_purged_at` set), an auto-closed job is closed once. Logs carry
ids and counts only. Run by the engine's maintenance thread (cloud/maintenance.py, T-033); by hand or as a dry run:
`server/scripts/retention_purge.py`.
"""
import calendar
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .storage import Storage
from .training import delete_copy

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
    skipped: list[str] = field(default_factory=list)       # opened again / changed during the run: not marked


def _due(pr, cutoff: datetime) -> bool:
    return (pr is not None and not pr.training_consent and pr.closed_at is not None and pr.closed_at <= cutoff
            and pr.photos_purged_at is None)


def purge_job(repo, storage: Storage, pr, now: datetime) -> int | None:
    """Delete one closed job's photos (those from before its close) and mark it, both only while it is still closed
    with the same closed_at. Returns the number of objects deleted, or None when the job was skipped (opened again,
    ticked, or marked by someone else meanwhile)."""
    cutoff = now - timedelta(days=PHOTO_RETENTION_DAYS)
    cur = repo.get_project(pr.user_id, pr.id)                # read again just before the files go
    if not _due(cur, cutoff) or cur.closed_at != pr.closed_at:
        return None
    n = 0
    for ph in repo.list_photos(pr.user_id, pr.id):
        if ph.created_at > cur.closed_at:                    # new work after the close: never the purge's
            continue
        prefix = f"{pr.id}/{ph.id}"                          # cloud/jobs.py photo_path / render_path folders
        n += storage.delete_prefix("photos", pr.user_id, prefix) + storage.delete_prefix("renders", pr.user_id, prefix)
        n += delete_copy(storage, pr.user_id, pr.id, ph.id)
    if not repo.mark_photos_purged(pr.user_id, pr.id, now, closed_at=cur.closed_at):
        # opened again (or changed) while its files went: not marked, so its next close purges again
        log.info("retention project %s opened again during its purge: not marked, %d objects", pr.id, n)
        return None
    return n


def run(repo, storage: Storage, now: datetime, *, dry_run: bool = False) -> PurgeReport:
    """1. Close open jobs inactive for INACTIVE_CLOSE_MONTHS (closed_at = last activity + that).
    2. Delete the photos / renders / training objects of closed, un-ticked, not yet purged jobs whose closed_at is at
    least PHOTO_RETENTION_DAYS ago, then mark them purged (objects first: a failure leaves the job to the next run).
    Dry run: nothing is written; the report lists what the real run would do, including jobs it would close by
    inactivity AND purge in the same run (QA L1)."""
    rep = PurgeReport()
    cutoff = now - timedelta(days=PHOTO_RETENTION_DAYS)
    would_purge = []                                         # dry run: jobs closed by step 1 that step 2 would purge
    for pr in repo.open_projects_created_before(add_months(now, -INACTIVE_CLOSE_MONTHS)):
        last = repo.last_activity(pr.user_id, pr.id) or pr.created_at
        when = inactive_closed_at(last)
        if when <= now:
            if not dry_run:
                repo.set_closed(pr.user_id, pr.id, when, only_if_open=True)
            elif not pr.training_consent and when <= cutoff:
                would_purge.append(pr.id)
            rep.auto_closed.append(pr.id)
    for pr in repo.purge_candidates(cutoff):
        if not _due(pr, cutoff):
            continue                                         # belt and braces: the query already excludes these
        if dry_run:
            rep.purged.append(pr.id)
            continue
        try:
            n = purge_job(repo, storage, pr, now)
        except Exception as e:                               # noqa: BLE001 – ids and the error type only
            log.error("retention project %s purge failed: %s", pr.id, type(e).__name__)
            rep.failed.append(pr.id)
            continue
        if n is None:
            rep.skipped.append(pr.id)
            continue
        rep.objects += n
        rep.purged.append(pr.id)
        log.info("retention project %s photos purged, %d objects", pr.id, n)
    rep.purged += [p for p in would_purge if p not in rep.purged]
    log.info("retention run: %d auto-closed, %d purged, %d objects, %d failed%s", len(rep.auto_closed),
             len(rep.purged), rep.objects, len(rep.failed), " (dry run)" if dry_run else "")
    return rep
