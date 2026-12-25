"""T-094 – keep the last checked map when the agent hits the deadline; store a per-turn trace ($0, fake client,
synthetic kitchen only).

1. A deadline stop with a checked map in the agent's workspace returns that map marked unfinished (`finished: false`,
   `reason: "deadline"`), at what was really spent (the cut turn at its worst case, as before). Without a checked map
   it is still a ProviderError. Other stops (map_cap, refusal, max_tokens, api errors) are unchanged.
2. Every map run keeps a per-turn trace: turn index, timings, outcome, token counts, tool names and message ids only –
   never image bytes, base64, file names, prompt or tool text. The job stores it in `jobs.params.agent_trace`.
"""
import json
import os
from datetime import timedelta
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.config import Settings  # noqa: E402
from cloud.providers import ProviderError, make_map_provider  # noqa: E402
from tests.test_ai_provider import (CONSENT, ENV, Blk, FakeClient, Slow, Tick, kitchen_map, msg, provider,  # noqa: E402
                                    tool, turn_cost, usage)
from tests.test_cloud_api import ApiCase, synthetic_kitchen  # noqa: E402

VIEW = {"x0": 0, "y0": 0, "x1": 300, "y1": 300, "show_map": False}
SECRET = "PRIVATE-NOTE-Rehov-Herzl-12-Cohen"      # a text the model might write: must never reach the trace

TRACE_KEYS = {"turn", "attempt", "t_s", "s", "outcome", "usd", "in", "out", "cache_write", "cache_read", "stop",
              "tools", "msg_id"}


def checked_then_slow(img):
    """Turn 1: a valid check_map (stored in the workspace); turn 2: a long reply that runs into the hard deadline."""
    return [msg(tool("check_map", {"map": kitchen_map(img)}), Blk(type="text", text=SECRET)),
            Slow(msg(tool("finish", {"notes": SECRET})), events=100)]


class TestDeadlineKeepsMap(unittest.TestCase):
    def setUp(self):
        self.img = synthetic_kitchen()

    def test_deadline_between_turns_keeps_checked_map(self):
        # turn 1 checks a map, the clock passes the deadline before turn 2 is sent
        script = [msg(tool("check_map", {"map": kitchen_map(self.img)})), msg(tool("finish", {"notes": "ok"}))]
        p, fc = provider(script, timeout_s=30, min_turn_s=10, clock=Tick(step=12))
        r = p.auto_map(self.img, CONSENT)
        self.assertEqual(fc.calls, 1)
        self.assertFalse(r.info["finished"])
        self.assertEqual(r.info["reason"], "deadline")
        self.assertEqual(len(r.map["fronts"]), 8)
        self.assertAlmostEqual(r.cost_usd, turn_cost())                  # settled exactly as the stop did before
        self.assertIn("light", r.map["config"])                          # same post-processing as a finished map

    def test_deadline_inside_a_turn_keeps_checked_map_at_worst_case(self):
        clock = Tick()
        p, fc = provider(checked_then_slow(self.img), timeout_s=60, min_turn_s=1, clock=clock)
        fc.on_event = lambda: setattr(clock, "t", clock.t + 1.0)        # 1 s per streamed event
        g = []
        p.turn_guard = type("G", (), {"before": lambda s, w: g.append(w), "after": lambda s, u: None})()
        r = p.auto_map(self.img, CONSENT)
        self.assertEqual(fc.calls, 2)
        self.assertEqual(fc.closed, 1)                                   # the cut stream was closed
        self.assertEqual((r.info["finished"], r.info["reason"]), (False, "deadline"))
        self.assertAlmostEqual(r.cost_usd, turn_cost() + g[1], places=6)  # the cut turn at its worst case
        self.assertEqual(r.info["turns"], 1)

    def test_deadline_without_checked_map_still_fails(self):
        script = [msg(tool("view", dict(VIEW))), msg(tool("finish", {}))]
        p, fc = provider(script, timeout_s=30, min_turn_s=10, clock=Tick(step=12))
        with self.assertRaises(ProviderError) as cm:
            p.auto_map(self.img, CONSENT)
        self.assertIn("agent stopped: deadline", str(cm.exception))
        self.assertAlmostEqual(cm.exception.cost_usd, turn_cost())
        self.assertTrue(cm.exception.trace)                              # the trace comes with the error too

    def test_other_stops_with_checked_map_still_fail(self):
        first = [msg(tool("check_map", {"map": kitchen_map(self.img)}))]
        cases = {"refusal": first + [msg(Blk(type="text", text="no"), stop="refusal")],
                 "max_tokens": first + [msg(tool("view", dict(VIEW)), stop="max_tokens")],
                 "map_cap": [msg(tool("check_map", {"map": kitchen_map(self.img)}), u=usage(20_000, 5_000))]
                 + [msg(tool("finish", {}))]}
        for what, script in cases.items():
            with self.subTest(stop=what):
                kw = {"max_usd": self.worst_first()} if what == "map_cap" else {}
                p, fc = provider(script, **kw)
                with self.assertRaises(ProviderError) as cm:
                    p.auto_map(self.img, CONSENT)
                self.assertIn(f"agent stopped: {what}", str(cm.exception))

    def worst_first(self):
        from tests.test_ai_provider import Guard
        g = Guard()
        script = [msg(tool("check_map", {"map": kitchen_map(self.img)})), msg(tool("finish", {}))]
        provider(script, turn_guard=g)[0].auto_map(self.img, CONSENT)
        return g.before_calls[0]

    def test_finished_map_reason_is_none(self):
        script = [msg(tool("check_map", {"map": kitchen_map(self.img)})), msg(tool("finish", {"notes": "ok"}))]
        r = provider(script)[0].auto_map(self.img, CONSENT)
        self.assertTrue(r.info["finished"])
        self.assertIsNone(r.info["reason"])


