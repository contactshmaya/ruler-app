"""Yuval's renderer (our copy, vendor/yuval/agent) behind RENDER_ENGINE=yuval – synthetic kitchen only, $0.

The engine is slow (~15–60 s a render), so the photo is small (900 × 600, uploaded with allow_small) and every test
here renders at most once. Textures / colour library: RENDER_ASSETS_DIR (never in git); these tests use a hex colour,
which needs neither.
"""
import os
import sys
import time
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.config import ConfigError, Settings  # noqa: E402
from cloud.providers import (_YUVAL_LOCK, FakeRenderEngine, RenderTimeout, YuvalRenderEngine,  # noqa: E402
                             engine_map, hidden_mask, make_render_engine)
from engine.qa import BleedError, assert_no_bleed, exterior_bleed_pct  # noqa: E402
from engine.quads import quads  # noqa: E402
from tests.test_cloud_api import ApiCase, rid, synthetic_kitchen  # noqa: E402

W, H = 900, 600
S = W / 1800


def synthetic_map():
    """The synthetic kitchen's fronts (make_synthetic.py layout, scaled), U4 glass, B4 out of the quote."""
    def L(a, b):
        return [[a[0] * S, a[1] * S], [b[0] * S, b[1] * S]]
    lines = {"UT": L((0, 140), (1800, 140)), "UB": L((0, 520), (1800, 520)),
             "V0": L((200, 0), (200, 1200)), "V1": L((501.5, 0), (501.5, 1200)), "V2": L((801.5, 0), (801.5, 1200)),
             "V3": L((1101.5, 0), (1101.5, 1200)), "V4": L((1400, 0), (1400, 1200)),
             "BT": L((0, 680), (1800, 680)), "BB": L((0, 1060), (1800, 1060)), "BM": L((600, 861.5), (1000, 861.5)),
             "W1": L((601.5, 600), (601.5, 1100)), "W2": L((1001.5, 600), (1001.5, 1100))}
    fronts = [{"id": "U1", "kind": "door", "group": "U", "sides": ["UT", "V1", "UB", "V0"]},
              {"id": "U2", "kind": "door", "group": "U", "sides": ["UT", "V2", "UB", "V1"]},
              {"id": "U3", "kind": "door", "group": "U", "sides": ["UT", "V3", "UB", "V2"]},
              {"id": "U4", "type": "glass", "kind": "door", "group": "U", "sides": ["UT", "V4", "UB", "V3"]},
              {"id": "B1", "kind": "door", "group": "B", "sides": ["BT", "W1", "BB", "V0"]},
              {"id": "B2", "kind": "drawer", "group": "B", "sides": ["BT", "W2", "BM", "W1"]},
              {"id": "B3", "kind": "drawer", "group": "B", "sides": ["BM", "W2", "BB", "W1"]},
              {"id": "B4", "kind": "door", "group": "B", "quote": False, "sides": ["BT", "V4", "BB", "W2"]}]
    return {"lines": lines, "fronts": fronts}


def inner(poly, shape, pad=8):
    """Pixels well inside one front (away from the 3 px grow), as a mask."""
    import cv2
    m = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(m, [np.round(poly).astype(np.int32)], 1)
    return cv2.erode(m, np.ones((2 * pad + 1, 2 * pad + 1), np.uint8)).astype(bool)


