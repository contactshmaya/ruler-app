"""T-159 step 1 (rulebook mismatch a1): the on-screen visibility rule measured on the app's renders - REPORT ONLY.

`engine/visibility_qa.visibility_qa` is Ruler's rule, copied unchanged (thresholds included). This module only builds
its inputs from what the app's render path already has. Since r2 / r3 the render job hands each render to
`submit_report` (a background worker, after the result is built), which only logs ids and numbers: it never refuses or
changes a result; the only refusal stays engine/qa.assert_no_bleed. Whether a failing render is refused is the owner's
call.

Inputs, as Ruler's own callers pass them (Ruler tests/run_regression.py: visibility_qa(img, out, mask, fronts, occ,
handles)):
- orig / out: the photo and the final render array (the one assert_no_bleed checks), same size.
- paint_mask: the render's returned mask (YuvalRenderEngine.render: the engine's paint mask after the D-47, D-115,
  occluder, hidden, seam-gap and worktop cuts) - the pixels the render painted.
- fronts: (id, mask) of every front the render paints, from the same map the render used: `clip_plinths` (T-147) on
  the map, then `engine_map`, then the vendor's own `geom.load` quads (the quads YuvalRenderEngine._areas paints;
  type "front" only, as there - side panels are fronts there; plinths, strips and undersides are not fronts). Mask =
  every pixel the quad touches (same raster as _areas).
- occ: what stands in front of a front and is never painted - the standing occluders the render keeps
  (`standing_occluders`) and the hidden part of a front behind another (`hidden_mask`, I8).
- handles: none. The app's engine removes and redraws the handles, so their pixels are painted too (the same choice as
  the visibility check in Ruler/output/yuval_08/2026-12-02/agent/visqa.py for this engine).

T-162 (D-313, owner 2026-12-29): the worktop strip is left out. On each front the T-144 worktop band step trimmed (the
render's own `worktop_band.trimmed` list), the band's own pixels - the very mask the render kept as photo, handed over
in the render info as `worktop_band_mask`, never recomputed here - are taken out of that front's mask before the rule
runs; every other front, and every pixel outside the band, is measured exactly as before. No band in the info (an old
job, no worktop step, a stand-in engine): nothing is left out (stricter, never wider). An app-side input change only: the copied rule and its numbers (98 %, 1.0 pt,
2.0 pt, 4 pt2, 100 pt) are unchanged.
"""
import json
import logging
import os
import sys
import tempfile
import threading
import time

import cv2
import numpy as np

from engine.visibility_qa import VISIBILITY_DEFAULTS, visibility_qa
from .providers import (_raster, _yuval_engine, clip_plinths, engine_map, hidden_mask, standing_occluders)


def qa_fronts(image_bgr, map_doc):
    """[(front id, bool mask)] of the fronts the render paints, and their quads (photo pixels)."""
    shape = image_bgr.shape
    doc, _ = clip_plinths(image_bgr, map_doc)
    _yuval_engine()
    from geom import load                              # noqa: E402 - our copy (vendor/yuval/agent)
    with tempfile.TemporaryDirectory(prefix="visqa_", ignore_cleanup_errors=True) as tmp:
        mp = os.path.join(tmp, "map_final.json")
        with open(mp, "w", encoding="utf-8") as fh:
            json.dump(engine_map(doc), fh)
        spec = load(mp)
    fronts, quads = [], []
    for f in spec["fronts"]:
        if f.get("type", "front") != "front" or f.get("quad") is None:
            continue
        q = np.asarray(f["quad"], float)
        m = _touched(shape, q)
        quads.append(q)
        if m.any():
            fronts.append((str(f.get("id")), m))
    return fronts, quads, doc


