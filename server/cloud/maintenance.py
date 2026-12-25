"""In-process maintenance (T-033, T-030 item 7): no outside cron is needed.

Started with the engine (api.py lifespan) when MAINTENANCE_INTERVAL_S > 0 (default 900 s; 0 = off, the default for
RULER_ENV=test; production refuses 0). One background thread; every tick runs, in this order:
  1. lost jobs  – jobs left `queued` / `running` by a restart or crash (see below);
  2. expire     – spend-guard reservations still open after an hour (engine died mid-call) → failed at their estimate
                  (`engine_expire_stale`, fail closed; was only a SQL comment before);
  3. retention  – the daily photo-retention run (cloud/retention.py, D-17). Idempotent, so running it every tick is
                  safe and cheap (two indexed reads when nothing is due).
One run at a time (a non-blocking lock: a tick that finds a run still going is skipped). Each step has its own
try/except, so one failing step never stops the others. Logs carry ids and counts only.

Lost jobs (choice, T-033): jobs live in this process's executor, so a restart (deploy, crash, OOM) drops them and
their rows stay `queued` / `running` for ever. A job is taken as lost only when BOTH hold:
  - it was made before this process started (this process never touches its own jobs), and
  - nothing has happened on it for `stale_after_s` = max(map, render timeout) × (JOB_RETRIES + 2) + 300 s, longer than
    any live engine can still be working on it (every step has a time limit). So during a deploy overlap the old
    instance's live jobs are left alone.
What happens to a lost job:
  - render / straighten ($0): queued again on this engine (status back to `queued`, same job id, same request id), as
    long as it has tries left (attempts < JOB_RETRIES + 1); otherwise failed (JOB_FAILED). The app keeps polling the
    same job id and gets its image. Requeues go through `runner.submit`, so they count in `open_jobs`, and they respect
    the T-030 queue caps (USER_OPEN_JOBS, JOB_QUEUE_MAX): while a cap is reached the job is left as it is and taken
    on a later tick (deferred, nothing changed on it).
  - automatic map (paid): FAILED with ENGINE_DOWN, never re-run (app-CLAUDE §5: a paid call is never retried; a run
    from a stale reservation could also outlive step 2 and go unrecorded). Its reservation is settled as failed:
    `running` at its estimate (the call may have been made: assume charged), `queued` at $0 (no call was made, so
    the map does not count against the user's day). The user can ask again with a new request id.
"""
import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from . import retention
from .retention import PurgeReport
from .errors import ApiError

log = logging.getLogger("ruler.engine.maintenance")

EXPIRE_AFTER = timedelta(hours=1)          # open reservations older than this are failed at their estimate


@dataclass
class MaintenanceReport:
    requeued: list[str] = field(default_factory=list)        # job ids
    failed: list[str] = field(default_factory=list)          # job ids
    deferred: list[str] = field(default_factory=list)        # lost renders left for a later tick (queue cap reached)
    expired: int | None = None                               # reservations failed by step 2 (None = step failed / n/a)
    retention: PurgeReport | None = None
    errors: list[str] = field(default_factory=list)          # step names that failed this tick