class TestYuvalEngineDirect(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.img = synthetic_kitchen(W, H)
        cls.map = synthetic_map()
        cls.out, cls.mask, cls.info = YuvalRenderEngine().render(cls.img, cls.map, "#3B536B")

    def test_renders_with_zero_bleed(self):
        self.assertEqual(self.out.shape, self.img.shape)
        self.assertEqual(self.mask.shape, self.img.shape[:2])
        assert_no_bleed(self.img, self.out, self.mask)                  # raises on any exterior change
        self.assertEqual(exterior_bleed_pct(self.img, self.out, self.mask), 0.0)
        self.assertGreater(self.info["painted_px"], 0.15 * W * H)

    def test_painted_fronts_change_glass_and_unquoted_do_not(self):
        q = quads(self.map)
        diff = np.any(self.out != self.img, axis=2)
        for fid in ("U1", "U2", "U3", "B1", "B2", "B3"):
            self.assertGreater(diff[inner(q[fid], self.img.shape)].mean(), 0.9, fid)
        for fid in ("U4", "B4"):                                        # glass (owner 2026-11-29), out of quote (I6)
            m = inner(q[fid], self.img.shape)
            self.assertFalse(self.mask[m].any(), fid)
            self.assertFalse(diff[m].any(), fid)

    def test_forced_bleed_is_caught(self):
        out = self.out.copy()
        ys, xs = np.nonzero(~self.mask)
        out[ys[0], xs[0]] = 255 - out[ys[0], xs[0]]                      # one pixel outside the paint mask
        with self.assertRaises(BleedError):
            assert_no_bleed(self.img, out, self.mask)
        self.assertGreater(exterior_bleed_pct(self.img, out, self.mask), 0.0)

    def test_engine_map_drops_unpainted_fronts(self):
        self.assertEqual([f["id"] for f in engine_map(self.map)["fronts"]], ["U1", "U2", "U3", "B1", "B2", "B3"])


class ForcedBleedYuval(YuvalRenderEngine):
    def render(self, image_bgr, map_doc, color_hex):
        out, mask, info = super().render(image_bgr, map_doc, color_hex)
        ys, xs = np.nonzero(~mask)
        out[ys[0], xs[0]] = 255 - out[ys[0], xs[0]]
        return out, mask, info


class TestYuvalThroughApi(ApiCase):
    def map_photo(self):
        ph = self.photo(img=synthetic_kitchen(W, H), allow_small=True)
        r = self.a.put(f"/api/v1/photos/{ph['photo_id']}/map", json={"map": synthetic_map()})
        self.assertIn(r.status_code, (200, 201), r.content)
        return ph

    def run_render(self, ph):
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(), "color": "#3b536b"})
        self.assertEqual(r.status_code, 202, r.content)
        self.app.state.runner.drain(300)
        return self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()

    def test_render_done_through_job(self):
        self.make(renderer=YuvalRenderEngine(), render_timeout_s=280.0)
        j = self.run_render(self.map_photo())
        self.assertEqual((j["status"], j["result"]["bleed_pct"]), ("done", 0.0), j)
        self.assertEqual(self.a.get(f"/api/v1/jobs/{j['job_id']}/image").status_code, 200)

    def test_forced_bleed_refused_by_job(self):
        self.make(renderer=ForcedBleedYuval(), render_timeout_s=280.0)
        j = self.run_render(self.map_photo())
        self.assertEqual((j["status"], j["error"]["reason"]), ("failed", "RENDER_QA_FAILED"))
        self.assertEqual(self.a.get(f"/api/v1/jobs/{j['job_id']}/image").status_code, 404)


def d47_reference(shape, map_doc, grow=3):
    """Our own D-47 mask for a map with fronts only: painted fronts (any pixel touched), grown by `grow` px."""
    import cv2
    from cloud.providers import _raster, paints
    q = quads({"lines": map_doc["lines"], "fronts": [f for f in map_doc["fronts"] if paints(f)]})
    s = 4
    m = _raster(shape, q.values(), s).reshape(shape[0], s, shape[1], s).any(axis=(1, 3)).astype(np.uint8)
    return cv2.dilate(m, np.ones((2 * grow + 1, 2 * grow + 1), np.uint8)) > 0