class TestTrace(unittest.TestCase):
    def setUp(self):
        self.img = synthetic_kitchen()

    def assert_clean(self, trace):
        self.assertIsInstance(trace, list)
        self.assertTrue(trace)
        text = json.dumps(trace)
        for e in trace:
            self.assertLessEqual(set(e), TRACE_KEYS, e)
            for k, v in e.items():
                if k == "tools":
                    self.assertTrue(all(t in ("view", "segments", "profile", "check_map", "finish", "other")
                                        for t in v), v)
                elif k == "msg_id":
                    self.assertRegex(v, r"^msg_[A-Za-z0-9_]{1,64}$")
                elif k in ("outcome", "stop"):
                    self.assertRegex(v, r"^[a-z_]{1,24}$")
                else:
                    self.assertIsInstance(v, (int, float), (k, v))
        self.assertNotIn(SECRET, text)
        for bad in ("base64", "image", "data:", "/9j/", "iVBOR", ".jpg", ".png", "fronts", "lines",
                    "light_box", "toolu_", "notes", "text"):
            self.assertNotIn(bad, text, bad)
        self.assertLess(len(text), 400 * len(trace))

    def test_trace_of_a_finished_map(self):
        script = [msg(tool("check_map", {"map": kitchen_map(self.img)})), msg(tool("finish", {"notes": SECRET}))]
        script[0].id, script[1].id = "msg_01AbC", "msg_02XyZ"
        r = provider(script)[0].auto_map(self.img, CONSENT)
        tr = r.info["trace"]
        self.assert_clean(tr)
        self.assertEqual([e["turn"] for e in tr], [0, 1])
        self.assertEqual([e["tools"] for e in tr], [["check_map"], ["finish"]])
        self.assertEqual([e["msg_id"] for e in tr], ["msg_01AbC", "msg_02XyZ"])
        self.assertEqual([(e["in"], e["out"]) for e in tr], [(1000, 500), (1000, 500)])
        self.assertEqual([e["outcome"] for e in tr], ["ok", "ok"])
        self.assertAlmostEqual(sum(e["usd"] for e in tr), r.cost_usd, places=6)

    def test_trace_of_a_deadline_stop(self):
        clock = Tick()
        p, fc = provider(checked_then_slow(self.img), timeout_s=60, min_turn_s=1, clock=clock)
        fc.on_event = lambda: setattr(clock, "t", clock.t + 1.0)
        r = p.auto_map(self.img, CONSENT)
        tr = r.info["trace"]
        self.assert_clean(tr)
        self.assertEqual([e["outcome"] for e in tr], ["ok", "deadline"])
        self.assertAlmostEqual(sum(e["usd"] for e in tr), r.cost_usd, places=6)

    def test_trace_with_a_retry_and_a_hostile_id(self):
        import anthropic
        from tests.test_ai_provider import status_error
        script = [status_error(529), msg(tool("check_map", {"map": kitchen_map(self.img)})),
                  msg(tool("weird_tool_" + SECRET, {}), stop="tool_use"), msg(Blk(type="text", text=SECRET), stop="end_turn")]
        script[1].id = "msg_" + SECRET                                   # not an id shape: left out
        del anthropic
        r = provider(script)[0].auto_map(self.img, CONSENT)
        tr = r.info["trace"]
        self.assert_clean(tr)
        self.assertEqual(tr[0]["outcome"], "retry")
        self.assertNotIn("msg_id", tr[1])
        self.assertEqual(tr[2]["tools"], ["other"])


