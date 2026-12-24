"""T-046: every production render failed (ModuleNotFoundError in the render process, hidden as a bare RuntimeError).

- The render process gets an absolute import path with the server folder first (`child_sys_path`), so a parent whose
  sys.path holds "" (the `uvicorn` console script in the Docker image) still renders.
- Failures are diagnosable without customer data: the child answers type + last frame + our innermost frame (+ the
  module of an import error), never the message; the parent logs it; the job runner logs type + code location and,
  for a RuntimeError of our own code, the message with paths scrubbed.
- Start-up self-test: with the asset gate the renderer is ready (health render.available) only after one render of a
  built-in synthetic kitchen passed the full path and the bleed assert. Synthetic images only, $0.
"""
import logging
import os
import sys
import time
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import diag, render_selftest  # noqa: E402
from cloud.diag import SERVER_DIR, describe, scrub  # noqa: E402
from cloud.providers import (RenderChildFailed, RenderTimeout, YuvalRenderEngine, _run_child,  # noqa: E402
                             child_failure_text, child_sys_path)
from cloud.render_child import failure  # noqa: E402
from tests.test_cloud_api import ApiCase, rid  # noqa: E402
from tests.asgi_client import Client  # noqa: E402
# T-064: the render-process targets live in their own module, always imported as `tests.render_children_t046`, so the
# child is handed the same module name however this file was loaded (`discover -s tests` loads it as a top-level
# module, and the absolute tests folder on sys.path would let the child import that name without the server folder)
from tests.render_children_t046 import child_bad_import, child_ok, child_raises  # noqa: E402


class ReadyGate:
    """Stand-in for cloud/render_assets.RenderAssets: already ready, no extra environment."""
    ready, code, path, state = True, None, None, "ready"

    def load(self):
        return True

    def child_env(self):
        return {}


class FailedGate(ReadyGate):
    ready, code, state = False, "ASSETS_HASH_MISMATCH", "unavailable"

    def load(self):
        return False


def uvicorn_like_path():
    """sys.path as the `uvicorn` console script has it in the image: "" and no absolute server folder."""
    srv = os.path.normcase(SERVER_DIR)
    return [""] + [p for p in sys.path if p and os.path.normcase(os.path.abspath(p)) != srv]


class TestChildImportPath(unittest.TestCase):
    def test_relative_entries_become_absolute_server_first(self):
        cwd = os.path.join(os.sep, "app", "server") if os.name != "nt" else "C:\\app\\server"
        out = child_sys_path(["", "lib", os.path.join(cwd, "lib"), cwd], cwd=cwd)
        self.assertEqual(out[0], SERVER_DIR)
        self.assertTrue(all(os.path.isabs(p) for p in out))
        self.assertIn(os.path.join(cwd, "lib"), out)
        self.assertEqual(len(out), len({os.path.normcase(p) for p in out}))      # "lib" and cwd/lib once

    def test_render_process_imports_with_a_uvicorn_like_parent_path(self):
        """The production failure: parent sys.path = "" + site, child runs in its temp folder."""
        with mock.patch.object(sys, "path", uvicorn_like_path()):
            r = _run_child(child_ok, None, time.monotonic() + 60)
        self.assertEqual(r["engine"], "ok")

    def test_without_the_fix_the_child_cannot_import(self):
        """Proof of the cause: the same parent path handed over as-is (the old code) → ModuleNotFoundError."""
        with mock.patch.object(sys, "path", uvicorn_like_path()), \
                mock.patch("cloud.providers.child_sys_path", lambda: list(sys.path)), \
                self.assertLogs("ruler.engine.render", level="ERROR") as cm:
            with self.assertRaises(RenderChildFailed) as ctx:
                _run_child(child_ok, None, time.monotonic() + 60)
        self.assertIn("ModuleNotFoundError", str(ctx.exception))
        self.assertIn("module tests", str(ctx.exception))           # the module the child could not import
        self.assertIn("ModuleNotFoundError", "\n".join(cm.output))


