"""T-059: a failed render-asset download at start-up is tried again with the self-test's backoff (30 s doubling,
capped at 10 min), so a short Storage outage no longer keeps the renderer off until the next restart. The renderer
stays off (fail closed) between tries; each failed try logs one line with its code only (no key, URL or folder).
Codes a new try can't fix (no storage settings, a bad manifest, a missing or mismatching file) are not retried.
$0, no network: the fake Storage API of tests/test_render_assets.py and stand-in renders (synthetic).
"""
import os
import sys
import threading
import unittest

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import render_assets as ra  # noqa: E402
from cloud.providers import YuvalRenderEngine  # noqa: E402
from tests.test_render_assets import KEY, URL, Base, FakeBucket  # noqa: E402
from tests.test_render_selftest_t046 import good_render  # noqa: E402


class FlakyBucket(FakeBucket):
    """The fake bucket whose first `fails` GETs of `key` raise a connection error (a short outage)."""

    def __init__(self, key_name, fails):
        super().__init__()
        self.key_name, self.fails, self.lock = key_name, fails, threading.Lock()

    def handle(self, req: httpx.Request) -> httpx.Response:
        if req.method == "GET" and req.url.path.endswith("/" + self.key_name):
            with self.lock:
                if self.fails > 0:
                    self.fails -= 1
                    self.calls.append(("GET", self.key_name))
                    raise httpx.ConnectError("boom")
        return super().handle(req)


class RecordingStop:
    """Stands in for the engine's stop event: records each wait (seconds) and never blocks."""

    def __init__(self):
        self.delays, self._set = [], False

    def wait(self, s):
        self.delays.append(s)
        return self._set

    def is_set(self):
        return self._set

    def set(self):
        self._set = True


class TestAssetRetry(Base):
    def engine(self, bucket=None, fetch="storage"):
        b = bucket or self.bucket
        gate = ra.RenderAssets(str(self.dest), ra.StorageFetcher(URL, KEY, transport=b.transport())
                               if fetch == "storage" else None)
        e = YuvalRenderEngine(30.0, gate)
        e.TIMING_SIZE, e._stop = None, RecordingStop()
        states = []
        def render(img, mp, color):                          # the self-test's render: record the gate's state
            states.append(gate.ready)
            return good_render(img, mp, color)
        e.render = render
        return e, gate, states

    def run_engine(self, e, *loggers):
        with self.assertLogs("ruler.engine.render_assets", level="INFO") as cm:
            e.start()
            e.join(30)
        self.assertFalse(e._thread.is_alive())
        text = "\n".join(cm.output)
        for secret in (KEY, URL, "fake-assets", str(self.dest), str(self.tmp)):
            self.assertNotIn(secret, text)                    # codes only: no key, URL or local folder
        return text

    def test_download_outage_retried_with_backoff_until_ready(self):
        b = FlakyBucket("colors/library.json", fails=3)
        b.fill(self.src)
        e, gate, states = self.engine(b)
        text = self.run_engine(e)
        self.assertTrue(gate.ready)
        self.assertTrue(e.ready)                               # assets, then the self-test passed
        self.assertEqual(e._stop.delays, [30.0, 60.0, 120.0])  # the self-test's backoff (T-049)
        self.assertEqual(e.assets_tries, 3)
        self.assertEqual(e.self_test_tries, 1)                 # the self-test ran once, after the assets were ready
        self.assertEqual(states, [True])
        for n in (1, 2, 3):
            self.assertIn(f"render assets try {n} failed (ASSETS_DOWNLOAD_FAILED) – renderer off (RENDER_OFF), "
                          f"next try in {30 * 2 ** (n - 1)} s", text)
        self.assertIn("render assets ready", text)
        self.assertEqual(self.leftovers(), [])                 # no partial folder from the failed tries

    def test_backoff_caps_at_ten_minutes(self):
        b = FlakyBucket(ra.MANIFEST_KEY, fails=8)
        b.fill(self.src)
        e, gate, _ = self.engine(b)
        self.run_engine(e)
        self.assertEqual(e._stop.delays, [30, 60, 120, 240, 480, 600, 600, 600])
        self.assertTrue(e.ready)

    def test_manifest_missing_retried_upload_writes_it_last(self):
        manifest = self.bucket.objects.pop(ra.MANIFEST_KEY)
        e, gate, _ = self.engine()
        real_wait = e._stop.wait
        def wait(s):                                           # the upload finishes during the first wait
            self.bucket.objects[ra.MANIFEST_KEY] = manifest
            return real_wait(s)
        e._stop.wait = wait
        text = self.run_engine(e)
        self.assertIn("render assets try 1 failed (ASSETS_MANIFEST_MISSING)", text)
        self.assertTrue(e.ready)

    def test_render_off_between_tries(self):
        b = FlakyBucket("colors/library.json", fails=1)
        b.fill(self.src)
        e, gate, _ = self.engine(b)
        seen = []
        real_wait = e._stop.wait
        def wait(s):
            seen.append((e.ready, e.not_ready_code))
            return real_wait(s)
        e._stop.wait = wait
        self.run_engine(e)
        self.assertEqual(seen, [(False, "ASSETS_DOWNLOAD_FAILED")])
        self.assertTrue(e.ready)

    def test_stop_ends_the_retries(self):
        b = FlakyBucket("colors/library.json", fails=99)
        b.fill(self.src)
        e, gate, states = self.engine(b)
        e._stop.set()
        self.run_engine(e)
        self.assertEqual(e.assets_tries, 1)
        self.assertFalse(e.ready)
        self.assertEqual(states, [])                           # the self-test never ran

    def test_codes_a_new_try_cant_fix_are_not_retried(self):
        cases = {
            "ASSETS_HASH_MISMATCH": lambda: self.bucket.objects.__setitem__("colors/library.json", b"{}"),
            "ASSETS_FILE_MISSING": lambda: self.bucket.objects.pop("materials/AC01/slab.png"),
            "ASSETS_MANIFEST_INVALID": lambda: self.bucket.objects.__setitem__(ra.MANIFEST_KEY, b"not json"),
        }
        for code, spoil in cases.items():
            with self.subTest(code):
                self.bucket = FakeBucket()
                self.bucket.fill(self.src)
                spoil()
                e, gate, states = self.engine()
                text = self.run_engine(e)
                self.assertEqual((gate.code, e.assets_tries, e._stop.delays, states), (code, 0, [], []))
                self.assertNotIn("try 1 failed", text)
                self.assertFalse(e.ready)
        e, gate, states = self.engine(fetch=None)              # no storage settings
        self.run_engine(e)
        self.assertEqual((gate.code, e.assets_tries, e._stop.delays), ("ASSETS_NO_STORAGE", 0, []))

    def test_retry_codes(self):
        self.assertEqual(ra.RETRY_CODES, {"ASSETS_DOWNLOAD_FAILED", "ASSETS_DISK_ERROR", "ASSETS_MANIFEST_MISSING",
                                          "ASSETS_ERROR"})


if __name__ == "__main__":
    unittest.main()
