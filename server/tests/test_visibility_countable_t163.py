"""T-163: the report-only visibility result is countable without logs - stored as jobs.result.visibility.

CTO conditions (card T-163): (1) the check starts in JobRunner._run AFTER the job's final save; (2) the write touches
ONLY result.visibility (key-level merge in memory, compare-and-set on the result column in Supabase), and a write made
to the job meanwhile is never lost; (3) numbers only: {pass, fronts, worst_cov_pct, worst_rim_pt, ms} or
{"skipped": "busy"}; (4) a failed, late or crashing write never changes the job's status or its render; (5) demo jobs
keep it in memory only, nothing goes to the database (D-236). Report only: assert_no_bleed and the engine copy are
covered unchanged by tests/test_visibility_qa_t159.py. All $0: fake renderer, synthetic images only.

Run from server/:  .venv/Scripts/python -m unittest tests.test_visibility_countable_t163 -v
"""
import json
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cloud.jobs as jobs  # noqa: E402
from cloud import visibility_report as vr  # noqa: E402
from tests.test_cloud_api import ApiCase, rid  # noqa: E402
from tests.test_sim_t073 import SimCase  # noqa: E402
from tests.test_visibility_qa_t159 import HoleRenderer  # noqa: E402

KEYS = {"pass", "fronts", "worst_cov_pct", "worst_rim_pt", "ms"}


def numbers_only(v):
    return all(isinstance(x, (bool, int, float)) or x is None for x in v.values())


class TestNumbersShape(unittest.TestCase):
    def test_summary_to_numbers(self):
        s = {"fronts": 3, "pass": 2, "fail": 1, "max_rim_pt": 4.567, "ms": 812, "worst_cov_pct": 97.1234,
             "worktop_strip_px": {"B1": 40}, "scale_pt_per_px": 0.7}
        v = vr.visibility_numbers(s)
        self.assertEqual(v, {"pass": False, "fronts": 3, "worst_cov_pct": 97.12, "worst_rim_pt": 4.57, "ms": 812})
        self.assertEqual(vr.visibility_numbers({**s, "pass": 3})["pass"], True)
        self.assertNotIn("B1", json.dumps(v))                   # no front names / ids, no strip details

    def test_busy_and_failed(self):
        self.assertEqual(vr.visibility_numbers(vr.SKIPPED_BUSY), {"skipped": "busy"})
        for bad in (None, True, "x", {}, {"fronts": "a", "pass": 1, "max_rim_pt": 0, "ms": 1}):
            self.assertIsNone(vr.visibility_numbers(bad), bad)

    def test_log_report_gives_worst_coverage(self):
        rows = [{"id": "F1", "pass": True, "coverage_pct": 99.5, "rim_pt": 1.0, "holes_visible": 0},
                {"id": "F2", "pass": False, "coverage_pct": 91.25, "rim_pt": 6.0, "holes_visible": 1}]
        summ = {"fronts": 2, "pass": 1, "max_rim_pt": 6.0}
        with mock.patch.object(vr, "measure", lambda *a, **k: (rows, dict(summ))), \
                self.assertLogs("ruler.engine.visibility", "INFO"):
            s = vr.log_report("j1", None, None, None, None)
        self.assertEqual(s["worst_cov_pct"], 91.25)
        v = vr.visibility_numbers(s)
        self.assertEqual(set(v), KEYS)
        self.assertTrue(numbers_only(v))
        self.assertLess(v["worst_cov_pct"], 100.0)


class StoredCase(ApiCase):
    def setUp(self):
        self.worker = vr.WORKER
        self.assertTrue(self.worker.wait_idle(60))

    def render(self, ph):
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(), "color": "#3b536b"})
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        return r.json()["job_id"]

    def get(self, job_id):
        return self.a.get(f"/api/v1/jobs/{job_id}").json()

    @property
    def repo(self):
        return self.app.state.runner.repo

    @staticmethod
    def rest(j):
        return {k: v for k, v in j["result"].items() if k != "visibility" and "url" not in k and "path" not in k}