class TestChildFailureText(unittest.TestCase):
    def test_child_reports_type_and_frame_never_the_message(self):
        with self.assertLogs("ruler.engine.render", level="ERROR") as cm:
            with self.assertRaises(RenderChildFailed) as ctx:
                _run_child(child_raises, None, time.monotonic() + 60)
        text = str(ctx.exception) + "\n".join(cm.output)
        self.assertIn("ValueError at render_children_t046.py:", text)
        self.assertIn("child_raises", text)
        for bad in ("someone", "kitchen.jpg", "board.jpg", "render-assets", "Users"):
            self.assertNotIn(bad, text)

    def test_import_error_names_the_module(self):
        with self.assertLogs("ruler.engine.render", level="ERROR"):
            with self.assertRaises(RenderChildFailed) as ctx:
                _run_child(child_bad_import, None, time.monotonic() + 60)
        self.assertIn("ModuleNotFoundError", str(ctx.exception))
        self.assertIn("module ruler_t046_no_such_module", str(ctx.exception))
        self.assertIn("child_bad_import", str(ctx.exception))

    def test_failure_payload_shape(self):
        try:
            child_raises(None)
        except ValueError as e:
            f = failure(e)
        self.assertEqual(f["type"], "ValueError")
        self.assertTrue(f["where"].startswith("render_children_t046.py:") and f["where"].endswith("child_raises"))
        self.assertEqual(f["ours"], f["where"])
        self.assertIsNone(f["module"])
        self.assertNotIn("kitchen", repr(f))
        self.assertEqual(child_failure_text("KeyError"), "KeyError")          # an older child: type name only

    def test_engine_error_text_is_scrubbed(self):
        e = YuvalRenderEngine()
        img = np.zeros((4, 4, 3), np.uint8)
        with self.assertLogs("ruler.engine.render", level="ERROR") as cm, self.assertRaises(RenderChildFailed) as ctx:
            e._checked({"error": "FileNotFoundError: /data/render-assets/materials/OAK/board.jpg"}, img)
        text = str(ctx.exception) + "\n".join(cm.output)
        self.assertIn("FileNotFoundError", text)
        self.assertIn("board.jpg", text)
        self.assertNotIn("/data", text)
        self.assertNotIn("render-assets", text)
        with self.assertLogs("ruler.engine.render", level="ERROR"), self.assertRaises(RenderChildFailed) as ctx:
            e._checked({"after_raw": None, "paint_mask": None}, img)
        self.assertIn("no image", str(ctx.exception))


class TestScrubAndDescribe(unittest.TestCase):
    def test_scrub_cuts_paths_and_urls(self):
        t = scrub("open C:\\Users\\x\\a b\\photo.jpg and /tmp/render_ab12/work.jpg via https://x.supabase.co/k?t=1")
        for bad in ("Users", "tmp", "render_ab12", "supabase", "t=1"):
            self.assertNotIn(bad, t)
        self.assertIn("work.jpg", t)
        self.assertIn("<url>", t)
        self.assertLessEqual(len(scrub("x" * 1000)), diag.MAX_TEXT)
        self.assertNotIn("\n", scrub("a\nb"))

    def test_describe_our_runtime_error_with_message(self):
        try:
            raise RuntimeError("render failed (ModuleNotFoundError at render_child.py:44 main) in /app/server/x")
        except RuntimeError as e:
            d = describe(e)
        self.assertTrue(d.startswith("RuntimeError 'render failed (ModuleNotFoundError"), d)
        self.assertIn("at test_render_selftest_t046.py:", d)
        self.assertNotIn("/app/server", d)

    def test_describe_other_errors_type_and_place_only(self):
        try:
            {}["secret-value"]
        except KeyError as e:
            d = describe(e)
        self.assertNotIn("secret-value", d)
        self.assertTrue(d.startswith("KeyError at test_render_selftest_t046.py:"), d)


def bleed_render(img, mp, color):
    out = img.copy()
    out[0, 0] = (0, 0, 0)                                  # outside every front: exterior bleed
    mask = np.zeros(img.shape[:2], bool)
    mask[200:400, 200:700] = True
    return out, mask, {}


def good_render(img, mp, color):
    mask = np.zeros(img.shape[:2], bool)
    mask[70:530, 100:700] = True                           # ~0.5 of the frame
    out = img.copy()
    out[mask] = (107, 83, 59)
    return out, mask, {}


def tiny_render(img, mp, color):
    mask = np.zeros(img.shape[:2], bool)
    mask[0:10, 0:10] = True
    return img.copy(), mask, {}


def broken_render(img, mp, color):
    raise RenderChildFailed("render failed (ModuleNotFoundError at render_child.py:44 main, module cloud)")


def slow_render(img, mp, color):
    raise RenderTimeout("render timed out")


class TestSelfTestGating(unittest.TestCase):
    def engine(self, render, gate=None):
        e = YuvalRenderEngine(30.0, gate or ReadyGate())
        e.render = render
        return e

    def test_ready_only_after_pass(self):
        e = self.engine(good_render)
        self.assertTrue(e.self_test)
        self.assertFalse(e.ready)
        self.assertEqual(e.not_ready_code, "SELF_TEST_PENDING")
        with self.assertLogs("ruler.engine.render_selftest", level="INFO") as cm:
            e.start()
            e.join(30)
        self.assertTrue(e.ready)
        self.assertIsNone(e.not_ready_code)
        self.assertIn("render self-test PASS", "\n".join(cm.output))

    def test_failures_keep_render_off_with_a_code(self):
        for render, code in ((broken_render, "SELF_TEST_ERROR"), (bleed_render, "SELF_TEST_BLEED"),
                             (tiny_render, "SELF_TEST_BAD_OUTPUT"), (slow_render, "SELF_TEST_TIMEOUT")):
            with self.subTest(code=code):
                e = self.engine(render)
                with self.assertLogs("ruler.engine.render_selftest", level="ERROR") as cm:
                    self.assertFalse(e.run_self_test())
                self.assertFalse(e.ready)
                self.assertEqual(e.not_ready_code, code)
                line = "\n".join(cm.output)
                self.assertIn(f"render self-test FAIL {code}", line)
                if code == "SELF_TEST_ERROR":                          # the reason itself is in the log line
                    self.assertIn("RenderChildFailed 'render failed (ModuleNotFoundError", line)

    def test_no_self_test_when_assets_fail(self):
        calls = []
        e = self.engine(lambda *a: calls.append(1) or good_render(*a), FailedGate())
        e.start()
        e.join(30)
        self.assertEqual(calls, [])
        self.assertFalse(e.ready)
        self.assertEqual(e.not_ready_code, "ASSETS_HASH_MISMATCH")

    def test_development_has_no_self_test(self):
        e = YuvalRenderEngine()
        self.assertFalse(e.self_test)
        self.assertTrue(e.ready)
        self.assertEqual(e.self_test_state, "off")

    def test_kitchen_is_synthetic_and_its_map_paints_the_fronts(self):
        img, mp = render_selftest.kitchen(), render_selftest.kitchen_map()
        self.assertEqual(img.shape, (render_selftest.H, render_selftest.W, 3))
        self.assertEqual(len(mp["fronts"]), 8)
        self.assertLessEqual(len(np.unique(img.reshape(-1, 3), axis=0)), 2)   # drawn rectangles only


