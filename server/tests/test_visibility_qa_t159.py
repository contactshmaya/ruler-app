"""T-159 step 1 (rulebook a1): Ruler's on-screen visibility rule, copied unchanged and REPORT ONLY. $0, light:
drawn arrays and the fake renderer on the synthetic kitchen (no Yuval render, no photo).

- the copied block is Ruler's engine/qa.py lines 54-204 byte for byte (checked against Ruler when it is on this PC,
  and always against the sha256 recorded in engine/SOURCES.md), thresholds = the approved 2026-11-23 numbers;
- the rule reads as Ruler's: a clean paint passes, a 2.5 pt contrasting rim and a visible 3 x 3 pt hole fail;
- nothing in the live path calls it: the job runner's only refusal is still assert_no_bleed, whose code is unchanged;
- the app adapter (cloud/visibility_report.measure) finds the painted fronts of a map and reports on them.

Run from server/:  .venv/Scripts/python -m unittest tests.test_visibility_qa_t159 -v
"""
import hashlib
import inspect
import os
import sys
import unittest
from pathlib import Path

from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import engine.qa as qa  # noqa: E402
import engine.visibility_qa as vq  # noqa: E402

SERVER = Path(__file__).resolve().parent.parent
RULER_QA = Path(r"C:\DIR\AIDIR\Ruler\engine\qa.py")
BLOCK_SHA = "4d427047242b1ef6738cb722c0353fa4930aca6ec3ef8162917f87ec1b007650"   # Ruler qa.py lines 54-204 (LF)
RULER_FILE_SHA = "1f7f1e1bbeabf4a5989b60e933ed404f378ebc7865896c69954c04e56780f767"


def _src_lf(p: Path) -> bytes:
    return p.read_bytes().replace(b"\r\n", b"\n")


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class TestCopiedExactly(unittest.TestCase):
    def test_block_hash_in_copy(self):
        body = _src_lf(SERVER / "engine" / "visibility_qa.py")
        start = body.index(b"VISIBILITY_DEFAULTS = {")
        block = body[start:].rstrip(b"\n")
        self.assertEqual(_sha(block), BLOCK_SHA)

    @unittest.skipUnless(RULER_QA.is_file(), "Ruler repo not on this PC")
    def test_block_equals_ruler_source(self):
        src = RULER_QA.read_bytes()
        lines = src.replace(b"\r\n", b"\n").split(b"\n")
        block = b"\n".join(lines[53:204])
        self.assertTrue(block.startswith(b"VISIBILITY_DEFAULTS = {"))
        self.assertTrue(block.endswith(b"return rows, summary"))
        self.assertEqual(_sha(block), BLOCK_SHA)
        if _sha(src) != RULER_FILE_SHA:              # Ruler moved on: the copy still matches the copied lines above
            print("note: Ruler engine/qa.py changed since the T-159 copy")

    def test_sources_md_records_it(self):
        s = (SERVER / "engine" / "SOURCES.md").read_text(encoding="utf-8")
        self.assertIn("visibility_qa.py", s)
        self.assertIn(RULER_FILE_SHA, s)
        self.assertIn(BLOCK_SHA, s)

    def test_approved_numbers(self):
        self.assertEqual(vq.VISIBILITY_DEFAULTS, {
            "view_long_pt": 1366, "rim_pt_max": 1.0, "rim_pt_max_lowcontrast": 2.0, "low_contrast_dE": 10.0,
            "hole_min_area_pt2": 4.0, "hole_visible_dE": 10.0, "large_front_pt": 100.0, "large_coverage_pct": 98.0,
            "rim_percentile": 95, "rim_door_only": True})


