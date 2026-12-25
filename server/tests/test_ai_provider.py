"""AUTO_MAP_PROVIDER=agent (T-011) – all $0: a scripted fake Anthropic client, the synthetic kitchen only.

Checks: real cost from token usage, per-map cap and deadline before each turn, turn timeout counted as charged, one
bounded retry for rejected (uncharged) requests only, refusal / malformed reply / no map → clean ProviderError with
what was spent, the dev turn guard, the key never in logs, and the whole job path (reserve → call → settle).
"""
import logging
import os
import sys
import unittest
from types import SimpleNamespace

import anthropic
import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.ai_provider import AgentMapProvider  # noqa: E402
from cloud.config import Settings  # noqa: E402
from cloud.providers import FakeMapProvider, NotConfigured, ProviderError, make_map_provider  # noqa: E402
from tests.test_cloud_api import ApiCase, synthetic_kitchen  # noqa: E402

CONSENT = {"provider_consent": True, "consent_version": "2026-12-22"}   # T-039: the job's per-photo consent
KEY = "sk-test-NOT-A-REAL-KEY-0123456789"
ENV = {"ANTHROPIC_API_KEY": KEY}
PRICE_IN, PRICE_OUT = 4.0, 20.0           # Opus 5.5 $/M tokens (vendor/yuval/agent/agent.py PRICES)


def turn_cost(i=1000, o=500):
    return (i * PRICE_IN + o * PRICE_OUT) / 1e6


class Blk(SimpleNamespace):
    def model_dump(self, exclude_none=True):
        return {k: v for k, v in vars(self).items() if not (exclude_none and v is None)}


def usage(i=1000, o=500):
    return SimpleNamespace(input_tokens=i, output_tokens=o, cache_creation_input_tokens=0, cache_read_input_tokens=0)


def tool(name, inp, n=[0]):                                                  # noqa: B006 – a running id
    n[0] += 1
    return Blk(type="tool_use", id=f"toolu_{n[0]}", name=name, input=inp)


def msg(*blocks, stop="tool_use", u=None):
    return SimpleNamespace(content=list(blocks), usage=u or usage(), stop_reason=stop)


def kitchen_map(img):
    m = FakeMapProvider().auto_map(img).map
    for f in m["fronts"]:
        f.update(kind="door", group="B")
    m["config"] = {"reflectance": 0.8, "light_box": [[10, 10, 120, 100]]}
    return m


def good_script(img):
    return [msg(tool("check_map", {"map": kitchen_map(img)})), msg(tool("finish", {"notes": "ok"}))]


def req():
    return httpx.Request("POST", "https://api.anthropic.test/v1/messages")


def status_error(code):
    return anthropic.APIStatusError("x", response=httpx.Response(code, request=req()), body=None)


class Mid:
    """Stream accepted (headers in), then `exc` while reading the reply."""
    def __init__(self, exc, events=3):
        self.exc, self.events = exc, events


class Slow:
    """Stream accepted; `events` events are read (the test clock moves on each) before `msg` is complete."""
    def __init__(self, msg, events):
        self.msg, self.events = msg, events


MAX_OUT_USD = 12_000 * PRICE_OUT / 1e6                 # one turn's output cap ($0.24)


class FakeClient:
    """Plays a script: each item is a message (returned) or an exception (raised) for one stream call."""

    def __init__(self, script):
        self.script, self.calls, self.timeouts, self.max_tokens, self.closed = list(script), 0, [], [], 0
        self.on_event = lambda: None
        outer = self

        class _Stream:
            def __init__(self, kw):
                self.kw = kw

            def __enter__(self):
                outer.calls += 1
                outer.timeouts.append(self.kw.get("timeout"))
                outer.max_tokens.append(self.kw.get("max_tokens"))
                item = outer.script.pop(0)
                if isinstance(item, Exception):
                    raise item                                  # refused before any response
                self.item = item
                return self

            def __iter__(self):
                it = self.item
                n = it.events if isinstance(it, (Mid, Slow)) else 1
                for i in range(n):
                    outer.on_event()
                    yield {"type": "event", "i": i}
                if isinstance(it, Mid):
                    raise it.exc

            def close(self):
                outer.closed += 1

            def get_final_message(self):
                return self.item.msg if isinstance(self.item, Slow) else self.item

            def __exit__(self, *exc):
                return False

        class _Messages:
            def stream(self, **kw):
                return _Stream(kw)

        self.messages = _Messages()