class TestStoredInMemory(StoredCase):
    def test_render_job_carries_numbers(self):
        self.make(renderer=HoleRenderer())
        ph, _ = self.mapped_photo()
        jid = self.render(ph)
        self.assertTrue(self.worker.wait_idle(60))
        j = self.get(jid)
        self.assertEqual(j["status"], "done", j.get("error"))
        v = j["result"]["visibility"]
        self.assertEqual(set(v), KEYS)
        self.assertTrue(numbers_only(v))
        self.assertIs(v["pass"], False)                       # HoleRenderer leaves a hole: report only, not refused
        self.assertEqual(j["result"]["bleed_pct"], 0.0)
        with mock.patch.object(jobs, "visibility_log", lambda *a, **k: None):
            j2 = self.get(self.render(ph))
        self.assertNotIn("visibility", j2["result"])
        self.assertEqual(self.rest(j), self.rest(j2))         # every other number of the result unchanged

    def test_check_starts_after_the_final_save(self):
        self.make()
        ph, _ = self.mapped_photo()
        seen = []

        def spy(job_id, *a, **k):
            j = self.repo.get_job(self.A, job_id)
            seen.append((j.status, j.finished_at is not None, "bleed_pct" in (j.result or {}), callable(k.get("on_done"))))
        with mock.patch.object(jobs, "visibility_log", spy):
            self.render(ph)
        self.assertEqual(seen, [("done", True, True, True)])

    def test_newer_write_during_the_check_is_not_lost(self):
        self.make()
        ph, _ = self.mapped_photo()
        gate, started = threading.Event(), threading.Event()
        real = self.worker.fn

        def slow(*a):
            started.set()
            gate.wait(30)
            return real(*a)
        with mock.patch.object(self.worker, "fn", slow):
            jid = self.render(ph)
            self.assertTrue(started.wait(30))
            j = self.repo.get_job(self.A, jid)               # a newer whole-row write while the check runs
            j.result = {**j.result, "checked_at": "2026-12-29T10:00:00Z"}
            j.params = {**j.params, "newer": 1}
            self.repo.update_job(j)
            gate.set()
            self.assertTrue(self.worker.wait_idle(60))
        j = self.repo.get_job(self.A, jid)
        self.assertEqual(j.result["checked_at"], "2026-12-29T10:00:00Z")
        self.assertEqual(j.params["newer"], 1)
        self.assertEqual(set(j.result["visibility"]), KEYS)

    def test_busy_drop_is_stored_as_skipped(self):
        self.make()
        ph, _ = self.mapped_photo()
        gate = threading.Event()
        with mock.patch.object(self.worker, "fn", lambda *a: gate.wait(30)):
            self.assertTrue(self.worker.submit("other", None, None, None, None))
            jid = self.render(ph)
            gate.set()
            self.assertTrue(self.worker.wait_idle(60))
        self.assertEqual(self.poll(jid), {"skipped": "busy"})

    def poll(self, jid, s=10.0):
        end = time.monotonic() + s                            # r2: the skip is stored on its own thread
        while time.monotonic() < end:
            v = (self.repo.get_job(self.A, jid).result or {}).get("visibility")
            if v is not None:
                return v
            time.sleep(0.02)
        return None

    def test_r2_runner_thread_never_waits_on_a_db_write(self):
        """Both stores (a check's numbers and a busy skip) run on visibility-store threads; the job is done and the
        runner free while the database write still hangs."""
        self.make()
        ph, _ = self.mapped_photo()
        hold, threads = threading.Event(), []
        real = self.repo.set_job_result_key

        def slow_db(*a, **k):
            threads.append(threading.current_thread().name)
            hold.wait(30)
            return real(*a, **k)
        gate = threading.Event()
        with mock.patch.object(self.repo, "set_job_result_key", slow_db), \
                mock.patch.object(self.worker, "store_timeout_s", 30.0):
            with mock.patch.object(self.worker, "fn", lambda *a: gate.wait(30)):    # worker busy: the job's check skips
                self.assertTrue(self.worker.submit("other", None, None, None, None))
                t0 = time.monotonic()
                jid = self.render(ph)                         # render() drains the runner
                self.assertLess(time.monotonic() - t0, 5.0)
                self.assertEqual(self.repo.get_job(self.A, jid).status, "done")
                gate.set()
                self.assertTrue(self.worker.wait_idle(30))
            for _ in range(200):
                if threads:
                    break
                time.sleep(0.02)
            jid2 = self.render(ph)                             # a normal check; its store hangs too
            self.assertEqual(self.repo.get_job(self.A, jid2).status, "done")
            hold.set()
            self.assertTrue(self.worker.wait_idle(30))
        self.assertTrue(threads)
        self.assertTrue(all(n == "visibility-store" for n in threads), threads)
        self.assertEqual(self.poll(jid), {"skipped": "busy"})

    def test_r2_slow_db_frees_the_slot_after_the_timeout(self):
        self.make()
        ph, _ = self.mapped_photo()
        hold = threading.Event()
        real = self.repo.set_job_result_key

        def slow_db(*a, **k):
            hold.wait(30)
            return real(*a, **k)                              # past the deadline: writes nothing
        with mock.patch.object(self.repo, "set_job_result_key", slow_db), \
                mock.patch.object(self.worker, "store_timeout_s", 0.3):
            jid = self.render(ph)
            t0 = time.monotonic()
            self.assertTrue(self.worker.wait_idle(10))
            self.assertLess(time.monotonic() - t0, 5.0)      # slot free after ~0.3 s, the write still hanging
            self.assertTrue(self.worker.submit("next", None, None, None, None))   # the slot takes a new check
            self.assertTrue(self.worker.wait_idle(10))
            hold.set()
        time.sleep(0.3)
        self.assertNotIn("visibility", self.repo.get_job(self.A, jid).result)
        self.assertEqual(self.repo.get_job(self.A, jid).status, "done")

    def test_crash_or_failed_write_never_changes_the_job(self):
        self.make(renderer=HoleRenderer())
        ph, _ = self.mapped_photo()
        with mock.patch.object(jobs, "visibility_log", lambda *a, **k: None):
            base = self.get(self.render(ph))

        def crash(*a):
            raise RuntimeError("check crashed")

        def write_fails(*a, **k):
            raise OSError("db down")
        cases = {"crash": mock.patch.object(self.worker, "fn", crash),
                 "write_raises": mock.patch.object(self.repo, "set_job_result_key", write_fails),
                 "write_refused": mock.patch.object(self.repo, "set_job_result_key", lambda *a, **k: False)}
        for name, patch in cases.items():
            with self.subTest(name), patch, self.assertLogs("ruler.engine", "INFO"):
                jid = self.render(ph)
                self.assertTrue(self.worker.wait_idle(60))
            j = self.get(jid)
            self.assertEqual((j["status"], j["error"]), ("done", None))
            self.assertNotIn("visibility", j["result"])
            self.assertEqual(self.rest(j), self.rest(base))

    def test_late_write_after_delete_or_failure_is_dropped(self):
        self.make()
        ph, _ = self.mapped_photo()
        jid = self.render(ph)
        self.assertTrue(self.worker.wait_idle(60))
        j = self.repo.get_job(self.A, jid)
        j.status = "failed"
        self.repo.update_job(j)
        self.assertFalse(self.repo.set_job_result_key(self.A, jid, "visibility", {"ms": 1}))
        self.assertFalse(self.repo.set_job_result_key(self.B, jid, "visibility", {"ms": 1}))     # not the owner
        self.assertFalse(self.repo.set_job_result_key(self.A, "nope", "visibility", {"ms": 1}))
        self.assertEqual(self.repo.get_job(self.A, jid).status, "failed")

    def test_failed_render_gets_no_check(self):
        from tests.test_cloud_api import BleedingRenderer
        self.make(renderer=BleedingRenderer())
        ph, _ = self.mapped_photo()
        spy = mock.Mock()
        with mock.patch.object(jobs, "visibility_log", spy):
            j = self.get(self.render(ph))
        self.assertEqual(j["error"]["reason"], "RENDER_QA_FAILED")
        spy.assert_not_called()


