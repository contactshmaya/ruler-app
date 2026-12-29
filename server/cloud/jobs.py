"""Background jobs (architecture §2a): the API answers with a job id at once; the app polls GET /api/v1/jobs/{id}.

- Request ids: a repeated (user, kind, request id) returns the first job (repo) and the first reservation (spend
  guard), so a double tap or a retry runs and is charged once.
- Timeouts: each engine step runs on a worker with a time limit (MAP_TIMEOUT_S, RENDER_TIMEOUT_S) → TIMEOUT.
- Retries: only $0 steps (storage reads / writes, the render) are retried, JOB_RETRIES times with back-off.
  A paid call is never retried (app-CLAUDE §5): its job fails with the exact reason and the reservation is settled.
- Fail closed on money: a paid call that timed out or crashed is settled as failed at its estimate (assume charged).
- Logs: job id, kind, status, reason, attempts, ms – never image bytes, maps, names or URLs.
"""
import functools
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

import cv2
import numpy as np

from engine.qa import BleedError, assert_no_bleed
from .visibility_report import worktop_from_info
from .visibility_report import submit_report as visibility_log
from .visibility_report import visibility_numbers

from .diag import describe
from .errors import ApiError
from .mapdoc import MapInvalid, validate_map
from .providers import (BlurFailed, ConsentMissing, MapProvider, NotConfigured, ProviderError, RenderEngine,
                        RenderTimeout, has_provider_consent, included_glass_painted)
from .repo import Job, Repo
from .storage import Storage
from .edge_step import EdgeStep
from .plinths import PlinthStep, carry_open_bay_answers
from .straighten import OffStraightener

log = logging.getLogger("ruler.engine.jobs")


def photo_path(project_id: str, photo_id: str) -> str:
    return f"{project_id}/{photo_id}/work.jpg"


def render_path(project_id: str, photo_id: str, job_id: str) -> str:
    return f"{project_id}/{photo_id}/render-{job_id}.jpg"


def decode(data: bytes) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise OSError("stored photo unreadable")
    return img


class JobFailed(Exception):
    def __init__(self, err: ApiError):
        super().__init__(err.reason)
        self.err = err


