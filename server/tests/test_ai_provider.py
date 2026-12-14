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


class FakeClient:
    """Plays a script: each item is a message (returned) or an exception (raised) for one stream call."""

    def __init__(self, script):
        self.script, self.calls, self.timeouts = list(script), 0, []
        outer = self

        class _Stream:
            def __init__(self, kw):
                self.kw = kw

            def __enter__(self):
                outer.calls += 1
                outer.timeouts.append(self.kw.get("timeout"))
                item = outer.script.pop(0)
                if isinstance(item, Exception):
                    raise item
                self.item = item
                return self

            def get_final_message(self):
                return self.item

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
            p.auto_map(self.img)
        self.assertIn(what, str(cm.exception))
        return cm.exception

    def test_map_and_real_cost(self):
        g = Guard()
        p, fc = provider(good_script(self.img), turn_guard=g)
        with self.assertLogs("ruler.engine.ai", logging.INFO) as logs:
            r = p.auto_map(self.img)
        self.assertEqual(fc.calls, 2)
        self.assertAlmostEqual(r.cost_usd, 2 * turn_cost())
        self.assertEqual(len(r.map["fronts"]), 8)
        self.assertTrue(r.info["finished"])
        self.assertEqual(r.info["turns"], 2)
        self.assertIn("light", r.map["config"])
        self.assertEqual(g.before_calls, [0.15, 0.15])
        self.assertEqual([round(x, 6) for x in g.after_calls], [turn_cost(), turn_cost()])
        self.assertNotIn(KEY, "\n".join(logs.output))
        self.assertTrue(all(t is not None and t > 0 for t in fc.timeouts))     # each request has a time limit

    def test_not_ready_without_key(self):
        p = AgentMapProvider(env={}, client_factory=lambda key: None)
        self.assertFalse(p.ready)
        with self.assertRaises(NotConfigured) as cm:
            p.auto_map(self.img)
        self.assertEqual(str(cm.exception), "ANTHROPIC_API_KEY is not set")
        self.assertTrue(AgentMapProvider(env=ENV).ready)

    def test_per_map_cap_stops_before_next_turn(self):
        p, fc = provider(good_script(self.img), max_usd=0.16, est_turn_usd=0.15)
        e = self.fails(p, "map_cap")
        self.assertEqual(fc.calls, 1)
        self.assertAlmostEqual(e.cost_usd, turn_cost())

    def test_deadline_stops_before_next_turn(self):
        p, fc = provider(good_script(self.img), timeout_s=30, min_turn_s=10, clock=Tick(step=12))
        e = self.fails(p, "deadline")
        self.assertEqual(fc.calls, 1)
        self.assertAlmostEqual(e.cost_usd, turn_cost())

    def test_turn_timeout_counted_as_charged(self):
        p, fc = provider([anthropic.APITimeoutError(request=req())], est_turn_usd=0.15)
        e = self.fails(p, "turn_timeout")
        self.assertEqual((fc.calls, e.cost_usd), (1, 0.15))

    def test_rejected_request_retried_once(self):
        script = good_script(self.img)
        p, fc = provider([status_error(529)] + script)
        r = p.auto_map(self.img)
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
        p, fc = provider([SimpleNamespace(content=[], usage=None, stop_reason="end_turn")], est_turn_usd=0.2)
        e = self.fails(p, "malformed_reply")
        self.assertEqual(e.cost_usd, 0.2)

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
        s = Settings(auto_map_provider="agent", auto_map_est_usd=0.8, map_timeout_s=300)
        p = make_map_provider("agent", s)
        self.assertEqual((p.max_usd, p.timeout_s, p.service), (0.8, 295.0, "anthropic_opus"))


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
        self.assertEqual(self.a.get("/api/v1/me").json()["limits"]["maps_left_today"], 20)

    def test_job_cap_from_reservation(self):
        j = self.job(good_script(synthetic_kitchen()), est=0.1)          # reservation < one turn's estimate
        self.assertEqual((j["status"], j["error"]["reason"]), ("failed", "PROVIDER_DOWN"), j)
        [row] = self.guard.rows()
        self.assertEqual((row.status, row.actual_usd), ("failed", 0.0))


if __name__ == "__main__":
    unittest.main()