def _touched(shape, q, s=4):
    """Every pixel the quad touches: the same pixels as providers._raster(shape, [q], 4) folded 4 x 4 (as _areas), drawn
    only inside the quad's box (a whole-pixel shift does not change fillPoly's raster; T-159 cost: ~10x faster)."""
    H, W = shape[:2]
    p = np.round(np.asarray(q, float) * s).astype(np.int64)
    if not len(p):
        return np.zeros((H, W), bool)
    x0, y0 = max(0, int(p[:, 0].min()) // s - 1), max(0, int(p[:, 1].min()) // s - 1)
    x1, y1 = min(W, int(p[:, 0].max()) // s + 2), min(H, int(p[:, 1].max()) // s + 2)
    out = np.zeros((H, W), bool)
    if x1 <= x0 or y1 <= y0:
        return out
    m = np.zeros(((y1 - y0) * s, (x1 - x0) * s), np.uint8)
    cv2.fillPoly(m, [(p - np.array([x0 * s, y0 * s])).astype(np.int32)], 1)
    out[y0:y1, x0:x1] = m.reshape(y1 - y0, s, x1 - x0, s).any(axis=(1, 3))
    return out


def qa_occluders(shape, map_doc, quads):
    occ = np.zeros(shape[:2], bool)
    st = standing_occluders(shape, map_doc.get("occluders"), quads)
    if st is not None:
        occ |= st
    hid = hidden_mask(map_doc, shape)
    if hid is not None:
        occ |= hid
    return occ


def worktop_from_info(info):
    """T-162 (D-313): (band mask or None, ids of the fronts the T-144 step trimmed) from the render's info - the mask the
    render itself kept as photo (`worktop_band_mask`) and its report's `trimmed` list. (None, set()) when either is
    missing or not usable: then nothing is left out (stricter, never wider)."""
    if not isinstance(info, dict):
        return None, set()
    keep, rep = info.get("worktop_band_mask"), info.get("worktop_band")
    ids = {str(t.get("id")) for t in ((rep or {}).get("trimmed") or []) if isinstance(t, dict)} \
        if isinstance(rep, dict) else set()
    if not isinstance(keep, np.ndarray) or keep.dtype != bool or keep.ndim != 2 or not ids:
        return None, set()
    return keep, ids


def leave_out_strip(fronts, keep, ids):
    """T-162 (D-313): each trimmed front's mask without the band's pixels; every other front untouched (same object).
    Returns (fronts, {front id: band px left out})."""
    if keep is None or not ids:
        return fronts, {}
    res, left = [], {}
    for fid, m in fronts:
        if fid in ids:
            cut = m & keep
            if cut.any():
                left[fid] = int(cut.sum())
                m = m & ~cut
        res.append((fid, m))
    return res, left


def measure(image_bgr, map_doc, out, mask, cfg=None, worktop=(None, ())):
    """(rows, summary) of Ruler's visibility rule on one app render. Report only: never raises on a failing front.
    T-162 (D-313): `worktop` = worktop_from_info(the render's info); the strip of each trimmed front is left out
    (summary["worktop_strip_px"]: id -> px). Default: nothing left out."""
    fronts, quads, doc = qa_fronts(image_bgr, map_doc)
    keep, ids = worktop if worktop is not None else (None, ())
    if keep is not None and keep.shape != image_bgr.shape[:2]:
        keep, ids = None, ()                             # not this photo's band: leave nothing out
    fronts, left = leave_out_strip(fronts, keep, set(ids))
    occ = qa_occluders(image_bgr.shape, doc, quads)
    handles = np.zeros(image_bgr.shape[:2], bool)
    rows, summ = visibility_qa(image_bgr, out, mask.astype(bool), fronts, occ, handles, cfg)
    summ["worktop_strip_px"] = left
    return rows, summ


log = logging.getLogger("ruler.engine.visibility")


def log_report(job_id, image_bgr, map_doc, out, mask, worktop=(None, ())):
    """T-159 (CTO decision b, 2026-12-29): REPORT ONLY in the render path. Runs after the bleed refusal passed, logs one
    line per render - job id, then per front: id, coverage %, rim pt, visible holes, pass / fail - and returns the
    summary (None on any error). It never raises, never refuses and changes no number or pixel of the result
    (app-CLAUDE §3: ids and numbers only; no image bytes, URLs or names)."""
    t0 = time.perf_counter()
    try:
        rows, summ = measure(image_bgr, map_doc, out, mask, worktop=worktop)
    except Exception as e:                               # noqa: BLE001 - report only: never breaks a render
        log.warning("job %s visibility report-only: not measured (%s)", job_id, type(e).__name__)
        return None
    ms = int((time.perf_counter() - t0) * 1000)
    fronts = " ".join(f"{r['id']}:{'pass' if r['pass'] else 'FAIL'},cov={r['coverage_pct']},rim_pt={r['rim_pt']},"
                      f"holes={r['holes_visible']}" for r in rows)
    strip = ",".join(f"{k}:{v}" for k, v in sorted(summ.get("worktop_strip_px", {}).items())) or "-"
    log.info("job %s visibility report-only: %d/%d fronts pass, max rim %s pt, %d ms, worktop strip left out %s; %s",
             job_id, summ["pass"], summ["fronts"], summ["max_rim_pt"], ms, strip, fronts)
    return {**summ, "ms": ms, "worst_cov_pct": min((r["coverage_pct"] for r in rows), default=None)}


def visibility_numbers(summary):
    """T-163 (CTO condition 3): the numbers stored as jobs.result.visibility - numbers only, no ids, names, paths or
    URLs: {pass, fronts, worst_cov_pct, worst_rim_pt, ms}, or {"skipped": "busy"} for a check dropped because one was
    running. None (nothing stored) for anything else, e.g. a check that crashed or was not measured."""
    if summary == SKIPPED_BUSY:
        return dict(SKIPPED_BUSY)
    if not isinstance(summary, dict):
        return None
    try:
        fronts, passed = int(summary["fronts"]), int(summary["pass"])
        cov = summary.get("worst_cov_pct")
        return {"pass": passed == fronts, "fronts": fronts,
                "worst_cov_pct": None if cov is None else round(float(cov), 2),
                "worst_rim_pt": round(float(summary["max_rim_pt"]), 2), "ms": int(summary["ms"])}
    except (KeyError, TypeError, ValueError):
        return None


SKIPPED_BUSY = {"skipped": "busy"}


LOW_PRIORITY_NICE = 10


def lower_priority() -> bool:
    """T-159 r4 (1-vCPU server): lower the CALLING THREAD's CPU priority where it is cheap. Linux: setpriority on the
    thread's own id (on Linux a thread is its own scheduling task, so only this check's thread is lowered, and the
    thread ends with the check). Other platforms (Windows dev PCs): no-op. Never raises. True when lowered."""
    if not sys.platform.startswith("linux") or not hasattr(os, "setpriority"):
        return False
    try:
        tid = threading.get_native_id()
        os.setpriority(os.PRIO_PROCESS, tid, min(19, os.getpriority(os.PRIO_PROCESS, tid) + LOW_PRIORITY_NICE))
        return True
    except (OSError, AttributeError, ValueError):
        return False


class _Worker:
    """T-159 r3: one background check at a time, off the job's path. `submit` never blocks: when a check is still
    running, the new one is dropped (one debug line). The worker holds the arrays only while its check runs and lets go
    of them at once after (the holder is emptied, nothing is kept on the thread). A daemon thread per check (started
    only when the slot is free), so nothing is left waiting at shutdown."""

    def __init__(self):
        self._slot = threading.Semaphore(1)
        self._stores = threading.BoundedSemaphore(STORE_THREADS)   # T-163 r2: store threads alive at once
        self.store_timeout_s = STORE_TIMEOUT_S
        self._idle = threading.Event()
        self._idle.set()
        self.dropped = 0
        self.fn = log_report

    def submit(self, job_id, image_bgr, map_doc, out, mask, worktop=(None, ()), on_done=None) -> bool:
        """T-163: `on_done(summary, deadline)` (optional) stores the check's summary when it ends (None when it was not
        measured or crashed), or SKIPPED_BUSY when the check is dropped. r2: always on its own store thread, never on the
        caller's (the job runner's) thread; `deadline` = time.monotonic() + store_timeout_s, after which nothing is
        written. Its errors are logged."""
        if not self._slot.acquire(blocking=False):
            self.dropped += 1
            log.info("job %s visibility report-only: dropped (a check is running), %d dropped so far", job_id,
                     self.dropped)
            self._store(on_done, job_id, SKIPPED_BUSY)      # off-thread; the caller does not wait
            return False
        self._idle.clear()
        held = [image_bgr, map_doc, out, mask, worktop]

        def run():
            summ = None
            try:
                lower_priority()
                summ = self.fn(job_id, *held)
            except BaseException as e:                   # noqa: BLE001 - log_report never raises; belt and braces
                log.warning("job %s visibility report-only: not measured (%s)", job_id, type(e).__name__)
            finally:
                held.clear()                             # free the arrays as soon as the check is done
            try:
                t = self._store(on_done, job_id, summ)   # T-163 r2: the slot is held at most store_timeout_s for it
                if t is not None:
                    t.join(self.store_timeout_s)
                    if t.is_alive():
                        log.info("job %s visibility report-only: not stored (store timed out)", job_id)
            finally:
                self._idle.set()
                self._slot.release()
        try:
            threading.Thread(target=run, name="visibility-report", daemon=True).start()
        except BaseException as e:                       # noqa: BLE001 - no thread: no report, the job is unaffected
            held.clear()
            self._idle.set()
            self._slot.release()
            log.warning("job %s visibility report-only: not started (%s)", job_id, type(e).__name__)
            return False
        return True

    def _store(self, on_done, job_id, summary):
        """T-163 r2: run on_done on a daemon store thread with a deadline; at most STORE_THREADS alive at once (a slow
        database cannot pile threads up: when all are busy the numbers are not stored, one info line). The thread or
        None."""
        if on_done is None:
            return None
        if not self._stores.acquire(blocking=False):
            log.info("job %s visibility report-only: not stored (store busy)", job_id)
            return None
        deadline = time.monotonic() + self.store_timeout_s

        def go():
            try:
                _call(on_done, job_id, summary, deadline)
            finally:
                self._stores.release()
        try:
            t = threading.Thread(target=go, name="visibility-store", daemon=True)
            t.start()
            return t
        except BaseException as e:                       # noqa: BLE001 - no thread: nothing stored
            self._stores.release()
            log.warning("job %s visibility report-only: not stored (%s)", job_id, type(e).__name__)
            return None

    def wait_idle(self, timeout: float = 30.0) -> bool:
        """Tests / scripts: wait until no check is running."""
        return self._idle.wait(timeout)


STORE_TIMEOUT_S = 3.0      # T-163 r2: a slow database frees the check slot after this; the key is then not set
STORE_THREADS = 4          # T-163 r2: store threads alive at once (busy skips + the running check's result)


def _call(on_done, job_id, summary, deadline=None) -> None:
    if on_done is None:
        return
    try:
        on_done(summary, deadline)
    except BaseException as e:                           # noqa: BLE001 - report only: a failed store changes nothing
        log.warning("job %s visibility report-only: not stored (%s)", job_id, type(e).__name__)


WORKER = _Worker()


def submit_report(job_id, image_bgr, map_doc, out, mask, worktop=(None, ()), on_done=None) -> bool:
    """The render job's entry (T-159 r3): hands the check to the background worker and returns at once. T-162: `worktop`
    = worktop_from_info(the render's info). T-163: `on_done` stores the numbers (see _Worker.submit)."""
    return WORKER.submit(job_id, image_bgr, map_doc, out, mask, worktop, on_done)


__all__ = ["VISIBILITY_DEFAULTS", "WORKER", "SKIPPED_BUSY", "log_report", "submit_report", "measure", "qa_fronts",
           "qa_occluders", "worktop_from_info", "leave_out_strip", "visibility_numbers"]
