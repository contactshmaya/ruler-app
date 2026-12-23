"""T-036: the renderer's assets from the private bucket `render-assets` – $0, no network (fake Storage API).

Download ok, hash mismatch, missing file, missing / bad manifest, download error, re-use on restart, atomic folder,
no key / URL / local folder in the logs, the engine starts with the renderer off-and-explained when the assets fail,
colorlib without the Formex scrape, and the upload script (dry run, --exclude-formex, production refused, manifest last).
Assets here are generated in a temp folder (tiny JSON + a drawn PNG) – never Yuval's files, never a photo.
"""
import importlib.util
import io
import json
import logging
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import unquote

import cv2
import httpx
import numpy as np

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SERVER)

from cloud import render_assets as ra  # noqa: E402
from cloud.config import DEFAULT_RENDER_ASSETS_DIR, Settings  # noqa: E402
from cloud.providers import YuvalRenderEngine, make_render_engine  # noqa: E402

_spec = importlib.util.spec_from_file_location("upload_render_assets",
                                               os.path.join(SERVER, "scripts", "upload_render_assets.py"))
upload = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(upload)

KEY = "sb_secret_TEST_ONLY_never_print_me"
URL = "https://fake-assets.supabase.test"
AGENT = os.path.join(SERVER, "vendor", "yuval", "agent")


def make_assets(root: Path, formex=True) -> Path:
    """A synthetic assets folder shaped like Yuval's delivery (colors/ + materials/)."""
    (root / "colors").mkdir(parents=True)
    lib = {"version": "test", "shades": [{"code": "AC18", "name_he": "test", "series": "Acryl", "render_hex": "#D8CFC0",
                                          "confidence": "test"}]}
    (root / "colors" / "library.json").write_text(json.dumps(lib), encoding="utf-8")
    if formex:
        (root / "colors" / "formex_web_raw.json").write_text(
            json.dumps([["Acryl", "AC18", "test", [216, 207, 192], 0, "x.jpg"]]), encoding="utf-8")
    (root / "materials" / "AC01").mkdir(parents=True)
    (root / "materials" / "AC01" / "tile.json").write_text('{"px_per_mm": 1.6}', encoding="utf-8")
    ok, png = cv2.imencode(".png", np.full((8, 8, 3), (200, 190, 180), np.uint8))      # drawn, not a photo
    (root / "materials" / "AC01" / "slab.png").write_bytes(png.tobytes())
    return root


class FakeBucket:
    """The Storage API of one private bucket: GET with the secret key only; POST stores. Records every call."""

    def __init__(self, key=KEY):
        self.key, self.objects, self.calls, self.down = key, {}, [], set()

    def transport(self):
        return httpx.MockTransport(self.handle)

    def handle(self, req: httpx.Request) -> httpx.Response:
        path = unquote(req.url.path)
        prefix = f"/storage/v1/object/{ra.BUCKET}/"
        if req.headers.get("apikey") != self.key:
            return httpx.Response(403, json={"error": "Unauthorized"})
        if not path.startswith(prefix):
            return httpx.Response(400, json={"statusCode": "404", "error": "Bucket not found"})
        key = path[len(prefix):]
        self.calls.append((req.method, key))
        if key in self.down:
            raise httpx.ConnectError("boom")
        if req.method == "GET":
            if key in self.objects:
                return httpx.Response(200, content=self.objects[key])
            return httpx.Response(400, json={"statusCode": "404", "error": "not_found"})
        if req.method == "POST":
            self.objects[key] = req.content
            return httpx.Response(200, json={"Key": f"{ra.BUCKET}/{key}"})
        return httpx.Response(405)

    def fill(self, root: Path, include_formex=True):
        doc = ra.build_manifest(root, include_formex=include_formex)
        for f in doc["files"]:
            self.objects[f["path"]] = root.joinpath(*f["path"].split("/")).read_bytes()
        self.objects[ra.MANIFEST_KEY] = ra.manifest_bytes(doc)
        return doc


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ruler-t036-"))
        self.src = make_assets(self.tmp / "src")
        self.bucket = FakeBucket()
        self.doc = self.bucket.fill(self.src)
        self.dest = self.tmp / "data" / "render-assets"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def gate(self, key=KEY):
        return ra.RenderAssets(str(self.dest), ra.StorageFetcher(URL, key, transport=self.bucket.transport()))

    def load(self, gate=None):
        g = gate or self.gate()
        with self.assertLogs("ruler.engine.render_assets", level="INFO") as cm:
            g.load()
        text = "\n".join(cm.output)
        for secret in (KEY, URL, "fake-assets", str(self.dest), str(self.tmp)):
            self.assertNotIn(secret, text)                    # no key, URL or local folder in the logs
        return g, text

    def leftovers(self):
        return sorted(p.name for p in self.dest.parent.iterdir() if p.name.startswith(".")) \
            if self.dest.parent.exists() else []