class TestBleedRefusalUnchanged(unittest.TestCase):
    """Condition 3: assert_no_bleed and its refusal unchanged (code as of f6b10ba)."""

    def test_assert_no_bleed_code(self):
        def h(o):
            return _sha(inspect.getsource(o).replace("\r\n", "\n").encode())
        self.assertEqual(h(qa.assert_no_bleed), "3be5cfb76349d95a3d62eeb54caa7486f4b364fe235e2d5f7f3090b10581a1d8")
        self.assertEqual(h(qa.BleedError), "bac265c8a9c4f8cbc822add87bc2cbb4554eb28c9195b6c3448ab08506d8dc0d")

    def test_only_the_job_runner_calls_it_after_the_bleed_check(self):
        """CTO decision b: report only, from the job runner, after assert_no_bleed passed; nothing else calls it."""
        for rel in ("cloud/providers.py", "cloud/render_selftest.py", "engine/renderer.py", "engine/qa.py", "app.py",
                    "cloud_app.py"):
            t = (SERVER / rel).read_text(encoding="utf-8")
            self.assertNotIn("visibility_qa", t, rel)
            self.assertNotIn("visibility_report", t, rel)
            self.assertNotIn("visibility_log", t, rel)
        t = (SERVER / "cloud" / "jobs.py").read_text(encoding="utf-8")
        self.assertEqual(t.count("visibility_log("), 1)
        self.assertIn("import submit_report as visibility_log", t)          # r3: handed to the background worker
        # T-163 (CTO condition 1): _render only collects the step-1 arrays after the bleed refusal passed; _run hands
        # them to the worker after the job's final save, and only for a done job
        r = t.index("def _render(")
        got = t.index("vis.append((img, doc, step1_out, mask", r)
        self.assertLess(t.index("bleed_pct = assert_no_bleed(img, out, mask)", r), got)
        self.assertLess(t.index("raise JobFailed(ApiError(\"RENDER_QA_FAILED\"))", r), got)
        self.assertLess(got, t.index("        return res", r))
        run = t.index("def _run(")
        save = t.index("        self.repo.update_job(job)\n", t.index("job.finished_at = self.clock()", run))
        call = t.index("visibility_log(job.id", run)
        self.assertLess(save, call)
        self.assertLess(t.index('if job.status == "done" and vis:', run), call)
        self.assertLess(call, t.index("def _save_visibility(", run))


def _scene(rim_px=0, hole_px=0, contrast=True):
    """A 1366 x 683 photo (1 px = 1 pt): one 300 x 300 front, painted except a rim / a hole."""
    H, W = 683, 1366
    orig = np.full((H, W, 3), (60, 60, 60) if contrast else (200, 200, 200), np.uint8)    # outside: dark wall
    y0, y1, x0, x1 = 100, 400, 200, 500
    orig[y0:y1, x0:x1] = (225, 228, 230)                                                 # the old door (light)
    quad = np.zeros((H, W), bool)
    quad[y0:y1, x0:x1] = True
    paint = quad.copy()
    if rim_px:
        paint[y0:y0 + rim_px, x0:x1] = False
        paint[y1 - rim_px:y1, x0:x1] = False
        paint[y0:y1, x0:x0 + rim_px] = False
        paint[y0:y1, x1 - rim_px:x1] = False
    if hole_px:
        paint[250:250 + hole_px, 350:350 + hole_px] = False
    out = orig.copy()
    out[paint] = (59, 83, 107)                                                           # new colour (dark blue)
    occ = np.zeros((H, W), bool)
    return orig, out, paint, [("F1", quad)], occ, occ.copy()


class TestRuleReadsAsRuler(unittest.TestCase):
    def test_clean_paint_passes(self):
        rows, s = vq.visibility_qa(*_scene())
        self.assertEqual((s["fronts"], s["pass"]), (1, 1))

    def test_wide_rim_fails(self):
        rows, s = vq.visibility_qa(*_scene(rim_px=3))
        self.assertEqual(s["fail"], 1)
        self.assertTrue(any(r.startswith("rim") for r in rows[0]["reasons"]), rows[0]["reasons"])

    def test_visible_hole_fails(self):
        rows, s = vq.visibility_qa(*_scene(hole_px=3))
        self.assertEqual(rows[0]["holes_visible"], 1, rows[0])
        self.assertFalse(rows[0]["pass"])