class Guard:
    def __init__(self, stop_after=None):
        self.before_calls, self.after_calls, self.stop_after = [], [], stop_after

    def before(self, est):
        if self.stop_after is not None and len(self.before_calls) >= self.stop_after:
            raise RuntimeError("BudgetStop")
        self.before_calls.append(est)

    def after(self, usd):
        self.after_calls.append(usd)


class Tick:
    def __init__(self, step=0.0):
        self.t, self.step = 0.0, step

    def __call__(self):
        self.t += self.step
        return self.t


def provider(script, **kw):
    fc = FakeClient(script)
    kw.setdefault("sleep", lambda s: None)
    p = AgentMapProvider(env=ENV, client_factory=lambda key: fc, **kw)
    return p, fc


class TestAgentProvider(unittest.TestCase):
    def setUp(self):
        self.img = synthetic_kitchen()

    def fails(self, p, what):
        with self.assertRaises(ProviderError) as cm:
            p.auto_map(self.img, CONSENT)
        self.assertIn(what, str(cm.exception))
        return cm.exception

    def test_map_and_real_cost(self):
        g = Guard()
        p, fc = provider(good_script(self.img), turn_guard=g)
        with self.assertLogs("ruler.engine.ai", logging.INFO) as logs:
            r = p.auto_map(self.img, CONSENT)
        self.assertEqual(fc.calls, 2)
        self.assertAlmostEqual(r.cost_usd, 2 * turn_cost())
        self.assertEqual(len(r.map["fronts"]), 8)
        self.assertTrue(r.info["finished"])
        self.assertEqual(r.info["turns"], 2)
        self.assertIn("light", r.map["config"])
        self.assertEqual(fc.max_tokens, [12_000, 12_000])                     # the agent's 32,000 capped
        self.assertTrue(all(b > MAX_OUT_USD for b in g.before_calls))          # worst case covers the output cap
        self.assertGreater(g.before_calls[1], MAX_OUT_USD + (1000 + 500) * 5.0 / 1e6)   # + last prompt + answer
        self.assertEqual([round(x, 6) for x in g.after_calls], [turn_cost(), turn_cost()])
        self.assertNotIn(KEY, "\n".join(logs.output))
        self.assertTrue(all(t is not None and t > 0 for t in fc.timeouts))     # each request has a time limit

    def test_not_ready_without_key(self):
        p = AgentMapProvider(env={}, client_factory=lambda key: None)
        self.assertFalse(p.ready)
        with self.assertRaises(NotConfigured) as cm:
            p.auto_map(self.img, CONSENT)
        self.assertEqual(str(cm.exception), "ANTHROPIC_API_KEY is not set")
        self.assertTrue(AgentMapProvider(env=ENV).ready)

    def test_per_map_cap_stops_before_next_turn(self):
        first = self.worst_first()
        script = good_script(self.img)
        script[0].usage = usage(20_000, 5_000)                       # $0.18: turn 2's worst case no longer fits
        p, fc = provider(script, max_usd=first)
        e = self.fails(p, "map_cap")
        self.assertEqual(fc.calls, 1)
        self.assertAlmostEqual(e.cost_usd, turn_cost(20_000, 5_000))

    def test_spend_never_passes_the_reservation(self):
        view = {"x0": 0, "y0": 0, "x1": 300, "y1": 300, "show_map": False}
        script = [msg(tool("view", dict(view)), u=usage(20_000, 3_000)) for _ in range(40)]
        p, fc = provider(script, max_usd=1.0)
        e = self.fails(p, "map_cap")
        self.assertLessEqual(e.cost_usd, 1.0)
        self.assertGreater(fc.calls, 1)

    def test_deadline_stops_before_next_turn(self):
        # T-094: turn 1 checks no map (a deadline after a checked map returns it unfinished: test_deadline_map_t094)
        script = [msg(tool("view", {"x0": 0, "y0": 0, "x1": 300, "y1": 300, "show_map": False}))] + good_script(self.img)
        p, fc = provider(script, timeout_s=30, min_turn_s=10, clock=Tick(step=12))
        e = self.fails(p, "deadline")
        self.assertEqual(fc.calls, 1)
        self.assertAlmostEqual(e.cost_usd, turn_cost())

    def worst_first(self):
        g = Guard()
        provider(good_script(self.img), turn_guard=g)[0].auto_map(self.img, CONSENT)
        return g.before_calls[0]

    def test_failure_before_accept_costs_nothing(self):
        p, fc = provider([anthropic.APIConnectionError(request=req()), status_error(400)])
        e = self.fails(p, "api_error")
        self.assertEqual((fc.calls, e.cost_usd), (2, 0.0))

    def test_timeout_counted_at_worst_case(self):
        w = self.worst_first()
        p, fc = provider([anthropic.APITimeoutError(request=req())])
        e = self.fails(p, "turn_failed")
        self.assertEqual(fc.calls, 1)
        self.assertAlmostEqual(e.cost_usd, w)

    def test_failures_after_accept_counted_at_worst_case(self):
        w = self.worst_first()
        overloaded = anthropic.APIStatusError("overloaded", response=httpx.Response(200, request=req()), body=None)
        for exc in (httpx.ReadTimeout("read", request=req()), httpx.RemoteProtocolError("dropped", request=req()),
                    overloaded, anthropic.APIConnectionError(request=req())):
            with self.subTest(exc=type(exc).__name__):
                g = Guard()
                p, fc = provider([Mid(exc)] + good_script(self.img), turn_guard=g)
                e = self.fails(p, "turn_failed")
                self.assertEqual(fc.calls, 1)                        # never retried once accepted
                self.assertAlmostEqual(e.cost_usd, w)
                self.assertAlmostEqual(sum(g.after_calls), w)        # the dev guard records it too

    def test_hard_deadline_inside_a_turn(self):
        w = self.worst_first()
        clock = Tick()
        p, fc = provider([Slow(msg(tool("finish", {})), events=100)], timeout_s=30, min_turn_s=1, clock=clock)
        fc.on_event = lambda: setattr(clock, "t", clock.t + 1.0)     # 1 s per streamed event
        e = self.fails(p, "deadline")
        self.assertEqual(fc.closed, 1)                               # the stream was closed, not left running
        self.assertLessEqual(clock.t, 31.0)
        self.assertAlmostEqual(e.cost_usd, w)
        self.assertLessEqual(fc.timeouts[0], 30)                     # read timeout = the time left

    def test_rejected_request_retried_once(self):
        script = good_script(self.img)
        p, fc = provider([status_error(529)] + script)
        r = p.auto_map(self.img, CONSENT)
        self.assertEqual((fc.calls, r.info["retries"]), (3, 1))
        self.assertAlmostEqual(r.cost_usd, 2 * turn_cost())

    def test_rejected_twice_fails_without_cost(self):
        slept = []
        p, fc = provider([anthropic.APIConnectionError(request=req()), status_error(503)] + good_script(self.img),
                         sleep=slept.append)
        e = self.fails(p, "api_unavailable")
        self.assertEqual((fc.calls, e.cost_usd, len(slept)), (2, 0.0, 1))

    def test_no_retry_after_a_charged_turn_or_on_bad_request(self):
        p, fc = provider([msg(tool("view", {"x0": 0, "y0": 0, "x1": 100, "y1": 100})), status_error(400)])
        e = self.fails(p, "api_error")
        self.assertEqual(fc.calls, 2)
        self.assertAlmostEqual(e.cost_usd, turn_cost())

    def test_refusal(self):
        p, fc = provider([msg(Blk(type="text", text="no"), stop="refusal")])
        e = self.fails(p, "refusal")
        self.assertAlmostEqual(e.cost_usd, turn_cost())

    def test_malformed_reply_no_usage(self):
        w = self.worst_first()
        p, fc = provider([SimpleNamespace(content=[], usage=None, stop_reason="end_turn")])
        e = self.fails(p, "malformed_reply")
        self.assertAlmostEqual(e.cost_usd, w)

    def test_reply_cut_at_max_tokens(self):
        p, fc = provider([msg(tool("check_map", {}), stop="max_tokens")])
        e = self.fails(p, "max_tokens")
        self.assertAlmostEqual(e.cost_usd, turn_cost())

    def test_malformed_reply_bad_content(self):
        p, fc = provider([SimpleNamespace(content="garbage", usage=usage(), stop_reason="end_turn")])
        e = self.fails(p, "malformed_reply")
        self.assertAlmostEqual(e.cost_usd, turn_cost())

    def test_malformed_tool_block_is_clean_error(self):
        p, fc = provider([msg(SimpleNamespace(type="tool_use"))])          # no id / name / input / model_dump
        e = self.fails(p, "agent error")
        self.assertAlmostEqual(e.cost_usd, turn_cost())

    def test_stopped_without_map(self):
        p, fc = provider([msg(Blk(type="text", text="done"), stop="end_turn")])
        e = self.fails(p, "no_map")
        self.assertAlmostEqual(e.cost_usd, turn_cost())

    def test_guard_says_no(self):
        g = Guard(stop_after=1)
        p, fc = provider(good_script(self.img), turn_guard=g)
        e = self.fails(p, "agent error: RuntimeError")
        self.assertEqual(fc.calls, 1)
        self.assertAlmostEqual(e.cost_usd, turn_cost())

    def test_errors_never_carry_the_key(self):
        def bad_factory(key):
            raise ValueError(key)
        p = AgentMapProvider(env=ENV, client_factory=bad_factory)
        e = self.fails(p, "client: ValueError")
        self.assertNotIn(KEY, str(e))

    def test_from_settings(self):
        s = Settings(auto_map_provider="agent", auto_map_est_usd=0.8, map_timeout_s=200)
        p = make_map_provider("agent", s)
        self.assertEqual((p.max_usd, p.timeout_s, p.service), (0.8, 195.0, "anthropic_opus"))

    def test_agent_defaults(self):
        s = Settings.from_env({"RULER_ENV": "test", "AUTO_MAP_PROVIDER": "agent"})
        self.assertEqual((s.map_timeout_s, s.auto_map_est_usd), (300.0, 1.5))
        f = Settings.from_env({"RULER_ENV": "test", "AUTO_MAP_PROVIDER": "fake"})
        self.assertEqual((f.map_timeout_s, f.auto_map_est_usd), (180.0, 1.0))
        o = Settings.from_env({"RULER_ENV": "test", "AUTO_MAP_PROVIDER": "agent", "MAP_TIMEOUT_S": "240", "AUTO_MAP_EST_USD": "2"})
        self.assertEqual((o.map_timeout_s, o.auto_map_est_usd), (240.0, 2.0))
        p = make_map_provider("agent", s)
        self.assertEqual((p.max_usd, p.timeout_s), (1.5, 295.0))


