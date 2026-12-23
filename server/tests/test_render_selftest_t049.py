"""T-049: render self-test follow-ups (after T-046).

- A failed start-up self-test is tried again with backoff (30 s doubling, capped at 10 min); render stays off (fail
  closed) between tries and turns on at the first pass; each try is logged.
- After the first pass one full-size synthetic render is timed and logged with its headroom to the render timeout
  (WARNING under 2x); log only, it never turns the renderer off.
- The open /health shows render {available, reason: RENDER_OFF} only: no internal reason code (no `detail`), also in
  the OpenAPI file.
Stand-in renders only (synthetic, $0).
"""
import json
import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import render_selftest  # noqa: E402
from cloud.providers import RenderTimeout, YuvalRenderEngine  # noqa: E402
from tests.asgi_client import Client  # noqa: E402
from tests.test_cloud_api import ApiCase  # noqa: E402
from tests.test_render_selftest_t046 import ReadyGate, broken_render, good_render  # noqa: E402

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FlakyRender:
    """Fails the first `fails` calls, then renders; counts calls and records the engine's state at each call."""

    def __init__(self, engine, fails):
        self.engine, self.fails, self.calls, self.states = engine, fails, 0, []
        self.lock = threading.Lock()

    def __call__(self, img, mp, color):
        with self.lock:
            self.calls += 1
            self.states.append((self.engine.ready, self.engine.self_test_state))
            n = self.calls
        if n <= self.fails:
            return broken_render(img, mp, color)
        return good_render(img, mp, color)


def fast_engine(timing=None):
    e = YuvalRenderEngine(30.0, ReadyGate())
    e.RETRY_FIRST_S, e.RETRY_MAX_S, e.TIMING_SIZE = 0.01, 0.04, timing
    return e


class TestRetryBackoff(unittest.TestCase):
    def test_delays_30s_doubling_capped_at_10_min(self):
        e = YuvalRenderEngine(90.0, ReadyGate())
        self.assertEqual([e.retry_delay(n) for n in range(1, 9)], [30, 60, 120, 240, 480, 600, 600, 600])

    def test_retries_until_pass_and_stays_off_between_tries(self):
        e = fast_engine()
        r = FlakyRender(e, fails=3)
        e.render = r
        with self.assertLogs("ruler.engine.render_selftest", level="INFO") as cm:
            e.start()
            e.join(30)
        self.assertTrue(e.ready)
        self.assertEqual((r.calls, e.self_test_tries), (4, 4))
        self.assertTrue(all(not ready for ready, _ in r.states))          # fail closed during every try
        out = "\n".join(cm.output)
        self.assertEqual(out.count("render self-test FAIL SELF_TEST_ERROR"), 3)
        for n in (1, 2, 3):
            self.assertIn(f"render self-test try {n} failed (SELF_TEST_ERROR)", out)
        self.assertIn("render self-test PASS", out)

    def test_off_between_tries_on_health(self):
        e = YuvalRenderEngine(30.0, ReadyGate())
        e.RETRY_FIRST_S, e.RETRY_MAX_S, e.TIMING_SIZE = 30.0, 30.0, None    # a long wait: we look during it
        e.render = broken_render
        with self.assertLogs("ruler.engine.render_selftest", level="WARNING") as cm:
            e.start()
            for _ in range(500):
                if any("try 1 failed" in line for line in cm.output):
                    break
                time.sleep(0.01)
            self.assertFalse(e.ready)
            self.assertEqual(e.self_test_state, "fail")
            self.assertEqual(e.not_ready_code, "SELF_TEST_ERROR")
            e.stop()
            e.join(5)
        self.assertIn("next try in 30 s", "\n".join(cm.output))
        self.assertEqual(e.self_test_tries, 1)

    def test_stop_ends_the_loop(self):
        e = fast_engine()
        e.render = broken_render
        with self.assertLogs("ruler.engine.render_selftest", level="WARNING"):
            e.start()
            time.sleep(0.1)
            e.stop()
            e.join(5)
        self.assertFalse(e._thread.is_alive())
        self.assertFalse(e.ready)


class TestTiming(unittest.TestCase):
    def test_full_size_timing_logged_once_before_pass(self):
        e = fast_engine(timing=(1800, 1200))
        sizes, states = [], []

        def rec(img, mp, color):
            sizes.append(img.shape[:2])
            states.append(e.self_test_state)
            return good_render(img, mp, color)
        e.render = rec
        with self.assertLogs("ruler.engine.render_selftest", level="INFO") as cm:
            e.start()
            e.join(30)
            e.run_self_test()                                             # a later pass: no second timing render
        self.assertTrue(e.ready)
        self.assertEqual(sizes, [(600, 900), (1200, 1800), (600, 900)])
        self.assertEqual(states[1], "running")                            # timed before the state turns to pass
        self.assertEqual(e.timing["size"], [1800, 1200])
        self.assertIn("render timing 1800x1200:", "\n".join(cm.output))

    def test_headroom_under_2x_warns(self):
        def slow(img, mp, color):
            time.sleep(0.06)
            return good_render(img, mp, color)
        with self.assertLogs("ruler.engine.render_selftest", level="WARNING") as cm:
            t = render_selftest.time_full_size(slow, 0.1, (180, 120))
        self.assertIsNone(t["code"])
        self.assertLess(t["headroom"], 2.0)
        self.assertIn("raise RENDER_TIMEOUT_S", "\n".join(cm.output))

    def test_timing_failure_is_log_only(self):
        def timeout(img, mp, color):
            if img.shape[1] == 1800:
                raise RenderTimeout("render timed out")
            return good_render(img, mp, color)
        e = fast_engine(timing=(1800, 1200))
        e.render = timeout
        with self.assertLogs("ruler.engine.render_selftest", level="INFO") as cm:
            self.assertTrue(e.run_self_test())
        self.assertTrue(e.ready)
        self.assertEqual(e.timing["code"], "TIMEOUT")
        self.assertIn("render timing 1800x1200: failed TIMEOUT", "\n".join(cm.output))


class TestHealthShape(ApiCase):
    def test_render_has_no_internal_code(self):
        for render, state in ((broken_render, "fail"), (None, "waiting")):
            with self.subTest(state=state):
                eng = YuvalRenderEngine(30.0, ReadyGate())
                eng.TIMING_SIZE = None
                if render is not None:
                    eng.render = render
                    with self.assertLogs("ruler.engine.render_selftest", level="ERROR"):
                        eng.run_self_test()
                self.make(renderer=eng)
                body = Client(self.app).get("/api/v1/health").json()
                self.assertEqual(body["render"], {"available": False, "reason": "RENDER_OFF", "paused_until": None})
                self.assertNotIn("SELF_TEST", json.dumps(body))
                self.assertNotIn("ASSETS_", json.dumps(body))

    def test_openapi_render_is_a_plain_service_state(self):
        with open(os.path.join(SERVER, "openapi", "v1.json"), encoding="utf-8") as fh:
            spec = json.load(fh)
        schemas = spec["components"]["schemas"]
        self.assertNotIn("RenderState", schemas)
        ref = json.dumps(schemas["Health"]["properties"]["render"])
        self.assertIn("#/components/schemas/ServiceState", ref)
        self.assertNotIn("detail", schemas["ServiceState"]["properties"])


if __name__ == "__main__":
    unittest.main()