class Maintenance:
    def __init__(self, *, repo, storage, spend, runner, settings, clock, started_at: datetime | None = None):
        self.repo, self.storage, self.spend, self.runner, self.s, self.clock = repo, storage, spend, runner, settings, clock
        self.started_at = started_at or clock()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._requeued: set[str] = set()       # lost jobs this process took over (never taken twice)

    def _queue_full(self, user_id: str) -> bool:
        """T-030 item 6 caps (as api.check_queue): a requeued render waits while the user or the engine is full."""
        open_jobs = getattr(self.runner, "open_jobs", None)
        if open_jobs is None:
            return False
        return (open_jobs(user_id) >= self.s.user_open_jobs) or (open_jobs() >= self.s.job_queue_max)

    @property
    def stale_after_s(self) -> float:
        return max(self.s.map_timeout_s, self.s.render_timeout_s) * (self.s.job_retries + 2) + 300.0

    def is_lost(self, job, now: datetime) -> bool:
        """The lost-job rule (module doc): made before this process started AND quiet for stale_after_s. T-102 uses
        the same rule as the timeout after which an open job no longer blocks a new one for its photo."""
        if job.status not in ("queued", "running") or job.id in self._requeued:
            return False
        last = job.started_at or job.created_at
        if job.created_at is None or last is None or job.created_at >= self.started_at:
            return False
        return last < now - timedelta(seconds=self.stale_after_s)

    # -- one tick
    def run_once(self) -> MaintenanceReport | None:
        """One maintenance run. None = another run is still going (skipped)."""
        if not self._lock.acquire(blocking=False):
            log.info("maintenance: previous run still going, tick skipped")
            return None
        try:
            rep = MaintenanceReport()
            now = self.clock()
            try:
                self.recover_jobs(now, rep)
            except Exception as e:                                   # noqa: BLE001 – type only in the log
                rep.errors.append("jobs")
                log.error("maintenance: lost-job check failed: %s", type(e).__name__)
            expire = getattr(self.spend, "expire_stale", None)
            if expire is not None:
                try:
                    rep.expired = int(expire(now, EXPIRE_AFTER) or 0)
                except Exception as e:                               # noqa: BLE001
                    rep.errors.append("expire")
                    log.error("maintenance: expire stale reservations failed: %s", type(e).__name__)
            try:
                rep.retention = retention.run(self.repo, self.storage, now)
                if rep.retention.failed:
                    rep.errors.append("retention")
            except Exception as e:                                   # noqa: BLE001
                rep.errors.append("retention")
                log.error("maintenance: retention run failed: %s", type(e).__name__)
            log.info("maintenance: %d jobs requeued, %d deferred (queue full), %d jobs failed, %s reservations "
                     "expired, errors=%s", len(rep.requeued), len(rep.deferred), len(rep.failed), rep.expired,
                     ",".join(rep.errors) or "none")
            return rep
        finally:
            self._lock.release()

    def recover_jobs(self, now: datetime, rep: MaintenanceReport) -> None:
        tries = self.s.job_retries + 1
        for job in self.repo.open_jobs_created_before(self.started_at):
            if job.id in self._requeued:
                continue                                            # this process runs it now
            if not self.is_lost(job, now):
                continue                                            # may still be alive on another (old) instance
            was = job.status
            if job.kind != "auto_map" and job.attempts < tries:
                if self._queue_full(job.user_id):
                    rep.deferred.append(job.id)                     # left as it is; a later tick takes it
                    continue
                job.status, job.started_at, job.error = "queued", None, None
                self.repo.update_job(job)
                self._requeued.add(job.id)
                self.runner.submit(job)
                rep.requeued.append(job.id)
                log.info("maintenance: lost job %s kind=%s was=%s requeued (attempts=%d)", job.id, job.kind, was,
                         job.attempts)
                continue
            err = ApiError("ENGINE_DOWN") if job.kind == "auto_map" else ApiError("JOB_FAILED", attempts=job.attempts)
            job.status, job.finished_at = "failed", now
            job.error = {"reason": err.reason, "params": err.params, "resets_at": None}
            self.repo.update_job(job)
            if job.kind == "auto_map" and job.ledger_id:
                est = float((job.params or {}).get("est_usd") or 0.0)
                try:                                                # queued: no call was made; running: assume charged
                    self.spend.settle(job.ledger_id, est if was == "running" else 0.0, False, now)
                except Exception as e:                              # noqa: BLE001 – step 2 fails it at its estimate
                    log.error("maintenance: settle of lost job %s failed: %s", job.id, type(e).__name__)
            rep.failed.append(job.id)
            log.info("maintenance: lost job %s kind=%s was=%s failed reason=%s", job.id, job.kind, was, err.reason)

    # -- the background thread
    def start(self) -> bool:
        interval = float(self.s.maintenance_interval_s or 0)
        if interval <= 0 or self._thread is not None:
            return False
        self._stop.clear()

        def loop():
            while not self._stop.is_set():
                try:
                    self.run_once()
                except Exception as e:                              # noqa: BLE001 – never kill the thread
                    log.error("maintenance: tick failed: %s", type(e).__name__)
                self._stop.wait(interval)

        self._thread = threading.Thread(target=loop, name="maintenance", daemon=True)
        self._thread.start()
        log.info("maintenance: started, every %d s", int(interval))
        return True

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        t, self._thread = self._thread, None
        if t is not None:
            t.join(timeout)