class TestDeadlineJob(ApiCase):
    def job(self, script, clock=None, **pkw):
        fc = FakeClient(script)
        p = make_map_provider("agent", Settings(auto_map_est_usd=1.0))
        p.env, p.client_factory, p.sleep = ENV, (lambda k: fc), (lambda s: None)
        for k, v in pkw.items():
            setattr(p, k, v)
        if clock is not None:
            p.clock = clock
        self.make(provider=p, est=1.0)
        r = self.auto_map(self.photo()["photo_id"])
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        return j, self.app.state.repo.get_job(self.A, j["job_id"])

    def test_job_keeps_unfinished_map_and_trace(self):
        script = [msg(tool("check_map", {"map": kitchen_map(synthetic_kitchen())})), msg(tool("finish", {}))]
        j, row = self.job(script, clock=Tick(step=12), timeout_s=30, min_turn_s=10)
        self.assertEqual(j["status"], "done", j)
        self.assertEqual((j["result"]["finished"], j["result"]["reason"]), (False, "deadline"))
        self.assertEqual(j["result"]["fronts"], 8)
        [led] = self.guard.rows()
        self.assertAlmostEqual(led.actual_usd, turn_cost())               # what was really spent
        self.assertNotIn("agent_trace", json.dumps(j))                    # never sent to the app
        tr = row.params["agent_trace"]
        self.assertEqual([e["outcome"] for e in tr], ["ok", "deadline"])
        TestTrace.assert_clean(self, tr)

    def test_finished_job_has_no_unfinished_flag(self):
        script = [msg(tool("check_map", {"map": kitchen_map(synthetic_kitchen())})), msg(tool("finish", {}))]
        j, row = self.job(script)
        self.assertEqual(j["status"], "done", j)
        self.assertNotIn("finished", j["result"])
        self.assertEqual(len(row.params["agent_trace"]), 2)

    def test_failed_job_keeps_trace(self):
        j, row = self.job([msg(Blk(type="text", text=SECRET), stop="refusal")])
        self.assertEqual((j["status"], j["error"]["reason"]), ("failed", "PROVIDER_DOWN"))
        tr = row.params["agent_trace"]
        self.assertEqual([e["outcome"] for e in tr], ["refusal"])
        TestTrace.assert_clean(self, tr)




# ---------------------------------------------------------------- T-094 r2: the unfinished flag persists
from cloud.providers import FakeMapProvider, MapResult  # noqa: E402
from tests.asgi_client import Client  # noqa: E402


class UnfinishedProvider(FakeMapProvider):
    """The fake map provider ($0), answering as the agent does after a deadline stop with a checked map."""

    def __init__(self, reason="deadline"):
        super().__init__()
        self.reason = reason

    def auto_map(self, image_bgr, job_params=None):
        r = super().auto_map(image_bgr, job_params)
        info = dict(r.info or {})
        if self.reason:
            info.update(finished=False, reason=self.reason)
        return MapResult(r.map, r.cost_usd, info)