class TestStoredSupabase(TestStoredInMemory):
    SUPABASE = True

    def test_compare_and_set_rereads_on_a_concurrent_write(self):
        """The CAS PATCH matches no row when the job changed after our read; the newer write survives, then ours."""
        self.make()
        ph, _ = self.mapped_photo()
        with mock.patch.object(jobs, "visibility_log", lambda *a, **k: None):
            jid = self.render(ph)
        real_sel, n = self.repo.c.select, []

        def read_then_someone_writes(table, params, timeout=None):
            rows = real_sel(table, params, timeout=timeout)
            if table == "jobs" and not n:                     # right after the CAS's own read
                n.append(1)
                k = self.repo.get_job(self.A, jid)
                k.result = {**k.result, "checked_at": "2026-12-29T10:00:00Z"}
                self.repo.update_job(k)
            return rows
        with mock.patch.object(self.repo.c, "select", read_then_someone_writes):
            self.assertTrue(self.repo.set_job_result_key(self.A, jid, "visibility", {"skipped": "busy"}))
        r = self.repo.get_job(self.A, jid).result
        self.assertEqual((r["checked_at"], r["visibility"]), ("2026-12-29T10:00:00Z", {"skipped": "busy"}))

    def test_r2_deadline_bounds_each_request(self):
        self.make()
        ph, _ = self.mapped_photo()
        with mock.patch.object(jobs, "visibility_log", lambda *a, **k: None):
            jid = self.render(ph)
        sent = []
        rs, ru = self.repo.c.select, self.repo.c.update
        with mock.patch.object(self.repo.c, "select", lambda t, p, timeout=None: sent.append(timeout) or rs(t, p, timeout)), \
                mock.patch.object(self.repo.c, "update", lambda t, p, v, timeout=None: sent.append(timeout) or ru(t, p, v, timeout)):
            self.assertFalse(self.repo.set_job_result_key(self.A, jid, "visibility", {"ms": 1}, deadline=time.monotonic() - 1))
            self.assertEqual(sent, [])                        # past the deadline: no request at all
            self.assertTrue(self.repo.set_job_result_key(self.A, jid, "visibility", {"ms": 1}, deadline=time.monotonic() + 3))
        self.assertEqual(len(sent), 2)
        self.assertTrue(all(0 < x <= 3 for x in sent), sent)

    def test_patch_sends_only_the_result_column(self):
        self.make()
        ph, _ = self.mapped_photo()
        with mock.patch.object(jobs, "visibility_log", lambda *a, **k: None):
            jid = self.render(ph)
        sent = []
        real = self.repo.c.update
        with mock.patch.object(self.repo.c, "update", lambda t, p, v, timeout=None: sent.append((t, p, v)) or real(t, p, v)):
            self.assertTrue(self.repo.set_job_result_key(self.A, jid, "visibility", {"ms": 5}))
        self.assertEqual(len(sent), 1)
        t, p, v = sent[0]
        self.assertEqual((t, list(v)), ("jobs", ["result"]))
        self.assertEqual(p["status"], "eq.done")
        self.assertTrue(p["result"].startswith("eq.{"))