class TestHealthFollowsSelfTest(ApiCase):
    def test_health_render_off_until_pass(self):
        eng = YuvalRenderEngine(30.0, ReadyGate())
        gate = {"go": False}

        def held(img, mp, color):
            while not gate["go"]:
                time.sleep(0.01)
            return good_render(img, mp, color)
        eng.render = held
        self.make(renderer=eng)
        eng.start()
        h = Client(self.app).get("/api/v1/health").json()
        self.assertEqual(h["render"], {"available": False, "reason": "RENDER_OFF", "paused_until": None})   # T-049
        ph = self.photo()
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(),
                                                     "color": "#112233"})
        self.assertEqual((r.status_code, r.json()["reason"]), (503, "RENDER_OFF"))
        with self.assertLogs("ruler.engine.render_selftest", level="INFO"):
            gate["go"] = True
            eng.join(30)
        h = Client(self.app).get("/api/v1/health").json()
        self.assertEqual(h["render"], {"available": True, "reason": None, "paused_until": None})

    def test_health_says_self_test_failed(self):
        eng = YuvalRenderEngine(30.0, ReadyGate())
        eng.render = broken_render
        self.make(renderer=eng)
        with self.assertLogs("ruler.engine.render_selftest", level="ERROR"):
            eng.run_self_test()
        h = Client(self.app).get("/api/v1/health").json()
        self.assertEqual(h["render"], {"available": False, "reason": "RENDER_OFF", "paused_until": None})   # T-049
        self.assertEqual(eng.not_ready_code, "SELF_TEST_ERROR")       # internal only (log / tests)


class TestJobLogsTheCause(ApiCase):
    def test_unexpected_runtime_error_is_logged_with_message_and_place(self):
        from cloud.providers import FakeRenderEngine

        class Broken(FakeRenderEngine):
            def render(self, image_bgr, map_doc, color_hex):
                raise RenderChildFailed("render failed (ModuleNotFoundError at render_child.py:44 main, module cloud) "
                                        "in /tmp/render_ipc_x/answer.pkl")
        self.make(renderer=Broken())
        ph, _ = self.mapped_photo()
        with self.assertLogs("ruler.engine.jobs", level="ERROR") as cm:
            r = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(),
                                                         "color": "#112233"})
            self.assertEqual(r.status_code, 202, r.content)
            self.drain()
        line = "\n".join(cm.output)
        self.assertIn("unexpected RenderChildFailed 'render failed (ModuleNotFoundError at render_child.py:44 main, "
                      "module cloud) in answer.pkl'", line)
        self.assertIn("at test_render_selftest_t046.py:", line)
        self.assertNotIn("/tmp", line)
        self.assertNotIn("render_ipc_x", line)
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual(j["error"]["reason"], "SERVER_ERROR")


class TestRealSelfTestThroughTheChild(unittest.TestCase):
    """The real renderer (our copy of Yuval's engine, ~15–30 s) through the render process, with the parent's path as
    the image's uvicorn has it: the self-test passes (it failed with ModuleNotFoundError before T-046)."""

    def test_real_self_test_passes_with_uvicorn_like_path(self):
        e = YuvalRenderEngine(240.0, ReadyGate())
        e.TIMING_SIZE = None                                   # T-049: the full-size timing render (~60 s here) is
        # covered with stand-ins in test_render_selftest_t049.py; this test keeps proving the self-test path only
        with mock.patch.object(sys, "path", uvicorn_like_path()), \
                self.assertLogs("ruler.engine.render_selftest", level="INFO") as cm:
            ok = e.run_self_test()
        self.assertTrue(ok, "\n".join(cm.output))
        self.assertTrue(e.ready)


if __name__ == "__main__":
    logging.basicConfig()
    unittest.main()
