"""T-021 (D-172 stage 1): the agent map through the budget relay – all $0, no network.

Checks: with RULER_RELAY the client goes to RULER_RELAY/anthropic with api_key "relay", the x-ruler-task header
(RULER_TASK, else the auto-map name) and max_retries 0, and the key variable is never read; without it the key path
is exactly as before; `ready` with the relay alone; the relay's 402 (error.type "ruler_relay") is a budget stop:
one request, no retry, "agent stopped: relay_budget", $0 booked, the relay's text not logged; any other 402 stays an
ordinary rejection.
"""
import json
import logging
import os
import sys
import unittest
from unittest import mock

import anthropic
import httpx
import httpx2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import ai_provider  # noqa: E402
from cloud.ai_provider import AgentMapProvider  # noqa: E402
from cloud.providers import NotConfigured, ProviderError  # noqa: E402
from tests import test_ai_provider as T  # noqa: E402 – helpers only (module import: its tests are not re-run)

RELAY = "https://relay.test/"
RELAY_TEXT = "Daily limit $15 reached (synthetic test text)"
RELAY_BODY = {"type": "error", "error": {"type": "ruler_relay", "message": RELAY_TEXT}}
REAL_ANTHROPIC = anthropic.Anthropic


class Env(dict):
    """A fake environment that records every variable read."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.reads = []

    def get(self, k, default=None):
        self.reads.append(k)
        return super().get(k, default)

    def __getitem__(self, k):
        self.reads.append(k)
        return super().__getitem__(k)

    def __contains__(self, k):
        self.reads.append(k)
        return super().__contains__(k)


class Recorder:
    """Stands in for anthropic.Anthropic: records the constructor arguments, returns a scripted fake client."""

    def __init__(self, client):
        self.client, self.calls = client, []

    def __call__(self, **kw):
        self.calls.append(kw)
        return self.client


def status_402(body):
    req = httpx.Request("POST", "https://relay.test/anthropic/v1/messages")
    return anthropic.APIStatusError("x", response=httpx.Response(402, request=req), body=body)


class TestRelaySwitch(unittest.TestCase):
    def setUp(self):
        self.img = T.synthetic_kitchen()

    def run_map(self, env, script):
        rec = Recorder(T.FakeClient(script))
        p = AgentMapProvider(env=env, sleep=lambda s: None)
        with mock.patch("anthropic.Anthropic", rec):
            r = p.auto_map(self.img, T.CONSENT)
        return r, rec

    def test_relay_client_and_no_key_read(self):
        env = Env({"RULER_RELAY": RELAY, "ANTHROPIC_API_KEY": T.KEY})
        r, rec = self.run_map(env, T.good_script(self.img))
        self.assertEqual(rec.calls, [{"base_url": "https://relay.test/anthropic", "api_key": "relay",
                                      "default_headers": {"x-ruler-task": "ruler-app-auto-map"}, "max_retries": 0}])
        self.assertEqual(len(r.map["fronts"]), 8)
        self.assertAlmostEqual(r.cost_usd, 2 * T.turn_cost())             # our own meter still counts the turns
        self.assertNotIn("ANTHROPIC_API_KEY", env.reads)
        env.reads.clear()
        self.assertTrue(AgentMapProvider(env=env).ready)
        self.assertNotIn("ANTHROPIC_API_KEY", env.reads)

    def test_relay_task_override(self):
        env = Env({"RULER_RELAY": "https://relay.test", "RULER_TASK": "t021-check"})
        _r, rec = self.run_map(env, T.good_script(self.img))
        self.assertEqual(rec.calls[0]["default_headers"], {"x-ruler-task": "t021-check"})
        self.assertEqual(rec.calls[0]["base_url"], "https://relay.test/anthropic")

    def test_relay_factory_gets_no_key(self):
        got = []
        fc = T.FakeClient(T.good_script(self.img))

        def factory(key, **kw):
            got.append((key, kw))
            return fc
        p = AgentMapProvider(env=Env({"RULER_RELAY": RELAY, "ANTHROPIC_API_KEY": T.KEY}), client_factory=factory,
                             sleep=lambda s: None)
        p.auto_map(self.img, T.CONSENT)
        self.assertEqual(got, [(None, {"relay": RELAY, "task": "ruler-app-auto-map"})])

    def test_no_relay_key_path_unchanged(self):
        env = Env({"ANTHROPIC_API_KEY": T.KEY})
        _r, rec = self.run_map(env, T.good_script(self.img))
        self.assertEqual(rec.calls, [{"api_key": T.KEY, "max_retries": 0}])

    def test_default_client_real_sdk(self):
        c = ai_provider._default_client(None, relay=RELAY, task="t021-check")     # built only, nothing sent
        self.assertEqual(str(c.base_url), "https://relay.test/anthropic/")
        self.assertEqual((c.api_key, c.max_retries), ("relay", 0))
        self.assertEqual(c.default_headers.get("x-ruler-task"), "t021-check")
        k = ai_provider._default_client(T.KEY)
        self.assertEqual((k.api_key, k.max_retries), (T.KEY, 0))
        self.assertNotIn("relay.test", str(k.base_url))
        self.assertIsNone(k.default_headers.get("x-ruler-task"))

    def test_ready(self):
        self.assertTrue(AgentMapProvider(env={"RULER_RELAY": RELAY}).ready)
        self.assertTrue(AgentMapProvider(env={"ANTHROPIC_API_KEY": T.KEY}).ready)
        self.assertFalse(AgentMapProvider(env={}).ready)
        self.assertFalse(AgentMapProvider(env={"RULER_TASK": "x", "RULER_RELAY": ""}).ready)
        with self.assertRaises(NotConfigured):
            AgentMapProvider(env={"RULER_TASK": "x"}, client_factory=lambda key: None).auto_map(self.img, T.CONSENT)

    def test_relay_402_through_the_sdk_is_a_budget_stop(self):
        """The real SDK client over a fake transport: one request, the relay's 402, no retry, $0."""
        seen = []

        def handler(request):
            seen.append(request)
            return httpx2.Response(402, json=RELAY_BODY)

        def real_with_transport(**kw):
            return REAL_ANTHROPIC(http_client=httpx2.Client(transport=httpx2.MockTransport(handler)), **kw)

        g = T.Guard()
        p = AgentMapProvider(env=Env({"RULER_RELAY": RELAY, "RULER_TASK": "t021-check"}), turn_retries=3,
                             turn_guard=g, sleep=lambda s: None)
        with mock.patch("anthropic.Anthropic", real_with_transport), \
                self.assertLogs("ruler.engine.ai", logging.INFO) as logs, \
                self.assertRaises(ProviderError) as cm:
            p.auto_map(self.img, T.CONSENT)
        self.assertEqual(str(cm.exception), "agent stopped: relay_budget")
        self.assertEqual(cm.exception.cost_usd, 0.0)
        self.assertEqual(len(seen), 1)                                      # no retry (ours or the SDK's)
        rq = seen[0]
        self.assertEqual(str(rq.url), "https://relay.test/anthropic/v1/messages")
        self.assertEqual(rq.headers.get("x-ruler-task"), "t021-check")
        self.assertNotIn(T.KEY, json.dumps(dict(rq.headers)))
        self.assertIsNone(rq.headers.get("origin"))
        self.assertIsNone(rq.headers.get("referer"))
        self.assertEqual(g.after_calls, [])                                 # nothing booked for the refused turn
        out = "\n".join(logs.output)
        self.assertIn("relay_budget", out)
        self.assertNotIn("Daily limit", out)
        self.assertNotIn(RELAY_TEXT, str(cm.exception))

    def test_relay_402_fake_client_after_a_paid_turn(self):
        script = [T.msg(T.tool("view", {"x0": 0, "y0": 0, "x1": 100, "y1": 100})), status_402(RELAY_BODY)]
        fc = T.FakeClient(script)
        p = AgentMapProvider(env={"RULER_RELAY": RELAY}, client_factory=lambda key, **kw: fc, turn_retries=3,
                             sleep=lambda s: None)
        with self.assertRaises(ProviderError) as cm:
            p.auto_map(self.img, T.CONSENT)
        self.assertEqual(str(cm.exception), "agent stopped: relay_budget")
        self.assertEqual(fc.calls, 2)                                       # the refused turn sent once
        self.assertAlmostEqual(cm.exception.cost_usd, T.turn_cost())        # only the answered turn costs

    def test_other_402_unchanged(self):
        for body in (None, {"type": "error", "error": {"type": "billing_error", "message": "x"}}, {"error": "x"}):
            fc = T.FakeClient([status_402(body)] + T.good_script(self.img))
            p = AgentMapProvider(env={"RULER_RELAY": RELAY}, client_factory=lambda key, **kw: fc, turn_retries=3,
                                 sleep=lambda s: None)
            with self.assertRaises(ProviderError) as cm:
                p.auto_map(self.img, T.CONSENT)
            self.assertEqual(str(cm.exception), "agent stopped: api_error")
            self.assertEqual((fc.calls, cm.exception.cost_usd), (1, 0.0))


if __name__ == "__main__":
    unittest.main()