class TestAgentJobs(ApiCase):
    def job(self, script, est=1.0):
        fc = FakeClient(script)
        p = make_map_provider("agent", Settings(auto_map_est_usd=est))          # cap = the reservation
        p.env, p.client_factory, p.sleep = ENV, (lambda k: fc), (lambda s: None)
        self.make(provider=p, est=est)
        r = self.auto_map(self.photo()["photo_id"])
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        return self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()

    def test_job_done_settled_at_real_cost(self):
        j = self.job(good_script(synthetic_kitchen()))
        self.assertEqual(j["status"], "done", j)
        self.assertEqual(j["result"]["fronts"], 8)
        [row] = self.guard.rows()
        self.assertEqual(row.status, "settled")
        self.assertAlmostEqual(row.actual_usd, 2 * turn_cost())
        self.assertEqual(row.service, "anthropic_opus")

    def test_job_refusal_settled_failed_with_cost(self):
        j = self.job([msg(Blk(type="text", text="no"), stop="refusal")])
        self.assertEqual((j["status"], j["error"]["reason"]), ("failed", "PROVIDER_DOWN"))
        [row] = self.guard.rows()
        self.assertEqual(row.status, "failed")
        self.assertAlmostEqual(row.actual_usd, turn_cost())
        self.assertEqual(self.a.get("/api/v1/me").json()["limits"]["maps_left_today"], 5)   # all 5 (D-196): not counted

    def test_job_cap_from_reservation(self):
        j = self.job(good_script(synthetic_kitchen()), est=0.1)          # reservation < one turn's estimate
        self.assertEqual((j["status"], j["error"]["reason"]), ("failed", "PROVIDER_DOWN"), j)
        [row] = self.guard.rows()
        self.assertEqual((row.status, row.actual_usd), ("failed", 0.0))


if __name__ == "__main__":
    unittest.main()