class TestDownload(Base):
    def test_download_ok(self):
        g, text = self.load()
        self.assertTrue(g.ready, text)
        self.assertIn("render assets ready: 4 files (downloaded)", text)
        for f in self.doc["files"]:
            self.assertEqual(self.dest.joinpath(*f["path"].split("/")).read_bytes(),
                             self.src.joinpath(*f["path"].split("/")).read_bytes())
        self.assertEqual((self.dest / ra.LOCAL_MANIFEST).read_bytes(), self.bucket.objects[ra.MANIFEST_KEY])
        self.assertEqual(self.leftovers(), [])                # temp folder renamed into place, nothing left beside
        self.assertEqual(g.child_env(), {"RENDER_ASSETS_DIR": str(self.dest)})

    def test_hash_mismatch(self):
        self.bucket.objects["materials/AC01/slab.png"] = self.bucket.objects["materials/AC01/slab.png"][:-1] + b"X"
        g, text = self.load()
        self.assertFalse(g.ready)
        self.assertEqual((g.state, g.code, g.path), ("unavailable", "ASSETS_HASH_MISMATCH", "materials/AC01/slab.png"))
        self.assertIn("ASSETS_HASH_MISMATCH (materials/AC01/slab.png)", text)
        self.assertFalse(self.dest.exists())                  # atomic: no partial folder
        self.assertEqual(self.leftovers(), [])

    def test_size_mismatch(self):
        self.bucket.objects["colors/library.json"] += b" "
        g, _ = self.load()
        self.assertEqual(g.code, "ASSETS_HASH_MISMATCH")
        self.assertFalse(self.dest.exists())

    def test_missing_file(self):
        del self.bucket.objects["materials/AC01/tile.json"]
        g, _ = self.load()
        self.assertEqual((g.ready, g.code, g.path), (False, "ASSETS_FILE_MISSING", "materials/AC01/tile.json"))
        self.assertFalse(self.dest.exists())
        self.assertEqual(self.leftovers(), [])

    def test_missing_manifest(self):
        del self.bucket.objects[ra.MANIFEST_KEY]
        g, _ = self.load()
        self.assertEqual((g.ready, g.code), (False, "ASSETS_MANIFEST_MISSING"))
        self.assertEqual([c for c in self.bucket.calls], [("GET", ra.MANIFEST_KEY)])
        self.assertFalse(self.dest.exists())

    def test_download_error(self):
        self.bucket.down.add("colors/library.json")
        g, text = self.load()
        self.assertEqual((g.ready, g.code, g.path), (False, "ASSETS_DOWNLOAD_FAILED", "colors/library.json"))
        self.assertFalse(self.dest.exists())
        self.bucket.down = {ra.MANIFEST_KEY}
        g, _ = self.load()
        self.assertEqual(g.code, "ASSETS_DOWNLOAD_FAILED")

    def test_wrong_key_is_a_download_error(self):
        g, _ = self.load(self.gate(key="sb_secret_WRONG_TEST_ONLY"))
        self.assertEqual((g.ready, g.code), (False, "ASSETS_DOWNLOAD_FAILED"))

    def test_no_supabase_settings(self):
        g, _ = self.load(ra.RenderAssets(str(self.dest), None))
        self.assertEqual((g.ready, g.code), (False, "ASSETS_NO_STORAGE"))

    def test_bad_manifests_refused(self):
        good = json.loads(self.bucket.objects[ra.MANIFEST_KEY])
        bad_paths = ["../etc/passwd", "/abs/x.json", "colors\\x.json", "other/x.json", "colors/.hidden",
                     "materials/../colors/library.json", "colors", ""]
        cases = [b"not json", b"[]", json.dumps({"format": 2, "files": good["files"]}).encode(),
                 json.dumps({"format": 1, "files": []}).encode(),
                 json.dumps({"format": 1, "files": [f for f in good["files"] if f["path"] != "colors/library.json"]}).encode(),
                 json.dumps({"format": 1, "files": [f for f in good["files"] if f["path"].startswith("colors/")]}).encode(),
                 json.dumps({"format": 1, "files": good["files"] + [dict(good["files"][0])]}).encode(),
                 json.dumps({"format": 1, "files": [dict(good["files"][0], sha256="abc")] + good["files"][1:]}).encode(),
                 json.dumps({"format": 1, "files": [dict(good["files"][0], size=-1)] + good["files"][1:]}).encode()]
        cases += [json.dumps({"format": 1, "files": good["files"] + [{"path": p, "size": 1, "sha256": "0" * 64}]}).encode()
                  for p in bad_paths]
        for raw in cases:
            self.bucket.objects[ra.MANIFEST_KEY] = raw
            g, _ = self.load()
            self.assertFalse(g.ready, raw)
            self.assertIn(g.code, ("ASSETS_MANIFEST_INVALID", "ASSETS_MANIFEST_INCOMPLETE"), raw)
            self.assertFalse(self.dest.exists())
            self.assertFalse((self.tmp / "data" / "etc").exists())