class TestAppAdapter(unittest.TestCase):
    def test_reports_on_painted_fronts_only(self):
        from cloud.providers import FakeRenderEngine
        from cloud.visibility_report import measure
        from tests.test_yuval_render import synthetic_map
        from tests.test_cloud_api import synthetic_kitchen
        img, doc = synthetic_kitchen(900, 600), synthetic_map()
        out, mask, _ = FakeRenderEngine().render(img, doc, "#3B536B")
        qa.assert_no_bleed(img, out, mask)
        rows, s = measure(img, doc, out, mask)
        self.assertEqual(sorted(r["id"] for r in rows), ["B1", "B2", "B3", "U1", "U2", "U3"])   # glass / unquoted out
        self.assertEqual(s["scale_pt_per_px"], round(1366 / 900, 4))


from cloud.providers import FakeRenderEngine  # noqa: E402
import cloud.jobs as jobs  # noqa: E402
from tests.test_cloud_api import BleedingRenderer, rid  # noqa: E402
from tests import test_straighten_preview as sp  # noqa: E402  (module import: its class is not collected here)


class HoleRenderer(FakeRenderEngine):
    """A render that fails the visibility rule and passes the bleed check: the middle of the first front is put back
    to the photo and left out of the paint mask (a big visible hole, nothing outside the mask changed)."""

    def render(self, image_bgr, map_doc, color_hex, **kw):
        from engine.quads import quads
        out, mask, info = super().render(image_bgr, map_doc, color_hex, **kw)
        q = np.asarray(next(iter(quads({"lines": map_doc["lines"], "fronts": [
            f for f in map_doc["fronts"] if "glass" not in (f.get("type"), f.get("kind"))][:1]}).values())))
        (x0, y0), (x1, y1) = q.min(0).astype(int), q.max(0).astype(int)
        dx, dy = (x1 - x0) // 3, (y1 - y0) // 3
        out[y0 + dy:y1 - dy, x0 + dx:x1 - dx] = image_bgr[y0 + dy:y1 - dy, x0 + dx:x1 - dx]
        mask[y0 + dy:y1 - dy, x0 + dx:x1 - dx] = False
        return out, mask, info