class TestDemoMemoryOnly(SimCase):
    """Condition 5 (D-236): the demo's runner writes the numbers to its in-memory repo only; no database request."""
    SUPABASE = True

    def setUp(self):
        self.assertTrue(vr.WORKER.wait_idle(60))
        super().setUp()

    def test_demo_render_makes_no_db_write(self):
        pid, _ = self.mapped()
        calls, real = [], self.fake.rest

        def spy(request, table, q, body):
            calls.append((request.method, table))
            return real(request, table, q, body)
        with mock.patch.object(self.fake, "rest", spy):
            r = self.render(pid)
            self.assertEqual(r.status_code, 202, r.content)
            self.sim.runner.drain(10)
            self.assertTrue(vr.WORKER.wait_idle(60))
        self.assertEqual([c for c in calls if c[1] == "jobs"], [])
        self.assertEqual(self.fake.tables["jobs"], [])
        owner = self.sim.user_of("demo", self.visitor)
        j = self.sim.repo.get_job(owner, r.json()["job_id"])
        self.assertEqual(j.status, "done")
        self.assertEqual(set(j.result["visibility"]), KEYS)
        out = self.v.get(f"/api/v1/sim/demo/jobs/{j.id}").json()
        self.assertNotIn("visibility", json.dumps(out))        # SimJobOut never returns the result


if __name__ == "__main__":
    unittest.main()