class TestRestart(Base):
    def test_reuse_on_restart(self):
        self.assertTrue(self.load()[0].ready)
        self.bucket.calls.clear()
        g, text = self.load()                                   # a new engine process, same folder
        self.assertTrue(g.ready)
        self.assertIn("(re-used)", text)
        self.assertEqual(self.bucket.calls, [("GET", ra.MANIFEST_KEY)])   # manifest only, no file downloaded

    def test_changed_local_file_downloads_again(self):
        self.load()
        (self.dest / "colors" / "library.json").write_text("{}", encoding="utf-8")
        self.bucket.calls.clear()
        g, text = self.load()
        self.assertTrue(g.ready)
        self.assertIn("(downloaded)", text)
        self.assertEqual((self.dest / "colors" / "library.json").read_bytes(),
                         self.bucket.objects["colors/library.json"])
        self.assertEqual(self.leftovers(), [])                  # old folder swapped out and removed

    def test_new_manifest_replaces_folder(self):
        self.load()
        (self.src / "materials" / "AC01" / "tile.json").write_text('{"px_per_mm": 2.0}', encoding="utf-8")
        self.bucket.fill(self.src)
        g, text = self.load()
        self.assertTrue(g.ready)
        self.assertIn("(downloaded)", text)
        self.assertEqual((self.dest / "materials" / "AC01" / "tile.json").read_text(encoding="utf-8"),
                         '{"px_per_mm": 2.0}')

    def test_bad_new_manifest_keeps_renderer_off_old_folder_untouched(self):
        self.load()
        before = (self.dest / ra.LOCAL_MANIFEST).read_bytes()
        (self.src / "colors" / "library.json").write_text('{"shades": []}', encoding="utf-8")
        self.bucket.fill(self.src)
        self.bucket.objects["colors/library.json"] = b'{"shades": [1]}'     # wrong bytes under the new manifest
        g, _ = self.load()
        self.assertEqual((g.ready, g.code), (False, "ASSETS_HASH_MISMATCH"))
        self.assertEqual((self.dest / ra.LOCAL_MANIFEST).read_bytes(), before)   # nothing half-replaced
        self.assertEqual(self.leftovers(), [])

    def test_formex_file_absent_from_bucket(self):
        bucket = FakeBucket()
        doc = bucket.fill(self.src, include_formex=False)
        self.assertNotIn(ra.FORMEX_RAW, [f["path"] for f in doc["files"]])
        self.bucket = bucket
        g, _ = self.load()
        self.assertTrue(g.ready)
        self.assertFalse((self.dest / "colors" / "formex_web_raw.json").exists())