def widened_map():
    """The synthetic map plus every key that widened the engine's paint mask (qa-auditor T-010 FAIL 1)."""
    m = synthetic_map()
    big = [[5, 5], [880, 5], [880, 60], [5, 60]]                       # the wall above the uppers, far from any front
    m["repairs"] = [{"poly": big, "shift": [0, 300]}]
    m["_leaves"] = [{"id": "U1", "poly": [[5, 280], [95, 280], [95, 590], [5, 590]]}]
    m["config"] = {"seams": 60, "handles": "bar"}
    m["merge"] = [["U1", "B1"]]
    m["fronts"][0] = dict(m["fronts"][0], state="ajar", leaf=[[5, 280], [95, 280], [95, 590], [5, 590]])
    return m


class TestD47AllowList(unittest.TestCase):
    """FAIL 1: a saved map's extra keys never widen the paint area beyond fronts ∪ D-47 areas + 3 px."""

    @classmethod
    def setUpClass(cls):
        cls.img = synthetic_kitchen(W, H)
        cls.map = widened_map()
        cls.out, cls.mask, cls.info = YuvalRenderEngine().render(cls.img, cls.map, "#3B536B")

    def test_engine_map_is_an_allow_list(self):
        em = engine_map(self.map)
        self.assertEqual(set(em), {"lines", "fronts"})
        for f in em["fronts"]:
            self.assertFalse({"state", "leaf", "virtual", "behind"} & set(f), f)

    def test_mask_no_wider_than_d47(self):
        ref = d47_reference(self.img.shape, self.map)
        self.assertFalse((self.mask & ~ref).any(), int((self.mask & ~ref).sum()))
        diff = np.any(self.out != self.img, axis=2)
        self.assertFalse((diff & ~ref).any(), int((diff & ~ref).sum()))
        assert_no_bleed(self.img, self.out, self.mask)

    def test_repair_and_leaf_areas_untouched(self):
        self.assertFalse(self.mask[5:61, 5:881].any())
        self.assertFalse(self.mask[280:591, 5:90].any())                 # the open-door leaf, left of the fronts
        self.assertTrue(np.array_equal(self.out[5:61, 5:881], self.img[5:61, 5:881]))
        self.assertTrue(np.array_equal(self.out[280:591, 5:90], self.img[280:591, 5:90]))


def behind_map():
    """U3 drawn wide (estimated) behind the glass door U4; B3 drawn behind the unquoted B4 (I8)."""
    m = synthetic_map()
    for f in m["fronts"]:
        if f["id"] == "U3":
            f["sides"], f["behind"] = ["UT", "V4", "UB", "V2"], ["U4"]
        if f["id"] == "B3":
            f["sides"], f["behind"] = ["BM", "V4", "BB", "W1"], ["B4"]
    return m


class TestBehindNeverPainted(unittest.TestCase):
    """I8: the part of a front hidden behind another front is never painted (both engines)."""

    @classmethod
    def setUpClass(cls):
        cls.img = synthetic_kitchen(W, H)
        cls.map = behind_map()
        cls.hid = hidden_mask(cls.map, cls.img.shape)
        cls.out, cls.mask, cls.info = YuvalRenderEngine().render(cls.img, cls.map, "#3B536B")

    def check(self, out, mask):
        q = quads(self.map)
        self.assertFalse((mask & self.hid).any())
        self.assertTrue(np.array_equal(out[self.hid], self.img[self.hid]))
        for fid in ("U4", "B4"):                                        # nothing on the covering fronts
            self.assertFalse(mask[inner(q[fid], self.img.shape, pad=1)].any(), fid)
        diff = np.any(out != self.img, axis=2)
        self.assertGreater(diff[inner(q["U2"], self.img.shape)].mean(), 0.9)   # the rest is still painted
        assert_no_bleed(self.img, out, mask)

    def test_hidden_area_is_the_covering_fronts(self):
        q = quads(self.map)
        self.assertIsNotNone(self.hid)
        for fid in ("U4", "B4"):                                        # the covering fronts' faces, whole
            self.assertTrue(self.hid[inner(q[fid], self.img.shape, pad=1)].all(), fid)
        self.assertFalse(self.hid[inner(q["U2"], self.img.shape, pad=1)].any())

    def test_painted_front_in_front_hides_nothing(self):
        m = synthetic_map()
        m["fronts"][1]["behind"] = ["U1"]                               # U1 is painted itself: nothing to keep
        self.assertIsNone(hidden_mask(m, self.img.shape))

    def test_yuval_engine(self):
        self.check(self.out, self.mask)
        self.assertGreater(self.info["hidden_px"], 0)

    def test_fake_engine(self):
        out, mask, _ = FakeRenderEngine().render(self.img, self.map, "#3B536B")
        self.check(out, mask)