class JobRunner:
    def __init__(self, *, repo: Repo, storage: Storage, spend, map_provider: MapProvider,
                 render_engine: RenderEngine, settings, clock, sleep=time.sleep, straightener=None, plinth_step=None,
                 edge_step=None):
        self.repo, self.storage, self.spend = repo, storage, spend
        self.map_provider, self.render_engine, self.s = map_provider, render_engine, settings
        self.straightener = straightener or OffStraightener()          # T-023 "align fronts" (cloud/straighten.py)
        self.edge_step = edge_step or EdgeStep()                        # T-132 A: pack edge_refine (cloud/edge_step.py)
        self.plinth_step = plinth_step or PlinthStep()                  # T-085: pack plinth_rule (cloud/plinths.py)
        self.clock, self.sleep = clock, sleep
        self._jobs = ThreadPoolExecutor(max_workers=max(1, settings.job_workers), thread_name_prefix="job")
        self._work = ThreadPoolExecutor(max_workers=max(2, 2 * settings.job_workers), thread_name_prefix="engine")
        self._pending: set = set()
        self._open: dict[str, int] = {}                       # user id -> queued + running jobs (T-030 item 6)
        self._plock = threading.Lock()

    # -- plumbing
    def submit(self, job: Job) -> None:
        with self._plock:                    # counted first, so open_jobs never misses a job that is already queued
            self._open[job.user_id] = self._open.get(job.user_id, 0) + 1
        try:
            fut = self._jobs.submit(self._run, job.id, job.user_id)
        except BaseException:
            self._discard(None, job.user_id)
            raise
        with self._plock:
            self._pending.add(fut)
        fut.add_done_callback(lambda f, u=job.user_id: self._discard(f, u))

    def _discard(self, f, user_id=None):
        with self._plock:
            self._pending.discard(f)
            if user_id is not None:
                n = self._open.get(user_id, 0) - 1
                if n > 0:
                    self._open[user_id] = n
                else:
                    self._open.pop(user_id, None)

    def open_jobs(self, user_id: str | None = None) -> int:
        """T-030 item 6: queued + running jobs in this process (of one user, or all)."""
        with self._plock:
            return self._open.get(user_id, 0) if user_id is not None else sum(self._open.values())

    def drain(self, timeout: float = 30.0) -> None:
        """Wait until every submitted job finished (tests, shutdown)."""
        end = time.time() + timeout
        while time.time() < end:
            with self._plock:
                if not self._pending:
                    return
            time.sleep(0.01)
        raise TimeoutError("jobs still running")

    def shutdown(self) -> None:
        self._jobs.shutdown(wait=False, cancel_futures=True)
        self._work.shutdown(wait=False, cancel_futures=True)

    def _timed(self, fn, timeout_s, *args):
        fut = self._work.submit(fn, *args)
        try:
            return fut.result(timeout=timeout_s)
        except FutureTimeout:
            fut.cancel()
            raise JobFailed(ApiError("TIMEOUT", seconds=int(timeout_s)))

    def _retry(self, fn, *args):
        """$0 step with retries on OSError (storage / network)."""
        n = self.s.job_retries + 1
        for i in range(n):
            try:
                return fn(*args)
            except OSError:
                if i == n - 1:
                    raise JobFailed(ApiError("JOB_FAILED", attempts=n))
                self.sleep(0.5 * 2 ** i)

    def _settle(self, ledger_id, actual_usd, ok) -> None:
        """Settling is $0, so it is retried. If it still fails the row stays 'reserved' and the nightly expiry
        counts it at its estimate (fail closed); the job itself goes on (the map was paid for)."""
        n = self.s.job_retries + 1
        for i in range(n):
            try:
                self.spend.settle(ledger_id, actual_usd, ok, self.clock())
                return
            except Exception as e:                                   # noqa: BLE001
                if i == n - 1:
                    log.error("settle %s failed after %d tries: %s", ledger_id, n, type(e).__name__)
                    return
                self.sleep(0.5 * 2 ** i)

    # -- one job
    def _run(self, job_id: str, user_id: str) -> None:
        job = self.repo.get_job(user_id, job_id)
        if job is None or job.status not in ("queued",):
            return
        job.status, job.started_at, job.attempts = "running", self.clock(), job.attempts + 1
        self.repo.update_job(job)
        t0 = time.time()
        vis: list = []                                   # T-163: the render's report-only check, started after the save
        try:
            job.result = self._auto_map(job) if job.kind == "auto_map" else self._render(job, vis)
            job.status = "done"
        except JobFailed as e:
            job.status, job.error = "failed", _err(e.err)
        except Exception as e:                                       # noqa: BLE001 – never crash the worker
            # T-046: type + code location; for a RuntimeError of our own code also its message, paths scrubbed
            log.error("job %s kind=%s unexpected %s", job.id, job.kind, describe(e))
            job.status, job.error = "failed", _err(ApiError("SERVER_ERROR"))
        job.finished_at = self.clock()
        self.repo.update_job(job)
        log.info("job %s kind=%s status=%s reason=%s ms=%d", job.id, job.kind, job.status,
                 (job.error or {}).get("reason"), int(1000 * (time.time() - t0)))
        if job.status == "done" and vis:
            # T-159 r3 / T-163 (CTO condition 1): Ruler's on-screen visibility rule, REPORT ONLY, handed to the background
            # worker only AFTER the job's final save above, so that save can never overwrite the stored report. Its
            # numbers go into result.visibility alone (key-level write, Repo.set_job_result_key); nothing here can
            # change the job's status or the render the user got.
            try:
                visibility_log(job.id, *vis[0], on_done=functools.partial(self._save_visibility, job.user_id, job.id))
            except Exception as e:                                   # noqa: BLE001 - report only
                log.warning("job %s visibility report-only: not started (%s)", job.id, type(e).__name__)
        vis.clear()                                                  # the arrays are not kept on this thread

    def _save_visibility(self, user_id: str, job_id: str, summary, deadline: float | None = None) -> None:
        """T-163: store the report-only check's numbers as result.visibility (numbers only, D-236: the sim's runner
        writes to its own in-memory repo). Runs on the worker's store thread (r2), never on this runner's. Never
        raises; a failed, timed-out or late write changes nothing else of the job."""
        v = visibility_numbers(summary)
        if v is None:
            return
        try:
            ok = self.repo.set_job_result_key(user_id, job_id, "visibility", v, deadline=deadline)
        except Exception as e:                                       # noqa: BLE001 - report only
            log.warning("job %s visibility report-only: not stored (%s)", job_id, type(e).__name__)
            return
        if not ok:
            log.info("job %s visibility report-only: not stored (job changed or gone)", job_id)

    def _photo(self, job: Job):
        photo = self.repo.get_photo(job.user_id, job.photo_id)
        if photo is None:
            raise JobFailed(ApiError("NOT_FOUND"))
        data = self._retry(self.storage.get, "photos", job.user_id, photo_path(photo.project_id, photo.id))
        if data is None:
            raise JobFailed(ApiError("NOT_FOUND"))
        return photo, self._retry(decode, data)

    def _auto_map(self, job: Job) -> dict:
        est = float(job.params["est_usd"])
        if not has_provider_consent(job.params):        # T-039: the API refuses this first; a job without it never calls
            self._settle(job.ledger_id, 0.0, False)
            raise JobFailed(ApiError("PROVIDER_CONSENT_REQUIRED"))
        try:
            photo, img = self._photo(job)
        except JobFailed:
            self._settle(job.ledger_id, 0.0, False)       # nothing was called
            raise
        try:
            res = self._timed(self.map_provider.auto_map, self.s.map_timeout_s, img, dict(job.params))
        except JobFailed:                                                    # timeout: assume charged
            self._settle(job.ledger_id, est, False)
            raise
        except ConsentMissing:                                               # before any request: $0
            self._settle(job.ledger_id, 0.0, False)
            raise JobFailed(ApiError("PROVIDER_CONSENT_REQUIRED"))
        except BlurFailed:                                                   # before any request: $0, nothing sent
            self._settle(job.ledger_id, 0.0, False)
            raise JobFailed(ApiError("BLUR_FAILED"))
        except ProviderError as e:
            self._keep_trace(job, e.trace)
            self._settle(job.ledger_id, e.cost_usd, False)
            raise JobFailed(ApiError("PROVIDER_DOWN"))
        except NotConfigured:
            self._settle(job.ledger_id, 0.0, False)
            raise JobFailed(ApiError("AUTO_MAP_OFF"))
        except Exception:
            self._settle(job.ledger_id, est, False)
            raise
        info = res.info if isinstance(res.info, dict) else {}
        self._keep_trace(job, info.get("trace"))
        self._settle(job.ledger_id, res.cost_usd, True)
        try:
            doc = validate_map(res.map)
        except MapInvalid:
            raise JobFailed(ApiError("PROVIDER_DOWN"))
        doc, _einfo = self.edge_step.apply(doc, img)                    # T-132 A: $0, before the plinth step
        doc, pinfo = self.plinth_step.apply(doc, img)                   # T-085: $0, keeps the agent map on any problem
        if doc.get("open_bay_hints"):                                   # T-160: a re-run keeps the carpenter's answers
            prev = self._retry(self.repo.latest_map, job.user_id, photo.id)
            doc = carry_open_bay_answers(prev.map if prev else None, doc, max(img.shape[:2]))   # T-161: same bay only
        v = self._retry(self.repo.save_map, job.user_id, photo.id, "auto", doc, None)
        out = {"map_version": v.version, "fronts": len(doc["fronts"])}
        if pinfo["added"]:
            out["plinths_added"] = len(pinfo["added"])
        if info.get("finished") is False:          # T-094: a map the agent did not finish (deadline / turns)
            out["finished"] = False
            out["reason"] = info.get("reason") if info.get("reason") in ("deadline", "turns") else "unfinished"
        return out

    @staticmethod
    def _keep_trace(job: Job, trace) -> None:
        """T-094: the run's per-turn trace (ids, timings, token counts, tool names only) is kept on the job row as
        `params.agent_trace` (saved with the job, deleted with it; never in the API's job answer)."""
        if isinstance(trace, list) and trace:
            job.params = {**(job.params or {}), "agent_trace": trace}

    def _render_fn(self, job: Job):
        """T-141: the engine's render with the job's own style + handles (sim designs, D-301). A job without them (every
        job before T-141, the app's jobs, flat sim models) calls the engine exactly as before: slab, default handles."""
        look = {k: job.params[k] for k in ("style", "handles") if job.params.get(k)}
        return functools.partial(self.render_engine.render, **look) if look else self.render_engine.render

    def _render(self, job: Job, vis: list | None = None) -> dict:
        photo, img = self._photo(job)
        ver = job.params.get("map_version")
        mv = (self.repo.get_map(job.user_id, photo.id, ver) if ver else self.repo.latest_map(job.user_id, photo.id))
        if mv is None:
            raise JobFailed(ApiError("NOT_FOUND"))
        # T-024 (D-178): with the app's glass flag, glass the carpenter included is painted like a solid front
        doc = included_glass_painted(mv.map) if job.params.get("paint_included_glass") else mv.map
        n = self.s.job_retries + 1
        for i in range(n):
            try:
                out, mask, info = self._timed(self._render_fn(job), self.s.render_timeout_s, img, doc,
                                              job.params["color"])
                # hard refusal (app-CLAUDE §0); T-157 (rulebook a7): it returns the exterior bleed it measured in its
                # one pass, so the reported number is that measurement (0.0 whenever it returns), never a typed value
                bleed_pct = assert_no_bleed(img, out, mask)
                break
            except NotConfigured:
                raise JobFailed(ApiError("RENDER_OFF"))
            except RenderTimeout:                                            # the engine stopped its own render
                raise JobFailed(ApiError("TIMEOUT", seconds=int(self.s.render_timeout_s)))
            except BleedError:
                log.warning("job %s render refused: exterior bleed", job.id)
                raise JobFailed(ApiError("RENDER_QA_FAILED"))
            except OSError:
                if i == n - 1:
                    raise JobFailed(ApiError("JOB_FAILED", attempts=n))
                self.sleep(0.5 * 2 ** i)
        step1_out = out                                  # T-159: the image the bleed check passed (before step 2)
        straighten = job.params.get("mode") == "straighten"
        render_info = info if isinstance(info, dict) else {}
        info = {}
        if straighten:
            # T-023: after the step-1 bleed check (step 2 may change pixels outside the fronts, D-176). Not shown
            # (a guard or a hard QA check said no): the image is the step-1 image and the reason code goes back.
            # It gets the same map as step 1 (with included glass painted when the job asks, T-024).
            out, info = self._timed(self.straightener.straighten, self.s.render_timeout_s, img, doc, out)
        ok, buf = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not ok:
            raise JobFailed(ApiError("JOB_FAILED", attempts=1))
        self._retry(self.storage.put, "renders", job.user_id, render_path(photo.project_id, photo.id, job.id),
                    buf.tobytes())
        if self.repo.get_photo(job.user_id, photo.id) is None:
            # T-025: the photo (or its job) was deleted while this render ran: no file may outlive it
            self._retry(self.storage.delete, "renders", job.user_id, render_path(photo.project_id, photo.id, job.id))
            log.info("job %s render dropped: photo deleted meanwhile", job.id)
            raise JobFailed(ApiError("NOT_FOUND"))
        res = {"map_version": mv.version, "color": job.params["color"], "painted_px": int(mask.sum()), "bleed_pct": bleed_pct}
        wt = render_info.get("worktop_band")
        if isinstance(wt, dict) and (wt.get("trimmed") or wt.get("refused")):
            # T-144: every front the worktop band trimmed, with the trimmed height (the map's top line - and so the
            # quoted size - is still too high; T-145 reads this), and a flag where the guard refused (nothing changed)
            res["worktop_band"] = {"trimmed": wt.get("trimmed") or [],
                                   "refused": [{"id": r.get("id"), "why": r.get("why")} for r in wt.get("refused") or []]}
            if wt.get("refused"):
                res["flags"] = ["worktop_band_refused"]
        pcl = render_info.get("plinth_clip")
        if isinstance(pcl, dict) and (pcl.get("clipped") or pcl.get("refused")):
            # T-147: every front whose painted bottom stops at a measured plinth's top line (the map's bottom line - and
            # so the quoted size - is unchanged), and a flag where the guard refused (nothing changed)
            res["plinth_clip"] = {"clipped": pcl.get("clipped") or [],
                                  "refused": [{"id": r.get("id"), "why": r.get("why")} for r in pcl.get("refused") or []]}
            if pcl.get("refused"):
                res["flags"] = (res.get("flags") or []) + ["plinth_clip_refused"]
        if straighten:
            # D-176: step 2 may change pixels outside the fronts, so the 0.00 % bleed rule (and its number) is not
            # claimed for this image. The step-1 image it started from passed the bleed assert above.
            res.update({"bleed_pct": None, "step1_bleed_pct": bleed_pct, "mode": "straighten", "shown": bool(info.get("shown")),
                        "reason_code": info.get("reason_code"), **({"stub": True} if info.get("stub") else {})})
        # T-159 r3 (CTO decisions b + r3): Ruler's on-screen visibility rule, REPORT ONLY, on the step-1 arrays the bleed
        # refusal passed. T-163: only collected here; _run hands it to the background worker after the job's final
        # save: the job does not wait for it; at most one check at a time, dropped when busy; never refuses, never
        # changes the result the user got.
        if vis is not None:
            vis.append((img, doc, step1_out, mask, worktop_from_info(render_info)))   # T-162: its own band
        return res


def _err(e: ApiError) -> dict:
    return {"reason": e.reason, "params": e.params, "resets_at": e.resets_at.isoformat() if e.resets_at else None}