class TestUnfinishedFlagPersists(ApiCase):
    def setup_unfinished(self, reason="deadline"):
        self.make(provider=UnfinishedProvider(reason))
        ph, _ = self.mapped_photo()
        return ph["project_id"], ph["photo_id"]

    def flag(self, pid, phid, c=None):
        c = c or self.a
        proj = c.get(f"/api/v1/projects/{pid}").json()
        [x] = [x for x in proj["photos"] if x["photo_id"] == phid]
        one = c.get(f"/api/v1/photos/{phid}").json()
        self.assertEqual(x["map_unfinished"], one["map_unfinished"])
        return x["map_unfinished"]

    def test_flag_survives_reload_edit_and_another_device(self):
        pid, phid = self.setup_unfinished()
        self.assertEqual(self.flag(pid, phid), "deadline")                         # a reload reads it back
        url = f"/api/v1/photos/{phid}/map"
        m = self.a.get(url).json()
        doc = m["map"]
        doc["fronts"][0]["kind"] = "drawer"
        r = self.a.put(url, json={"map": doc, "base_version": m["version"]})        # an edit: a new map version
        self.assertEqual((r.status_code, r.json()["version"]), (200, 2), r.content)
        self.assertEqual(self.flag(pid, phid), "deadline")                         # edits never clear it
        other = Client(self.app, {"Authorization": f"Bearer fake:{self.A}", "Accept-Language": "he"})
        self.assertEqual(self.flag(pid, phid, other), "deadline")                  # a second device / session

    def test_explicit_mark_clears_it_for_good(self):
        pid, phid = self.setup_unfinished("turns")
        self.assertEqual(self.flag(pid, phid), "turns")
        r = self.a.post(f"/api/v1/photos/{phid}/map/checked")
        self.assertEqual((r.status_code, r.json()), (200, {"photo_id": phid, "map_unfinished": None}))
        self.assertIsNone(self.flag(pid, phid))
        url = f"/api/v1/photos/{phid}/map"
        m = self.a.get(url).json()
        self.a.put(url, json={"map": m["map"], "base_version": m["version"]})
        self.assertIsNone(self.flag(pid, phid))
        self.assertEqual(self.a.post(f"/api/v1/photos/{phid}/map/checked").status_code, 200)   # repeat: harmless
        [row] = [j for j in self.app.state.repo.auto_map_jobs(self.A, phid)]
        self.assertTrue(row.result["checked_at"])
        self.assertEqual(row.result["finished"], False)                            # the record itself is kept

    def test_another_user_cannot_read_or_clear_it(self):
        pid, phid = self.setup_unfinished()
        r = self.b.post(f"/api/v1/photos/{phid}/map/checked")
        self.assertEqual((r.status_code, r.json()["reason"]), (404, "NOT_FOUND"))
        self.assertEqual(self.b.get(f"/api/v1/projects/{pid}").status_code, 404)
        self.assertEqual(self.b.get(f"/api/v1/photos/{phid}").status_code, 404)
        self.assertEqual(self.flag(pid, phid), "deadline")                         # A's flag untouched
        # B's own photo with the same provider: B's flag is B's, A's mark later does not touch it
        bp = self.photo(self.b)
        self.assertEqual(self.auto_map(bp["photo_id"], c=self.b).status_code, 202)
        self.drain()
        self.a.post(f"/api/v1/photos/{phid}/map/checked")
        self.assertEqual(self.flag(bp["project_id"], bp["photo_id"], self.b), "deadline")
        self.assertIsNone(self.flag(pid, phid))

    def test_finished_map_has_no_flag(self):
        pid, phid = self.setup_unfinished(reason=None)
        self.assertIsNone(self.flag(pid, phid))
        self.assertEqual(self.a.post(f"/api/v1/photos/{phid}/map/checked").status_code, 200)
        self.assertIsNone(self.flag(pid, phid))

    def test_a_newer_finished_map_replaces_the_flag(self):
        pid, phid = self.setup_unfinished()
        self.provider.reason = None
        self.clock.t += timedelta(minutes=5)                                        # a later job (the test clock is fixed)
        self.assertEqual(self.auto_map(phid).status_code, 202)
        self.drain()
        self.assertIsNone(self.flag(pid, phid))


class TestUnfinishedFlagPersistsSupabase(TestUnfinishedFlagPersists):
    SUPABASE = True


if __name__ == "__main__":
    unittest.main()