def slow_target(args):
    time.sleep(60)
    return {}


def quick_target(args):
    import cv2
    img = cv2.imread(os.path.join(args[0], "work.jpg"), cv2.IMREAD_COLOR)
    return {"after_raw": img, "paint_mask": np.zeros(img.shape[:2], bool)}


class SlowYuval(YuvalRenderEngine):
    target = staticmethod(slow_target)


class QuickYuval(YuvalRenderEngine):
    target = staticmethod(quick_target)


def wait_unlocked(limit=10.0):
    end = time.time() + limit
    while _YUVAL_LOCK.locked() and time.time() < end:
        time.sleep(0.05)
    return not _YUVAL_LOCK.locked()


class TestRenderLock(ApiCase):
    """A render that times out is stopped and frees the lock, so the next render runs."""

    def test_timeout_frees_lock_direct(self):
        img = synthetic_kitchen(W, H)
        t0 = time.time()
        with self.assertRaises(RenderTimeout):
            SlowYuval(timeout_s=3).render(img, synthetic_map(), "#3B536B")
        self.assertLess(time.time() - t0, 30)
        self.assertFalse(_YUVAL_LOCK.locked())
        out, mask, _ = QuickYuval(timeout_s=60).render(img, synthetic_map(), "#3B536B")
        self.assertTrue(np.array_equal(out, img))

    def test_timeout_through_job_then_next_render_runs(self):
        self.make(renderer=SlowYuval(timeout_s=3), render_timeout_s=3.0)
        ph = self.photo(img=synthetic_kitchen(W, H), allow_small=True)
        r = self.a.put(f"/api/v1/photos/{ph['photo_id']}/map", json={"map": synthetic_map()})
        self.assertIn(r.status_code, (200, 201), r.content)
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(), "color": "#3b536b"})
        self.app.state.runner.drain(60)
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual((j["status"], j["error"]["reason"]), ("failed", "TIMEOUT"), j)
        self.assertTrue(wait_unlocked(), "render lock still held after the timeout")
        self.app.state.runner.render_engine = QuickYuval(timeout_s=60)
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(), "color": "#3b536b"})
        self.app.state.runner.drain(60)
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual(j["status"], "done", j)


class TestYuvalSettings(unittest.TestCase):
    def test_factory_and_production_needs_assets(self):
        self.assertIsInstance(make_render_engine("yuval"), YuvalRenderEngine)
        self.assertEqual(make_render_engine("yuval", 42.0).timeout_s, 42.0)
        self.assertTrue(make_render_engine("yuval").ready)
        env = {"RULER_ENV": "production", "AUTH_MODE": "supabase", "SUPABASE_URL": "https://x.supabase.test",
               "SUPABASE_SECRET_KEY": "test-only", "DATA_MODE": "supabase", "SPEND_MODE": "supabase",
               "STORAGE_MODE": "supabase", "AUTO_MAP_PROVIDER": "off", "RENDER_ENGINE": "yuval"}
        with self.assertRaises(ConfigError):
            Settings.from_env(env)
        self.assertEqual(Settings.from_env({**env, "RENDER_ASSETS_DIR": "/srv/assets"}).render_assets_dir, "/srv/assets")


if __name__ == "__main__":
    unittest.main()