class TestReportOnlyInJob(sp.TestStraightenPreview):
    """CTO decisions b + r3: the render job hands the rule to a background worker, which logs its numbers; the job never
    waits for it and is never refused or changed by it. Fake renderer, $0."""

    def setUp(self):
        super().setUp()
        from cloud.visibility_report import WORKER
        self.worker = WORKER
        self.assertTrue(WORKER.wait_idle(60))

    def render(self, ph, wait=True):
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(), "color": "#3b536b"})
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        if wait:
            self.assertTrue(self.worker.wait_idle(60))
        return j

    @staticmethod
    def same(j):
        # T-163: result.visibility is the check's own stored report (tests/test_visibility_countable_t163.py); every
        # other key of the result must stay the same
        return {k: v for k, v in j["result"].items() if "url" not in k and "path" not in k and k != "visibility"}

    def test_failing_or_crashing_check_never_touches_the_job(self):
        """r3: a check that fails the rule, raises, or is still running when the job ends: same status and result."""
        self.make(renderer=HoleRenderer())
        ph, _ = self.mapped_photo()
        with mock.patch.object(jobs, "visibility_log", lambda *a, **k: None):
            base = self.render(ph)
        self.assertEqual(base["status"], "done", base.get("error"))

        def crash(*a):
            raise RuntimeError("check crashed")
        gate, started = __import__("threading").Event(), __import__("threading").Event()

        def slow(*a):
            started.set()
            gate.wait(30)
            raise ZeroDivisionError("late crash")
        for fn in (crash, slow):
            with self.subTest(fn.__name__), mock.patch.object(self.worker, "fn", fn), \
                    self.assertLogs("ruler.engine.visibility", "WARNING"):
                j = self.render(ph, wait=False)
                if fn is slow:
                    self.assertTrue(started.wait(30))
                    self.assertFalse(self.worker._idle.is_set())    # the job is done while the check still runs
                    self.assertFalse(self.worker.submit("x", None, None, None, None))   # busy: the next one is dropped
                    gate.set()
                self.assertTrue(self.worker.wait_idle(60))
            self.assertEqual((j["status"], self.same(j)), ("done", self.same(base)))

    def test_failing_render_is_not_refused_and_logged(self):
        self.make(renderer=HoleRenderer())
        ph, _ = self.mapped_photo()
        with self.assertLogs("ruler.engine.visibility", "INFO") as lg:
            j = self.render(ph)
        self.assertEqual(j["status"], "done", j.get("error"))
        self.assertEqual(j["result"]["bleed_pct"], 0.0)
        line = "\n".join(lg.output)
        self.assertIn("visibility report-only", line)
        self.assertIn(":FAIL,", line)
        self.assertNotIn("http", line)
        # the result is the same as with the report switched off: no number changed
        with mock.patch.object(jobs, "visibility_log", lambda *a, **k: None):
            j2 = self.render(ph)
        self.assertEqual(j2["status"], "done")
        self.assertEqual(self.same(j), self.same(j2))

    def test_report_error_never_breaks_the_render(self):
        self.make(renderer=HoleRenderer())
        ph, _ = self.mapped_photo()
        with mock.patch("cloud.visibility_report.measure", side_effect=RuntimeError("boom")), \
                self.assertLogs("ruler.engine.visibility", "WARNING"):
            j = self.render(ph)
        self.assertEqual(j["status"], "done", j.get("error"))

    def test_bleed_refusal_still_fires_and_no_report(self):
        self.make(renderer=BleedingRenderer())
        ph, _ = self.mapped_photo()
        spy = mock.Mock()
        with mock.patch.object(jobs, "visibility_log", spy):
            j = self.render(ph)
        self.assertEqual((j["status"], j["error"]["reason"]), ("failed", "RENDER_QA_FAILED"))
        spy.assert_not_called()


class TestWorkerPriorityAndDrops(unittest.TestCase):
    """r4: the check thread lowers its own priority where cheap (Linux), is a no-op elsewhere; drops log at info."""

    def test_lower_priority_never_fails_here(self):
        import threading
        from cloud import visibility_report as vr
        got = []
        t = threading.Thread(target=lambda: got.append(vr.lower_priority()))
        t.start()
        t.join(10)
        self.assertEqual(got, [sys.platform.startswith("linux")])     # Windows: False, no error

    def test_worker_calls_it_and_logs_drops_with_count(self):
        import threading
        from cloud import visibility_report as vr
        w = vr._Worker()
        gate, called = threading.Event(), []
        w.fn = lambda *a: gate.wait(10)
        with mock.patch.object(vr, "lower_priority", lambda: called.append(1) or False):
            self.assertTrue(w.submit("j1", None, None, None, None))
            with self.assertLogs("ruler.engine.visibility", "INFO") as lg:
                self.assertFalse(w.submit("j2", None, None, None, None))
                self.assertFalse(w.submit("j3", None, None, None, None))
            gate.set()
            self.assertTrue(w.wait_idle(10))
        self.assertEqual(called, [1])
        self.assertIn("job j2 visibility report-only: dropped (a check is running), 1 dropped so far", lg.output[0])
        self.assertIn("2 dropped so far", lg.output[1])


for _name in [n for n in dir(sp.TestStraightenPreview) if n.startswith("test_")]:
    if getattr(TestReportOnlyInJob, _name) is getattr(sp.TestStraightenPreview, _name):
        setattr(TestReportOnlyInJob, _name, None)


if __name__ == "__main__":
    unittest.main()