class TestEngineWiring(Base):
    def test_settings_default_folder_and_no_config_error(self):
        env = {"RULER_ENV": "production", "AUTH_MODE": "supabase", "SUPABASE_URL": URL, "SUPABASE_SECRET_KEY": KEY,
               "DATA_MODE": "supabase", "SPEND_MODE": "supabase", "STORAGE_MODE": "supabase",
               "AUTO_MAP_PROVIDER": "off", "RENDER_ENGINE": "yuval", "CORS_ORIGINS": "https://app.example.test"}
        s = Settings.from_env(env)                              # T-036: starts; no RENDER_ASSETS_DIR needed
        self.assertTrue(s.downloads_render_assets)
        self.assertEqual(s.render_assets_dir, DEFAULT_RENDER_ASSETS_DIR)
        self.assertEqual(Settings.from_env({**env, "RENDER_ASSETS_DIR": "/srv/a"}).render_assets_dir, "/srv/a")
        dev = Settings(env="development", render_engine="yuval")
        self.assertFalse(dev.downloads_render_assets)          # development keeps the local Ruler copy
        self.assertEqual(dev.render_assets_dir, "")
        self.assertFalse(Settings(env="production", render_engine="off").downloads_render_assets)

    def test_engine_ready_follows_the_gate_and_passes_the_folder(self):
        g = self.gate()
        e = make_render_engine("yuval", 30.0, g)
        self.assertIsInstance(e, YuvalRenderEngine)
        self.assertFalse(e.ready)                               # not loaded yet: RENDER_OFF
        self.assertEqual(e.not_ready_code, "ASSETS_LOADING")
        self.load(g)
        self.assertFalse(e.ready)                               # T-046: assets ready, self-test not yet run
        self.assertEqual(e.not_ready_code, "SELF_TEST_PENDING")
        e.self_test_state = "pass"                              # (the self-test itself: tests/test_render_selftest_t046.py)
        self.assertTrue(e.ready)
        self.assertEqual(e.child_extra_env(), {"RENDER_ASSETS_DIR": str(self.dest)})
        self.assertTrue(make_render_engine("yuval").ready)      # development: no gate
        self.assertEqual(make_render_engine("yuval").child_extra_env(), {})

    def test_engine_starts_health_green_render_off_when_assets_fail(self):
        from cloud.api import create_app
        from tests.asgi_client import Client
        del self.bucket.objects[ra.MANIFEST_KEY]
        g = self.gate()
        s = Settings(env="test", app_tz="+02:00", default_user_tz="+02:00",
                     local_storage_dir=str(self.tmp / "store"), render_engine="yuval")
        app = create_app(s, render_engine=YuvalRenderEngine(30.0, g))
        self.assertIs(app.state.render_assets, g)
        with self.assertLogs("ruler.engine.render_assets", level="ERROR"):
            g.start()
            g.join(30)
        self.assertEqual(g.code, "ASSETS_MANIFEST_MISSING")
        h = Client(app).get("/api/v1/health")
        self.assertEqual(h.status_code, 200)
        body = h.json()
        self.assertTrue(body["ok"])                             # the engine runs; only the renderer is off
        self.assertEqual(body["render"], {"available": False, "reason": "RENDER_OFF", "paused_until": None,
                                          "detail": "ASSETS_MANIFEST_MISSING"})     # T-046: the code, never a path
        # the render routes answer 503 RENDER_OFF while render_engine.ready is False (tests/test_cloud_api.py
        # test_render_input_checks proves the route with an own photo)

    def test_create_app_builds_the_gate_in_production_like_settings(self):
        """create_app makes the gate itself when the settings say so (staging here: no CORS / invite rules)."""
        from cloud import api
        s = Settings(env="staging", auth_mode="supabase", render_engine="yuval", render_assets_dir=str(self.dest),
                     supabase_url=URL, supabase_secret_key=KEY, invites="off", cors_origins=("https://a.test",),
                     local_storage_dir=str(self.tmp / "store"))
        self.assertTrue(s.downloads_render_assets)
        app = api.create_app(s, supabase_transport=self.bucket.transport())
        g = app.state.render_assets
        self.assertIsInstance(g, ra.RenderAssets)
        eng = app.state.runner.render_engine
        self.assertFalse(eng.ready)
        self.assertTrue(eng.self_test)                          # T-046: the gate brings the start-up self-test
        self.load(g)
        self.assertFalse(eng.ready)                             # ... and health stays RENDER_OFF until it passed
        eng.self_test_state = "pass"
        self.assertTrue(eng.ready)


class TestNoUrlsInAnyLog(Base):
    """T-036 QA blocker 1: capture EVERY logger at the root (as cloud_app's basicConfig INFO would print them) during
    an asset download and a plain Supabase call: no project URL, bucket URL, object path or key in any line."""

    class Capture(logging.Handler):
        def __init__(self):
            super().__init__(logging.DEBUG)
            self.lines = []

        def emit(self, record):
            self.lines.append(f"{record.name} {record.getMessage()}")

    def capture(self, fn):
        root = logging.getLogger()
        h, level = self.Capture(), root.level
        root.addHandler(h)
        root.setLevel(logging.DEBUG)
        try:
            fn()
        finally:
            root.removeHandler(h)
            root.setLevel(level)
        return "\n".join(h.lines)

    def work(self):
        from cloud.supabase import SupabaseClient, SupabaseStorage
        self.gate().load()                                          # asset download (5 GETs)
        rest = httpx.MockTransport(lambda req: httpx.Response(200, json=[]) if "/rest/" in req.url.path
                                   else httpx.Response(200, content=b"x"))
        c = SupabaseClient(URL, KEY, transport=rest)
        c.select("photos", {"user_id": "eq.11111111-1111-4111-8111-111111111111"})
        SupabaseStorage(c).get("photos", "11111111-1111-4111-8111-111111111111", "p/q/work.jpg")

    def check(self, text):
        for bad in (KEY, URL, "fake-assets", "/storage/v1", "/rest/v1", "render-assets/", "HTTP Request",
                    "11111111-1111-4111-8111-111111111111", str(self.dest)):
            self.assertNotIn(bad, text)

    def test_no_urls_at_root_level(self):
        import cloud.supabase as sb
        sb.quiet_http_logs()                                        # what cloud_app does after basicConfig(INFO)
        text = self.capture(self.work)
        self.assertIn("render assets ready", text)                  # the capture sees our own lines
        self.check(text)

    def test_capture_would_catch_httpx_lines(self):
        """Positive control: with httpx at INFO (as before the fix) the same capture finds the URL."""
        import cloud.supabase as sb
        logging.getLogger("httpx").setLevel(logging.INFO)
        try:
            text = self.capture(self.work)
        finally:
            sb.quiet_http_logs()
        self.assertIn("HTTP Request", text)
        self.assertIn("/storage/v1/object/render-assets/", text)

    def test_cloud_app_quiets_http_loggers(self):
        with open(os.path.join(SERVER, "cloud_app.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertLess(src.index("logging.basicConfig"), src.index("quiet_http_logs()"))
        import cloud.supabase as sb
        for name in ("httpx", "httpcore"):
            logging.getLogger(name).setLevel(logging.NOTSET)
        sb.quiet_http_logs()
        for name in ("httpx", "httpcore"):
            self.assertEqual(logging.getLogger(name).level, logging.WARNING)


class TestColorlibWithoutFormex(unittest.TestCase):
    """The Formex web scrape is optional: library.json alone serves load_lib / find / resolve; build() skips it."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ruler-t036-colorlib-"))
        self.root = make_assets(self.tmp, formex=False)
        if AGENT not in sys.path:
            sys.path.insert(0, AGENT)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def colorlib(self):
        with mock.patch.dict(os.environ, {"RENDER_ASSETS_DIR": str(self.root)}):
            spec = importlib.util.spec_from_file_location("colorlib_t036", os.path.join(AGENT, "colorlib.py"))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        return mod

    def test_works_without_the_scrape(self):
        self.assertFalse((self.root / "colors" / "formex_web_raw.json").exists())
        cl = self.colorlib()
        before = (self.root / "colors" / "library.json").read_bytes()
        self.assertEqual(cl.resolve("AC18")[0], "#D8CFC0")     # library shade
        self.assertEqual(cl.resolve("#123456"), ("#123456", None))
        self.assertEqual(cl.find("WAL")["render_hex"], "#8A6C59")   # built-in wood shade
        self.assertEqual(len(cl.build()["shades"]), 1)          # source skipped: library kept as it is
        self.assertEqual((self.root / "colors" / "library.json").read_bytes(), before)

    def test_build_with_neither_writes_only_the_extras(self):
        (self.root / "colors" / "library.json").unlink()
        cl = self.colorlib()
        lib = cl.build()
        self.assertEqual([e["code"] for e in lib["shades"]], list(cl.WEB_EXTRA))

    def test_build_still_uses_the_scrape_when_present(self):
        make_assets(self.tmp / "with", formex=True)
        self.root = self.tmp / "with"
        cl = self.colorlib()
        codes = [e["code"] for e in cl.build()["shades"]]
        self.assertIn("AC18", codes)
        self.assertIn("ABET-842T", codes)


class UploadBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ruler-t036-up-"))
        self.src = make_assets(self.tmp / "src")
        self.lines = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_main(self, args, env=None, storage=None):
        self.lines, self.sleeps = [], []
        code = upload.main(["--assets-dir", str(self.src), *args], env=env or {}, storage=storage,
                           out=self.lines.append, sleep=self.sleeps.append)        # T-036c: retry waits recorded
        self.text = "\n".join(self.lines)
        self.assertNotIn(KEY, self.text)
        return code

    def assert_counts_only(self):
        """T-036 QA: upload output = counts, sizes, 'hash OK', reason codes; no URL, bucket path or object path."""
        for bad in (KEY, URL, "fake-assets", "supabase", "/storage/", "render-assets/", "colors/", "materials/",
                    ".png", ".json", str(self.src)):
            self.assertNotIn(bad, self.text)


class TestUploadScript(UploadBase):
    def manifest_from_dry_run(self):
        start = next(i for i, l in enumerate(self.lines) if l.startswith("{"))
        return json.loads(self.lines[start])

    def test_dry_run_full_colors_by_default(self):
        self.assertEqual(self.run_main(["--dry-run"], env={"SUPABASE_SECRET_KEY": KEY}), 0, self.text)
        paths = [f["path"] for f in self.manifest_from_dry_run()["files"]]
        self.assertIn(ra.FORMEX_RAW, paths)                     # owner D-204: colors/ in full
        self.assertIn("is included (owner D-204", self.text)
        self.assertIn("dry run: 4 files", self.text)
        self.assertIn("nothing sent", self.text)

    def test_dry_run_exclude_formex(self):
        self.assertEqual(self.run_main(["--dry-run", "--exclude-formex"]), 0, self.text)
        doc = self.manifest_from_dry_run()
        paths = [f["path"] for f in doc["files"]]
        self.assertNotIn(ra.FORMEX_RAW, paths)
        self.assertEqual(sorted(paths), ["colors/library.json", "materials/AC01/slab.png", "materials/AC01/tile.json"])
        self.assertIn("Formex web scrape is left out (--exclude-formex)", self.text)
        self.assertEqual(ra.parse_manifest(ra.manifest_bytes(doc))[0].path, "colors/library.json")

    def test_upload_to_fake_bucket_manifest_last_then_engine_loads_it(self):
        bucket = FakeBucket()
        store = upload.SupabaseAssetStorage(URL, KEY, transport=bucket.transport())
        self.assertEqual(self.run_main(["--exclude-formex"], storage=store), 0, self.text)
        self.assertEqual(bucket.calls[-1], ("POST", ra.MANIFEST_KEY))
        self.assertNotIn(ra.FORMEX_RAW, bucket.objects)
        dest = self.tmp / "dest"
        g = ra.RenderAssets(str(dest), ra.StorageFetcher(URL, KEY, transport=bucket.transport()))
        with self.assertLogs("ruler.engine.render_assets", level="INFO"):
            self.assertTrue(g.load())

    def test_upload_output_counts_and_hash_ok_only(self):
        bucket = FakeBucket()
        store = upload.SupabaseAssetStorage(URL, KEY, transport=bucket.transport())
        self.assertEqual(self.run_main(["--exclude-formex"], storage=store), 0, self.text)
        self.assertEqual(self.lines[1:], ["uploaded 3 of 3 files (0.0 MB)", "hash OK: 3 of 3",
                                          "done: 3 files (0.0 MB) + manifest"])
        self.assert_counts_only()

    def test_failed_upload_sends_no_manifest(self):
        bucket = FakeBucket()
        bucket.down.add("materials/AC01/slab.png")
        store = upload.SupabaseAssetStorage(URL, KEY, transport=bucket.transport())
        self.assertEqual(self.run_main(["--exclude-formex"], storage=store), 1, self.text)
        self.assertIn("FAILED upload #2 of 3 (SupabaseUnavailable)", self.text)   # manifest order: library, slab, tile
        self.assertNotIn(ra.MANIFEST_KEY, bucket.objects)
        self.assert_counts_only()

    def test_read_back_mismatch_sends_no_manifest(self):
        class Corrupting(upload.SupabaseAssetStorage):
            def put(self, key, data, content_type):
                super().put(key, data + b"!" if key == "materials/AC01/tile.json" else data, content_type)
        bucket = FakeBucket()
        store = Corrupting(URL, KEY, transport=bucket.transport())
        self.assertEqual(self.run_main(["--exclude-formex"], storage=store), 1, self.text)
        self.assertIn("FAILED check #3 of 3 (ASSETS_HASH_MISMATCH)", self.text)
        self.assertIn("hash check: 1 of 3 failed – manifest NOT sent", self.text)
        self.assertNotIn(ra.MANIFEST_KEY, bucket.objects)
        self.assert_counts_only()

    def test_refusals_name_variables_never_values(self):
        prod = "https://tndwcjvgmrhxysfatpii.supabase.co"
        self.assertEqual(self.run_main([], env={"SUPABASE_URL": prod, "SUPABASE_SECRET_KEY": KEY}), 2)
        self.assertNotIn(prod, self.text)
        self.assertNotIn("tndwcjvgmrhxysfatpii", self.text)

    def test_env_by_name_and_production_refused(self):
        self.assertEqual(self.run_main([]), 2)
        self.assertIn("REFUSED: SUPABASE_URL is not set", self.text)
        self.assertEqual(self.run_main([], env={"SUPABASE_URL": "https://tndwcjvgmrhxysfatpii.supabase.co",
                                                "SUPABASE_SECRET_KEY": KEY}), 2)
        self.assertIn("production project – refused without --production", self.text)
        self.assertEqual(self.run_main(["--url-env", "MY_URL", "--key-env", "MY_KEY"], env={"MY_URL": URL}), 2)
        self.assertIn("REFUSED: MY_KEY is not set", self.text)

    def test_other_file_types_refused(self):
        (self.src / "materials" / "AC01" / "notes.txt").write_text("x", encoding="utf-8")
        self.assertEqual(self.run_main(["--dry-run"]), 2)
        self.assertIn("not a .json / .png / .jpg asset: materials/AC01/notes.txt", self.text)


class FlakyStorage:
    """In-memory storage that raises a chosen exception for the first `times` calls of one kind (put / get / manifest)."""

    def __init__(self, fail_on, times, exc=None):
        from cloud.supabase import SupabaseUnavailable
        self.objects, self.fail_on, self.left = {}, fail_on, times
        self.exc = exc or SupabaseUnavailable("down")
        self.attempts = {"put": 0, "get": 0, "manifest": 0}

    def _maybe_fail(self, kind):
        self.attempts[kind] += 1
        if kind == self.fail_on and self.left > 0:
            self.left -= 1
            raise self.exc

    def put(self, key, data, content_type):
        kind = "manifest" if key == ra.MANIFEST_KEY else "put"
        if kind == "manifest" or key == "materials/AC01/slab.png":       # #2 in manifest order (library, slab, tile)
            self._maybe_fail(kind)
        self.objects[key] = data

    def get(self, key):
        if key == "materials/AC01/slab.png":
            self._maybe_fail("get")
        return self.objects.get(key)


class TestUploadRetry(UploadBase):
    """T-036c: SupabaseUnavailable on a put / read-back is retried (3 attempts, waits 1 s + 3 s); nothing else is."""

    def go(self, store):
        return self.run_main(["--exclude-formex"], storage=store)

    def test_read_back_fails_once_then_succeeds(self):
        store = FlakyStorage("get", 1)
        self.assertEqual(self.go(store), 0, self.text)
        self.assertIn(ra.MANIFEST_KEY, store.objects)
        self.assertEqual(store.attempts["get"], 2)
        self.assertEqual(self.sleeps, [1.0])
        self.assertIn("retry 1 of 2: read-back 2 (SupabaseUnavailable)", self.text)
        self.assertIn("hash OK: 3 of 3", self.text)
        self.assert_counts_only()

    def test_put_fails_twice_then_succeeds(self):
        store = FlakyStorage("put", 2)
        self.assertEqual(self.go(store), 0, self.text)
        self.assertIn(ra.MANIFEST_KEY, store.objects)
        self.assertEqual(store.attempts["put"], 3)
        self.assertEqual(self.sleeps, [1.0, 3.0])
        self.assertIn("retry 1 of 2: upload 2 (SupabaseUnavailable)", self.text)
        self.assertIn("retry 2 of 2: upload 2 (SupabaseUnavailable)", self.text)
        self.assert_counts_only()

    def test_manifest_put_retried(self):
        store = FlakyStorage("manifest", 1)
        self.assertEqual(self.go(store), 0, self.text)
        self.assertIn(ra.MANIFEST_KEY, store.objects)
        self.assertEqual(store.attempts["manifest"], 2)
        self.assertIn("retry 1 of 2: manifest (SupabaseUnavailable)", self.text)
        self.assert_counts_only()

    def test_read_back_fails_three_times_no_manifest(self):
        store = FlakyStorage("get", 3)
        self.assertEqual(self.go(store), 1, self.text)
        self.assertEqual(store.attempts["get"], 3)
        self.assertEqual(self.sleeps, [1.0, 3.0])
        self.assertIn("FAILED check #2 of 3 (ASSETS_DOWNLOAD_FAILED SupabaseUnavailable)", self.text)
        self.assertIn("hash check: 1 of 3 failed – manifest NOT sent", self.text)
        self.assertNotIn(ra.MANIFEST_KEY, store.objects)
        self.assert_counts_only()

    def test_put_fails_three_times_no_manifest(self):
        store = FlakyStorage("put", 3)
        self.assertEqual(self.go(store), 1, self.text)
        self.assertEqual(store.attempts["put"], 3)
        self.assertIn("FAILED upload #2 of 3 (SupabaseUnavailable)", self.text)
        self.assertNotIn(ra.MANIFEST_KEY, store.objects)
        self.assert_counts_only()

    def test_manifest_fails_three_times(self):
        store = FlakyStorage("manifest", 3)
        self.assertEqual(self.go(store), 1, self.text)
        self.assertEqual(store.attempts["manifest"], 3)
        self.assertIn("FAILED manifest upload (SupabaseUnavailable) – re-run", self.text)
        self.assertNotIn(ra.MANIFEST_KEY, store.objects)

    def test_other_exception_not_retried(self):
        from cloud.supabase import SupabaseError
        for kind, exc in (("get", RuntimeError("x")), ("put", SupabaseError(500, None, "x")),
                          ("manifest", ValueError("x"))):
            with self.subTest(kind=kind):
                store = FlakyStorage(kind, 1, exc=exc)
                self.assertEqual(self.go(store), 1, self.text)
                self.assertEqual(store.attempts[kind], 1)
                self.assertEqual(self.sleeps, [])
                self.assertNotIn("retry", self.text)
                self.assertNotIn(ra.MANIFEST_KEY, store.objects)

    def test_missing_file_and_hash_mismatch_not_retried(self):
        class Missing(FlakyStorage):
            def get(self, key):
                return None if key == "colors/library.json" else super().get(key)

        class Bad(FlakyStorage):
            def get(self, key):
                return b"wrong" if key == "colors/library.json" else super().get(key)
        for cls, code in ((Missing, "ASSETS_FILE_MISSING"), (Bad, "ASSETS_HASH_MISMATCH")):
            with self.subTest(code=code):
                store = cls(None, 0)
                self.assertEqual(self.go(store), 1, self.text)
                self.assertIn(f"FAILED check #1 of 3 ({code})", self.text)
                self.assertEqual(self.sleeps, [])
                self.assertNotIn("retry", self.text)

    def test_real_client_outage_retried_then_fails(self):
        bucket = FakeBucket()
        bucket.down.add("materials/AC01/slab.png")
        store = upload.SupabaseAssetStorage(URL, KEY, transport=bucket.transport())
        self.assertEqual(self.go(store), 1, self.text)
        self.assertEqual(bucket.calls.count(("POST", "materials/AC01/slab.png")), 3)
        self.assertEqual(self.sleeps, [1.0, 3.0])
        self.assert_counts_only()


if __name__ == "__main__":
    unittest.main()
