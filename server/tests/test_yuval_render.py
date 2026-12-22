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

from cloud.config import Settings  # noqa: E402
from cloud.providers import (_YUVAL_LOCK, FakeRenderEngine, RenderTimeout, YuvalRenderEngine,  # noqa: E402
                             EDGE_SD_REACH, engine_map, hidden_mask, lift_light_edges, make_render_engine,
                             near_polys, signed_dist_polys, soften_edges, standing_occluders, strip_edges)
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

    # D-115: paint to the front's edge and at most 1 px past it, never an old-colour rim inside
    def test_fronts_painted_to_their_edge(self):
        q = quads(self.map)
        diff = np.abs(self.out.astype(int) - self.img.astype(int)).max(2)
        for fid in ("U1", "U2", "U3", "B1", "B2", "B3"):
            inside, dist = centre_distance(q[fid], self.img.shape)
            ring = inside & (dist <= 1.0)                              # the outermost pixels inside the line
            self.assertGreater(ring.sum(), 400, fid)
            self.assertEqual(float((diff[ring] > 20).mean()), 1.0, fid)

    def test_paint_at_most_one_px_past_the_edge(self):
        q = quads(self.map)
        near = np.zeros(self.img.shape[:2], bool)
        for fid in ("U1", "U2", "U3", "B1", "B2", "B3"):
            inside, dist = centre_distance(q[fid], self.img.shape)
            near |= inside | (dist <= 1.0 + 1e-6)
        diff = np.any(self.out != self.img, axis=2)
        self.assertFalse((diff & ~near).any(), int((diff & ~near).sum()))
        self.assertFalse((self.mask & ~near).any(), int((self.mask & ~near).sum()))
        ring = ~np.zeros_like(near)
        for fid in ("U1", "U2", "U3", "B1", "B2", "B3"):             # and it does use that pixel: one out, not one in
            inside, dist = centre_distance(q[fid], self.img.shape)
            ring &= ~inside
        ring &= near
        self.assertGreater(float(diff[ring].mean()), 0.5)

    def test_soft_edges_keep_zero_bleed(self):                          # fix4: coverage blend on outer edges
        self.assertGreater(self.info["edge_soft_px"], 0)
        assert_no_bleed(self.img, self.out, self.mask)
        self.assertEqual(exterior_bleed_pct(self.img, self.out, self.mask), 0.0)
        q = quads(self.map)["U1"]
        inside, dist = centre_distance(q, self.img.shape)
        diff = np.abs(self.out.astype(int) - self.img.astype(int)).max(2)
        top = (~inside) & (dist > 0.6) & (dist <= 1.0) & self.mask
        top[:, :int(q[:, 0].min()) + 4] = False                       # the top side, away from the corners
        top[:, int(q[:, 0].max()) - 4:] = False
        top[int(q[:, 1].min()) + 1:, :] = False
        self.assertGreater(int(top.sum()), 50)
        full = float(diff[inner(q, self.img.shape)].mean())
        self.assertLess(float(diff[top].mean()), 0.75 * full)          # partly paint, partly photo
        self.assertGreater(float(diff[top].mean()), 0.25 * full)

    def test_dark_paint_not_lifted(self):                               # fix5: dark paint, no edge lift
        self.assertEqual(self.info["edge_lift_px"], 0)
        self.assertEqual(self.info["occluder_px"], 0)

    def test_nothing_outside_d47_changes(self):
        ref = d47_reference(self.img.shape, self.map)
        diff = np.any(self.out != self.img, axis=2)
        self.assertFalse((diff & ~ref).any(), int((diff & ~ref).sum()))
        self.assertFalse((self.mask & ~ref).any(), int((self.mask & ~ref).sum()))


def centre_distance(poly, shape, s=5):
    """Our own reference (independent of the provider): (pixel centre inside the polygon, distance of the pixel
    centre to the polygon's outline in px), pixel i centred on coordinate i, from a s x raster."""
    import cv2
    H, W = shape[:2]
    big = np.zeros((H * s, W * s), np.uint8)
    cv2.fillPoly(big, [np.round(np.asarray(poly, float) * s + s // 2).astype(np.int32)], 1)
    c = s // 2
    inside = big[c::s, c::s].astype(bool)
    d_in = cv2.distanceTransform(big, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    d_out = cv2.distanceTransform(1 - big, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    return inside, np.where(inside, d_in[c::s, c::s], d_out[c::s, c::s]) / s


class TestEdgeFinish(unittest.TestCase):
    """D-115, at the source: Ruler patch 2 (export_web._ruler_finish) fills a dark edge with the front's own paint,
    not an inpaint that pulls the wall / old colour in, and paints the 1 px ring outside the front; further out the
    photo comes back."""

    def test_dark_edge_filled_with_paint_not_wall(self):
        from cloud.providers import _yuval_engine
        _yuval_engine()
        import export_web
        before = np.full((100, 100, 3), 220, np.uint8)                 # light wall, old light front
        fronts = np.zeros((100, 100), bool)
        fronts[20:80, 20:80] = True
        paint = np.array([140, 120, 100], np.uint8)
        after = before.copy()
        after[fronts] = paint
        after[18:22, 20:80] = 30                                       # a dark edge line, 2 px out and 2 px in
        rep = {}
        out = export_web._ruler_finish(after, before, fronts, None, rep, None)
        self.assertNotIn("edge_error", rep)
        inner_rows = out[20:22, 25:75].astype(int)
        self.assertLessEqual(int(np.abs(inner_rows - paint.astype(int)).max()), 2)    # no light rim inside
        self.assertLessEqual(int(np.abs(out[19, 25:75].astype(int) - paint.astype(int)).max()), 2)  # 1 px out
        self.assertTrue(np.array_equal(out[18, 25:75], before[18, 25:75]))           # further out: the photo

    def test_edge_limit_inside_d47(self):
        import json
        import tempfile
        img_shape = (H, W, 3)
        eng = YuvalRenderEngine()
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "m.json")
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(engine_map(synthetic_map()), fh)
            lim, allowed = eng.edge_limit(img_shape, p), eng.d47_mask(img_shape, p)
        self.assertFalse((lim & ~allowed).any())
        self.assertLess(int(lim.sum()), int(allowed.sum()))


class TestEdgeProfileFix4(unittest.TestCase):
    """fix4 (owner 2026-12-15): our copy of render._edge_profile draws no line on a front's OUTER sides and no top
    highlight (they made a darker band, and a light streak, 1-3 px inside the edge that is not in the photo); a joint
    between two fronts (shared side) keeps its dark line."""

    @classmethod
    def setUpClass(cls):
        from cloud.providers import _yuval_engine
        _yuval_engine()
        import render
        cls.R = render
        cls.q = np.array([[10.0, 10.0], [50.0, 10.0], [50.0, 40.0], [10.0, 40.0]])   # top, right, bottom, left

    def prof(self, shared):
        return self.R._edge_profile(self.q, 0, 0, 60, 50, shared, 0.42, 0.035)    # Yuval's defaults (edge_gap, _highlight)

    def test_no_outer_side_darkening_or_highlight(self):
        self.assertFalse(self.R.RULER_EDGE_OUTER_LINE)
        self.assertFalse(self.R.RULER_EDGE_HIGHLIGHT)
        p = self.prof(set())
        self.assertEqual(float(np.abs(p - 1.0).max()), 0.0)                    # all four sides outer: no change at all

    def test_joint_keeps_its_line(self):
        p = self.prof({1})                                                       # right side shared with a neighbour
        self.assertLess(float(p[25, 49]), 0.6)                                   # dark joint line at the shared side
        self.assertEqual(float(np.abs(p[25, 10:40] - 1.0).max()), 0.0)          # rest of the row: untouched
        self.assertEqual(float(np.abs(p[10:13, 15:40] - 1.0).max()), 0.0)       # top (outer): no line, no highlight


class TestSoftenEdges(unittest.TestCase):
    """fix4: paint and photo blended by sub-pixel coverage on a front's outer edge - only inside the paint mask, only
    toward the photo, joints untouched, never wider than the mask (bleed 0)."""

    def setUp(self):
        self.photo = np.full((60, 80, 3), 200, np.uint8)
        self.q = [np.array([[10.0, 10.0], [35.0, 10.0], [35.0, 50.0], [10.0, 50.0]]),
                  np.array([[37.0, 10.0], [70.0, 10.0], [70.0, 50.0], [37.0, 50.0]])]   # 2 px joint at x 35..37
        self.mask = near_polys(self.photo.shape, self.q, 1.0)            # D-115 limit: 1 px past the line
        self.paint = self.photo.copy()
        self.paint[self.mask] = (40, 60, 80)

    def test_blend_only_inside_mask_and_toward_photo(self):
        out, px = soften_edges(self.photo, self.paint, self.mask, self.q)
        self.assertGreater(px, 0)
        self.assertTrue(np.array_equal(out[~self.mask], self.photo[~self.mask]))        # outside the mask: the photo
        lo = np.minimum(self.paint, self.photo).astype(int)
        hi = np.maximum(self.paint, self.photo).astype(int)
        self.assertTrue(((out.astype(int) >= lo) & (out.astype(int) <= hi)).all())    # between paint and photo
        self.assertEqual(exterior_bleed_pct(self.photo, out, self.mask), 0.0)
        assert_no_bleed(self.photo, out, self.mask)
        # a pixel the mask leaves out is never touched, even where the coverage would reach it
        m2 = self.mask.copy()
        m2[9, 20] = False
        out2, _ = soften_edges(self.photo, self.paint, m2, self.q)
        self.assertTrue(np.array_equal(out2[9, 20], self.paint[9, 20]))
        self.assertTrue(np.array_equal(out2[9, 21], out[9, 21]))

    def test_coverage_ramp_on_outer_edge(self):
        out, _ = soften_edges(self.photo, self.paint, self.mask, self.q)
        col = out[:, 20, 0].astype(int)
        self.assertEqual(int(col[10]), 40)                       # on the line: full paint (no old-colour rim)
        self.assertEqual(int(col[11]), 40)
        self.assertEqual(int(col[9]), 120)                       # 1 px out: half covered by the 1 px paint area
        self.assertEqual(int(col[8]), 200)                       # beyond: the photo
        self.assertTrue(np.array_equal(out[11:50, 11:35], self.paint[11:50, 11:35]))   # inside: unchanged

    def test_joint_untouched(self):
        out, _ = soften_edges(self.photo, self.paint, self.mask, self.q)
        self.assertTrue(np.array_equal(out[12:48, 34:39], self.paint[12:48, 34:39]))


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
    far = [[5, 330], [95, 330], [95, 590], [5, 590]]                   # past LEAF_REACH of U1 (its box ends y 260)
    m["config"] = {"seams": 60, "handles": "bar"}
    m["merge"] = [["U1", "B1"]]
    m["fronts"][0] = dict(m["fronts"][0], state="ajar", leaf=far, virtual=True, behind=[])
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
            self.assertFalse({"virtual", "behind", "_leaves"} & set(f), f)
        self.assertEqual((em["fronts"][0]["state"], len(em["fronts"][0]["leaf"])), ("ajar", 4))   # D-108

    def test_mask_no_wider_than_d47(self):
        ref = d47_reference(self.img.shape, self.map)
        self.assertFalse((self.mask & ~ref).any(), int((self.mask & ~ref).sum()))
        diff = np.any(self.out != self.img, axis=2)
        self.assertFalse((diff & ~ref).any(), int((diff & ~ref).sum()))
        assert_no_bleed(self.img, self.out, self.mask)

    def test_repair_and_leaf_areas_untouched(self):
        self.assertFalse(self.mask[5:61, 5:881].any())
        self.assertFalse(self.mask[280:591, 5:90].any())                 # top-level _leaves + a leaf past its reach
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


LEAF = [[40, 76], [96, 96], [96, 254], [40, 274]]                     # U1 photographed open, swung to the left


def open_door_kitchen():
    import cv2
    img = synthetic_kitchen(W, H)
    cv2.fillPoly(img, [np.int32(LEAF)], (90, 70, 60))                   # the open leaf, drawn (synthetic)
    return img


class TestOpenDoorPainted(unittest.TestCase):
    """D-108: the inside of an open door (D-47 area) is painted again; nothing outside the D-47 mask changes."""

    @classmethod
    def setUpClass(cls):
        cls.img = open_door_kitchen()
        cls.map = synthetic_map()
        cls.map["fronts"][0].update(state="open", leaf=LEAF)
        cls.out, cls.mask, cls.info = YuvalRenderEngine().render(cls.img, cls.map, "#3B536B")

    def reference(self):
        import cv2
        from cloud.providers import _raster
        leaf = _raster(self.img.shape, [LEAF], 4).reshape(H, 4, W, 4).any(axis=(1, 3)).astype(np.uint8)
        return d47_reference(self.img.shape, self.map) | (cv2.dilate(leaf, np.ones((7, 7), np.uint8)) > 0)

    def test_leaf_area_is_painted(self):
        leaf = inner(LEAF, self.img.shape, pad=2)
        self.assertTrue(self.mask[leaf].all())
        diff = np.any(self.out != self.img, axis=2)
        self.assertGreater(diff[leaf].mean(), 0.9)                       # the old leaf is gone

    def test_nothing_outside_d47_changes(self):
        ref = self.reference()
        self.assertFalse((self.mask & ~ref).any(), int((self.mask & ~ref).sum()))
        diff = np.any(self.out != self.img, axis=2)
        self.assertFalse((diff & ~ref).any(), int((diff & ~ref).sum()))
        assert_no_bleed(self.img, self.out, self.mask)

    def test_bad_leaf_is_dropped(self):
        m = synthetic_map()
        m["fronts"][0].update(state="open", leaf=[[1, 2], "x"])
        m["fronts"][1].update(state="wide", leaf=LEAF)
        em = engine_map(m)
        self.assertFalse({"state", "leaf"} & set(em["fronts"][0]))
        self.assertFalse({"state", "leaf"} & set(em["fronts"][1]))


def env_target(args):
    return {"warning": sorted(os.environ)}


def holder_target(args):
    """Leaves a grandchild process running in the render's private temp folder (its cwd), as a slow process exit can
    on Windows: the folder cannot be deleted for a few seconds."""
    import subprocess as sp
    sp.Popen([sys.executable, "-c", "import time; time.sleep(4)"], cwd=os.getcwd(),
             stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL)
    return {"warning": "ok"}


class TestTempCleanup(unittest.TestCase):
    def test_locked_temp_folder_does_not_fail_the_render(self):
        from cloud.providers import _run_child
        self.assertEqual(_run_child(holder_target, None, time.monotonic() + 60)["warning"], "ok")
        time.sleep(4.5)                                                  # let the grandchild end


class TestChildEnvironment(unittest.TestCase):
    """qa-auditor T-010: the render process never gets the server's keys."""

    FAKE = {"SUPABASE_SECRET_KEY": "fake", "SUPABASE_URL": "https://x.test", "ANTHROPIC_API_KEY": "fake",
            "FAL_KEY": "fake", "SUPABASE_JWT_SECRET": "fake", "STRIPE_SECRET_KEY": "fake", "SOME_API_KEY": "fake",
            "GEMINI_API_KEY": "fake", "RUBY_TOKEN": "fake", "RENDER_ASSETS_DIR": "/nowhere/assets"}

    def setUp(self):
        self.saved = {k: os.environ.get(k) for k in self.FAKE}
        os.environ.update(self.FAKE)

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_child_sees_no_keys(self):
        from cloud.providers import _run_child
        names = _run_child(env_target, None, time.monotonic() + 60)["warning"]
        for k in self.FAKE:
            if k != "RENDER_ASSETS_DIR":
                self.assertNotIn(k, names)
        bad = [n for n in names if any(t in n.upper() for t in ("KEY", "SECRET", "TOKEN", "SUPABASE", "ANTHROPIC",
                                                                "FAL_", "PASSWORD"))]
        self.assertEqual(bad, [])
        self.assertIn("RENDER_ASSETS_DIR", names)                       # the render's own setting still arrives

    def test_child_env_is_an_allow_list(self):
        from cloud.providers import CHILD_ENV_KEYS, child_env
        env = child_env({**self.FAKE, "PATH": "/bin", "RANDOM_SETTING": "x"})
        self.assertEqual(set(env) - {"PYTHONIOENCODING"}, {"PATH", "RENDER_ASSETS_DIR"})
        self.assertTrue(set(env) - {"PYTHONIOENCODING"} <= set(CHILD_ENV_KEYS))


def lines_target(args):
    """Stand-in engine: every front of the map it gets = flat colour + a black 1 px outline (its edge / joint lines)."""
    import cv2
    import json as _json
    tmp, map_name = args[0], args[7]
    img = cv2.imread(os.path.join(tmp, "work.jpg"), cv2.IMREAD_COLOR)
    with open(os.path.join(tmp, map_name), encoding="utf-8") as fh:
        m = _json.load(fh)
    out, mask = img.copy(), np.zeros(img.shape[:2], np.uint8)
    q = quads(m)
    for poly in q.values():
        cv2.fillPoly(mask, [np.round(poly).astype(np.int32)], 1)
    out[mask > 0] = (107, 83, 59)
    for poly in q.values():
        cv2.polylines(out, [np.round(poly).astype(np.int32)], True, (0, 0, 0), 1)
    return {"after_raw": out, "paint_mask": mask > 0}


class LinesYuval(YuvalRenderEngine):
    target = staticmethod(lines_target)


def behind_painted_map():
    """U3 drawn wide (estimated) behind U4, and U4 is painted: U3's right edge (VX) would run across U4's face."""
    m = synthetic_map()
    m["lines"]["VX"] = [[1250 * S, 0], [1250 * S, 1200 * S]]
    for f in m["fronts"]:
        if f["id"] == "U4":
            f.pop("type")
        if f["id"] == "U3":
            f["sides"], f["behind"] = ["UT", "VX", "UB", "V2"], ["U4"]
    return m


class TestHiddenLinesNotOnCover(unittest.TestCase):
    """I8 (qa-auditor minor): the hidden front's edge lines never land on the painted covering front."""

    def test_no_hidden_edge_on_cover(self):
        img = synthetic_kitchen(W, H)
        m = behind_painted_map()
        x = int(round(1250 * S))
        face = inner(quads(m)["U4"], img.shape, pad=3)
        out, mask, info = LinesYuval(timeout_s=120).render(img, m, "#3B536B")
        self.assertGreater(info["cover_px"], 0)
        self.assertTrue(face[:, x].any())
        col = out[:, x - 1:x + 2][face[:, x - 1:x + 2]]
        self.assertFalse(np.all(col == 0, axis=-1).any(), "hidden U3 edge drawn on U4")
        self.assertTrue(np.all(out[face] == (107, 83, 59)))               # U4 is still painted, whole
        u3 = inner(quads(m)["U2"], img.shape, pad=3)
        self.assertTrue(np.all(out[u3] == (107, 83, 59)))
        assert_no_bleed(img, out, mask)

    def test_without_fix_the_line_would_be_there(self):
        """The stand-in does draw U3's edge on U4 when the cover render is not used (the test sees the problem)."""
        import tempfile
        import json as _json
        import cv2
        img = synthetic_kitchen(W, H)
        m = behind_painted_map()
        with tempfile.TemporaryDirectory() as tmp:
            cv2.imwrite(os.path.join(tmp, "work.jpg"), img)
            with open(os.path.join(tmp, "m.json"), "w", encoding="utf-8") as fh:
                _json.dump(engine_map(m), fh)
            out = lines_target((tmp, None, None, None, None, None, None, "m.json"))["after_raw"]
        x = int(round(1250 * S))
        face = inner(quads(m)["U4"], img.shape, pad=3)
        col = out[:, x - 1:x + 2][face[:, x - 1:x + 2]]
        self.assertTrue(np.all(col == 0, axis=-1).any())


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
        # The next render gets a generous limit (the 3 s limit was for the slow render only; under load the quick
        # render's own process start could pass 3 s and fail this test for the wrong reason). Still checked: the
        # first job timed out and freed the lock, and the next render runs to "done".
        import dataclasses
        self.app.state.runner.s = dataclasses.replace(self.app.state.runner.s, render_timeout_s=120.0)
        self.app.state.runner.render_engine = QuickYuval(timeout_s=120)
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(), "color": "#3b536b"})
        self.app.state.runner.drain(180)
        j = self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()
        self.assertEqual(j["status"], "done", j)


class TestYuvalSettings(unittest.TestCase):
    def test_factory_and_production_assets_default(self):
        self.assertIsInstance(make_render_engine("yuval"), YuvalRenderEngine)
        self.assertEqual(make_render_engine("yuval", 42.0).timeout_s, 42.0)
        self.assertTrue(make_render_engine("yuval").ready)
        env = {"RULER_ENV": "production", "AUTH_MODE": "supabase", "SUPABASE_URL": "https://x.supabase.test",
               "SUPABASE_SECRET_KEY": "sb_secret_test_only", "DATA_MODE": "supabase", "SPEND_MODE": "supabase",
               "STORAGE_MODE": "supabase", "AUTO_MAP_PROVIDER": "off", "RENDER_ENGINE": "yuval"}
        # T-036: production no longer refuses without RENDER_ASSETS_DIR: the folder defaults to /data/render-assets and
        # is filled from the private bucket at start-up, fail closed there (tests/test_render_assets.py)
        self.assertEqual(Settings.from_env(env).render_assets_dir, "/data/render-assets")
        self.assertEqual(Settings.from_env({**env, "RENDER_ASSETS_DIR": "/srv/assets"}).render_assets_dir, "/srv/assets")



class TestLiftLightEdges(unittest.TestCase):
    """fix5: on light paint, dark leftovers within 3 px inside an outer edge are pulled toward the paint - only inside
    the mask, only where the paint is light, never where the outside is as dark (joint / shadow)."""

    def setUp(self):
        self.photo = np.full((60, 90, 3), 210, np.uint8)                   # light wall
        self.q = [np.array([[10.0, 10.0], [40.0, 10.0], [40.0, 50.0], [10.0, 50.0]]),
                  np.array([[43.0, 10.0], [80.0, 10.0], [80.0, 50.0], [43.0, 50.0]])]   # 3 px joint at x 40..43
        self.photo[10:51, 10:41] = 40                                       # old dark fronts
        self.photo[10:51, 43:81] = 40
        self.photo[10:51, 41:43] = 15                                       # the dark gap between them
        self.mask = near_polys(self.photo.shape, self.q, 1.0)
        self.mask[:, 41:43] = False                                         # the gap is not paint

    def render(self, paint, leftover):
        out = self.photo.copy()
        out[self.mask] = paint
        out[10:12, 14:38] = leftover                                        # dark rows 0-1 px inside the top edge
        out[20:40, 38:41] = leftover                                        # dark cols next to the joint
        return out

    def test_light_paint_softens_dark_leftovers(self):
        out = self.render((190, 196, 200), (90, 92, 95))
        res, px = lift_light_edges(self.photo, out, self.mask, self.q)
        self.assertGreater(px, 0)
        L = lambda a: a.astype(float).mean(axis=-1)
        before, after = L(out[10:12, 16:36]).mean(), L(res[10:12, 16:36]).mean()
        self.assertGreater(after - before, 0.8 * (195 - before))           # most of the way to the paint
        self.assertLess(after, 196.5)                                       # never lighter than the paint
        self.assertTrue(np.array_equal(res[20:40, 38:41], out[20:40, 38:41]))   # joint (dark gap beyond): kept
        self.assertTrue(np.array_equal(res[16:46, 16:36], out[16:46, 16:36]))   # inner paint: untouched

    def test_dark_paint_unchanged(self):
        out = self.render((40, 79, 47), (20, 30, 25))
        res, px = lift_light_edges(self.photo, out, self.mask, self.q)
        self.assertEqual(px, 0)
        self.assertTrue(np.array_equal(res, out))

    def test_only_inside_mask(self):
        out = self.render((190, 196, 200), (90, 92, 95))
        m2 = self.mask.copy()
        m2[10, 20:30] = False                                               # these leftovers are not paint
        out[~m2] = self.photo[~m2]
        out[10, 20:30] = self.photo[10, 20:30]
        res, _ = lift_light_edges(self.photo, out, m2, self.q)
        self.assertTrue(np.array_equal(res[~m2], self.photo[~m2]))         # outside the mask: the photo
        assert_no_bleed(self.photo, res, m2)
        self.assertEqual(exterior_bleed_pct(self.photo, res, m2), 0.0)
        self.assertFalse((np.abs(res.astype(int) - out.astype(int)).max(2) > 0)[~m2].any())


class TestStandingOccluders(unittest.TestCase):
    """fix5 (hp15): a person standing in front of the cabinets gets no joint lines; things hanging on one front are
    left to the engine."""

    def test_standing_vs_hanging(self):
        q = [np.array([[10.0, 10.0], [50.0, 10.0], [50.0, 40.0], [10.0, 40.0]])]
        person = [[30, 5], [45, 5], [45, 58], [30, 58]]                     # reaches far beyond the front
        towel = [[15, 15], [22, 15], [22, 30], [15, 30]]                    # all on the front
        m = standing_occluders((60, 60, 3), [person, towel], q)
        self.assertTrue(m[20, 38] and m[55, 38])
        self.assertFalse(m[20, 18])
        self.assertIsNone(standing_occluders((60, 60, 3), [towel], q))

    def test_engine_puts_photo_back_on_person(self):
        img = synthetic_kitchen(W, H)
        mp = synthetic_map()
        q = quads(mp)["U1"]
        x0, x1 = float(q[:, 0].min()) + 20, float(q[:, 0].min()) + 60
        mp["occluders"] = [[[x0, 40.0], [x1, 40.0], [x1, 590.0], [x0, 590.0]]]     # stands before U1 and B1
        occ = standing_occluders(img.shape, mp["occluders"], list(quads(mp).values()))
        self.assertIsNotNone(occ)
        out, mask, info = LinesYuval(timeout_s=120).render(img, mp, "#3B536B")   # paints + draws lines over it
        self.assertGreater(info["occluder_px"], 0)
        self.assertTrue(np.array_equal(out[occ], img[occ]))                  # no paint, no line on the person
        self.assertFalse((mask & occ).any())
        assert_no_bleed(img, out, mask)
        self.assertTrue(np.all(out[inner(q, img.shape, pad=3) & ~occ] == (107, 83, 59)))   # rest of U1 painted


def standing_occluders_full_size(shape, occluders, fronts_q):
    """The api-v1 (fix5) standing_occluders, verbatim: one full-size mask per occluder and per occluder-front pair.
    Reference for the speed follow-up (the box version must give the very same pixels)."""
    import cv2
    from cloud.providers import OCC_ON_FRONT_SHARE
    H, W = shape[:2]
    fq = [np.asarray(q, float) for q in fronts_q or []]
    keep = np.zeros((H, W), bool)
    for o in occluders or []:
        try:
            p = np.asarray(o, float).reshape(-1, 2)
        except (TypeError, ValueError):
            continue
        if len(p) < 3 or not np.isfinite(p).all():
            continue
        om = np.zeros((H, W), np.uint8)
        cv2.fillPoly(om, [np.round(p * 16).astype(np.int32)], 1, cv2.LINE_8, 4)
        area = int(om.sum())
        if area < 30:
            continue
        best = 0
        for q in fq:
            fm = np.zeros((H, W), np.uint8)
            cv2.fillPoly(fm, [np.round(q * 16).astype(np.int32)], 1, cv2.LINE_8, 4)
            best = max(best, int((om & fm).sum()))
        if best < OCC_ON_FRONT_SHARE * area:
            keep |= om > 0
    return keep if keep.any() else None


def random_polys(rng, n, W, H, k=4, spread=1.4):
    """Random sub-pixel polygons, some partly or fully off the image."""
    out = []
    for _ in range(n):
        c = rng.uniform([-0.2 * W, -0.2 * H], [spread * W * 0.85, spread * H * 0.85])
        r = rng.uniform(3, 0.35 * min(W, H))
        a = np.sort(rng.uniform(0, 2 * np.pi, k))
        out.append(np.stack([c[0] + r * np.cos(a), c[1] + r * np.sin(a)], 1))
    return out


class TestSpeedFollowupSameOutput(unittest.TestCase):
    """T-010 follow-up (owner 12-16, D-137): the speed changes give the very same pixels as before."""

    def test_standing_occluders_box_equals_full_size(self):
        rng = np.random.default_rng(7)
        for trial in range(40):
            W_, H_ = int(rng.integers(40, 160)), int(rng.integers(40, 160))
            fronts = random_polys(rng, int(rng.integers(0, 6)), W_, H_)
            occ = [p.tolist() for p in random_polys(rng, int(rng.integers(1, 5)), W_, H_, k=int(rng.integers(3, 9)))]
            occ.append([[2.3, 2.7], [9.6, 2.2], [9.1, 8.8]])                 # small, < 30 px
            occ.append([[1, 1], [2, 2]])                                     # not a polygon
            occ.append([[-50, -50], [-10, -50], [-10, -10]])                 # off the image
            if fronts:                                                       # one hanging on a front
                f = fronts[0]
                c = f.mean(axis=0)
                occ.append((c + 0.3 * (f - c)).tolist())
            a = standing_occluders((H_, W_, 3), occ, fronts)
            b = standing_occluders_full_size((H_, W_, 3), occ, fronts)
            self.assertEqual(a is None, b is None, trial)
            if a is not None:
                self.assertTrue(np.array_equal(a, b), trial)

    def test_standing_occluders_on_the_synthetic_kitchen(self):
        mp = synthetic_map()
        q = list(quads(mp).values())
        x0 = float(q[0][:, 0].min())
        occ = [[[x0 + 20, 40.0], [x0 + 60.5, 40.0], [x0 + 60.5, 590.0], [x0 + 20, 590.0]],
               [[x0 + 30.25, 100.5], [x0 + 50.75, 100.5], [x0 + 50.75, 150.5], [x0 + 30.25, 150.5]]]
        a = standing_occluders((H, W, 3), occ, q)
        b = standing_occluders_full_size((H, W, 3), occ, q)
        self.assertIsNotNone(a)
        self.assertTrue(np.array_equal(a, b))

    def test_shared_distance_map_gives_the_same_values_where_used(self):
        rng = np.random.default_rng(11)
        for trial in range(20):
            W_, H_ = 120, 90
            fronts = random_polys(rng, 4, W_, H_, spread=1.0)
            big = signed_dist_polys((H_, W_), fronts, EDGE_SD_REACH)
            for r in (1.0, 2.0):                                             # edge_limit, soften_edges
                small = signed_dist_polys((H_, W_), fronts, r)
                use = small <= r + 1
                self.assertTrue(np.array_equal(big[use], small[use]), (trial, r))
                self.assertFalse((big[~use] <= r + 1).any(), (trial, r))
                self.assertTrue(np.array_equal(big <= r + 1e-9, near_polys((H_, W_), fronts, r)))

    def test_edge_steps_same_with_shared_distance_map(self):
        rng = np.random.default_rng(3)
        photo = rng.integers(0, 255, (70, 100, 3)).astype(np.uint8)
        q = [np.array([[10.3, 10.6], [40.2, 11.1], [40.0, 50.4], [10.1, 49.8]]),
             np.array([[43.5, 10.0], [80.0, 10.0], [80.0, 50.0], [43.5, 50.0]])]
        mask = near_polys(photo.shape, q, 1.0)
        out = photo.copy()
        out[mask] = (190, 196, 200)
        out[10:12, 14:38] = (90, 92, 95)
        sd = signed_dist_polys(photo.shape, q, EDGE_SD_REACH)
        a, pa = lift_light_edges(photo, out, mask, q)
        b, pb = lift_light_edges(photo, out, mask, q, sd=sd)
        self.assertGreater(pa, 0)
        self.assertEqual(pa, pb)
        self.assertTrue(np.array_equal(a, b))
        a2, sa = soften_edges(photo, a, mask, q)
        b2, sb = soften_edges(photo, b, mask, q, sd=sd)
        self.assertGreater(sa, 0)
        self.assertEqual(sa, sb)
        self.assertTrue(np.array_equal(a2, b2))

    def test_one_distance_map_per_render(self):
        import cloud.providers as P
        calls = []
        real = P.signed_dist_polys

        def counted(*a, **kw):
            calls.append(a[2] if len(a) > 2 else kw.get("reach"))
            return real(*a, **kw)
        P.signed_dist_polys = counted
        try:
            img = synthetic_kitchen(W, H)
            out, mask, info = LinesYuval(timeout_s=120).render(img, synthetic_map(), "#3B536B")
        finally:
            P.signed_dist_polys = real
        self.assertEqual(len(calls), 1, calls)
        self.assertGreater(info["edge_soft_px"] + info["painted_px"], 0)
        assert_no_bleed(img, out, mask)


class TestOddFrontNoStep(unittest.TestCase):
    """T-010 follow-up (D-137, hp03): a front whose old face is much lighter than its run ("odd") takes its neighbours'
    light where they reach; past that reach Yuval's code switched to one constant, a hard straight step across the
    front that the photo does not have. Our copy carries the last reached value on instead (no step, no new light)."""

    @staticmethod
    def scene():
        H_, W_ = 200, 600                                  # long side <= field_px: the field is computed at this size
        yP = np.full((H_, W_), 0.05, np.float32)
        lbl = np.zeros((H_, W_), np.int32)
        lbl[90:110, 20:420] = 1                            # long, thin, light front reaching far from its neighbours
        lbl[60:140, 440:510] = 2                           # its neighbour: lighter than the run, not "odd"
        lbl[0:200, 520:590] = 3                            # the biggest: sets the run's area-weighted median
        yP[lbl == 1] = 0.30
        yP[lbl == 2] = 0.098
        yP[lbl == 3] = 0.06
        xs = np.arange(W_, dtype=np.float32)[None, :]
        yP = (yP * (1.0 + 0.05 * np.sin(xs / 37.0))).astype(np.float32)   # a soft light in the photo, no step
        grp = (lbl > 0).astype(np.int32)
        return yP, lbl, grp

    def field(self, on):
        from cloud.providers import _yuval_engine
        _yuval_engine()
        import real_look as K
        old = K.RULER_ODD_CONTINUOUS
        K.RULER_ODD_CONTINUOUS = on
        try:
            yP, lbl, grp = self.scene()
            sh, _ = K.light_field(yP, lbl, grp, dict(K.R10))
        finally:
            K.RULER_ODD_CONTINUOUS = old
        return sh, lbl

    def test_no_step_on_the_odd_front(self):
        sh, lbl = self.field(True)
        row = sh[100, 22:418]
        self.assertLess(float(np.abs(np.diff(row)).max()), 0.01)

    def test_yuval_behaviour_has_the_step(self):         # control: the test sees the problem
        sh, lbl = self.field(False)
        row = sh[100, 22:418]
        self.assertGreater(float(np.abs(np.diff(row)).max()), 0.05)

    def test_only_a_run_level_shift_elsewhere(self):
        """Outside the filled part the field only moves by one constant (the run's median / 70th-percentile reference
        now see the filled values), never by a local change."""
        on, lbl = self.field(True)
        off, _ = self.field(False)
        d = on - off
        other = (lbl > 0) & (lbl != 1)
        self.assertLess(float(d[other].std()), 1e-3)                          # 0.1 % light: float noise only
        self.assertLess(float(np.abs(d[lbl == 0]).max()), 1e-6)               # background: no light at all
        reached = np.zeros_like(other)
        reached[90:110, 400:420] = True                                       # front 1 beside its neighbour
        self.assertLess(float(np.abs(d[reached] - d[other].mean()).max()), 1e-3)

    def test_unreached_front_keeps_run_median(self):
        from cloud.providers import _yuval_engine
        _yuval_engine()
        import real_look as K
        lbl = np.zeros((10, 30), np.int32)
        lbl[2:8, 2:10], lbl[2:8, 15:28] = 1, 2
        v = np.linspace(0, 1, 300, dtype=np.float32).reshape(10, 30)
        reach = np.zeros_like(lbl, bool)
        reach[2:8, 22:28] = True                           # front 2 partly reached, front 1 not at all
        om = lbl > 0
        out = K._odd_fill(v, reach, lbl, [1, 2], om, -0.7)
        self.assertTrue(np.all(out[2:8, 2:10] == np.float32(-0.7)))
        self.assertTrue(np.allclose(out[2:8, 15:22], v[2:8, 22][:, None]))   # nearest reached pixel, same row
        self.assertTrue(np.array_equal(out[reach], v[reach]))


class TestStripEdges(unittest.TestCase):
    """t010-strip (owner-eye review f, hp10, rule C4): two dark old fronts on either side of a light 5 px strip whose
    real edges run at a slight slant; the map lines are 0.9 px off the real edges (one into the strip, one into the
    front). The stand-in engine paints the map quads at pixel centres (hard 1 px stair steps), as the real one does."""
    H, W = 40, 400
    SLOPE = 0.015

    def edges(self, x):
        return 15.0 + self.SLOPE * x, 15.0 + self.sw + self.SLOPE * x  # real top / bottom edge of the strip

    def build(self, door=40, strip=200, paint=(70, 95, 60), ss=8, sw=5.0, ot=0.9, ob=0.9):
        import cv2
        self.sw = sw
        Hs, Ws = self.H * ss, self.W * ss
        yy, xx = np.mgrid[0:Hs, 0:Ws]
        x, y = (xx + 0.5) / ss - 0.5, (yy + 0.5) / ss - 0.5            # pixel i spans [i - 0.5, i + 0.5]
        t, b = self.edges(x)
        hi = np.where((y > t) & (y < b), float(strip), float(door))
        photo = cv2.resize(hi, (self.W, self.H), interpolation=cv2.INTER_AREA)
        self.photo = np.repeat(np.round(photo)[..., None], 3, axis=2).astype(np.uint8)
        t0, t1 = self.edges(0.0)[0] + ot, self.edges(self.W - 1.0)[0] + ot      # upper front's line: into the strip
        b0, b1 = self.edges(0.0)[1] + ob, self.edges(self.W - 1.0)[1] + ob      # lower front's line: into the front
        self.q = [np.array([[0.0, 0.0], [self.W - 1.0, 0.0], [self.W - 1.0, t1], [0.0, t0]]),
                  np.array([[0.0, b0], [self.W - 1.0, b1], [self.W - 1.0, self.H - 1.0], [0.0, self.H - 1.0]])]
        self.mask = near_polys(self.photo.shape, self.q, 1.0)
        out = self.photo.copy()
        yy, xx = np.mgrid[0:self.H, 0:self.W].astype(float)                 # pixel centre inside a quad: painted
        hard = (yy <= t0 + (t1 - t0) * xx / (self.W - 1.0)) | (yy >= b0 + (b1 - b0) * xx / (self.W - 1.0))
        out[hard] = paint
        self.out, self.paint = out, np.array(paint, float)

    def luma(self, a):
        import cv2
        return cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(float)

    def door_rows(self, a):
        """Per column, the luma of the old-front pixels whose centre lies >= 0.5 px from the real edge, within 2.5 px."""
        v = []
        for x in range(10, self.W - 10):
            t, b = self.edges(float(x))
            for y in range(self.H):
                if (t - 2.5 <= y <= t - 0.5) or (b + 0.5 <= y <= b + 2.5):
                    v.append(a[y, x])
        return np.array(v)

    def edge_resid(self, a, top=True):
        """The rendered edge, sub-pixel per column (strip share summed over the rows by the edge), minus a straight fit:
        its SD. Stair steps give ~0.29 px (a 1 px saw-tooth), a smooth edge ~0."""
        pl = float(self.luma(self.paint.astype(np.uint8)[None, None])[0, 0])
        pts = []
        for x in range(10, self.W - 10):
            t, b = self.edges(float(x))
            ys = np.arange(int(t) - 3, int(t) + 2) if top else np.arange(int(b), int(b) + 5)
            share = np.clip((a[ys, x] - pl) / (200.0 - pl), 0, 1).sum()
            pts.append((ys[-1] + 0.5 - share) if top else (ys[0] - 0.5 + share))
        p = np.array(pts)
        xs = np.arange(10, self.W - 10, dtype=float)
        return float(np.std(p - np.polyval(np.polyfit(xs, p, 1), xs)))

    def test_stand_in_has_the_problem(self):                                # control: the test sees the steps
        self.build()
        lo = self.luma(self.out)
        self.assertGreater(self.edge_resid(lo, True), 0.2)                    # line in the strip: paint steps
        self.assertGreater(int((np.abs(self.door_rows(lo) - lo[2, 200]) > 20).sum()), 50)   # old colour by the strip

    def test_edges_follow_the_photo(self):
        self.build()
        res, px = strip_edges(self.photo, self.out, self.mask, self.q)
        self.assertGreater(px, 0)
        lr = self.luma(res)
        self.assertLess(self.edge_resid(lr, True), 0.1)                       # no stair steps
        self.assertLess(self.edge_resid(lr, False), 0.1)
        self.assertLess(float(np.abs(self.door_rows(lr) - self.luma(self.out)[2, 200]).max()), 6)   # no old colour
        lp = self.luma(self.photo)
        for x in range(10, self.W - 10):                                      # the strip is not painted over
            t, b = self.edges(float(x))
            for y in range(self.H):
                if t + 0.5 <= y <= b - 0.5:
                    self.assertLessEqual(abs(lr[y, x] - lp[y, x]), 6, (x, y))

    def test_never_past_one_px_and_no_bleed(self):
        self.build()
        res, _ = strip_edges(self.photo, self.out, self.mask, self.q)
        sd = signed_dist_polys(self.photo.shape, self.q, EDGE_SD_REACH)
        changed = (res != self.out).any(axis=2)
        self.assertFalse(changed[sd > 1.0 + 1e-9].any())                    # D-115: at most 1 px past the line
        self.assertTrue(np.array_equal(res[~self.mask], self.photo[~self.mask]))
        assert_no_bleed(self.photo, res, self.mask)
        self.assertEqual(exterior_bleed_pct(self.photo, res, self.mask), 0.0)
        self.assertFalse(changed[sd < -4.0].any())                          # deep inside: the engine's paint

    def test_dark_gap_and_low_contrast_unchanged(self):
        for door, strip in ((200, 40), (60, 85)):                           # joint shadow / strip like the front
            self.build(door=door, strip=strip)
            res, px = strip_edges(self.photo, self.out, self.mask, self.q)
            self.assertEqual(px, 0)
            self.assertTrue(np.array_equal(res, self.out))

    def test_thin_lit_joint_unchanged(self):
        """A joint gap that catches light (a ~1.5 px light line between dark fronts, hp03 / hp04; map gap
        3.7 px) is not a strip: the engine's joint line stays."""
        self.build(sw=1.5, ot=-1.1, ob=1.1)
        res, px = strip_edges(self.photo, self.out, self.mask, self.q)
        self.assertEqual(px, 0)
        self.assertTrue(np.array_equal(res, self.out))

    def test_photo_shadow_stays_darker(self):
        """D-137: no brightening beyond the photo's own light - an old-front pixel darker than its surroundings in
        the photo stays darker than the paint by the same amount."""
        self.build()
        x = 200
        t, _ = self.edges(float(x))
        y = int(np.floor(t - 1.0))                                          # old front, < 2.5 px in
        self.photo[y, x - 2:x + 3] = 20                                     # 20 below the old front (40)
        res, _ = strip_edges(self.photo, self.out, self.mask, self.q)
        lr = self.luma(res)
        ref = self.luma(self.out)[2, x]
        self.assertTrue(np.all(np.abs(lr[y, x - 2:x + 3] - (ref - 20)) <= 3))


class TestStripLight(unittest.TestCase):
    """t010-move2 (owner-eye review h, hp10 spots a / b green + a light): beside a light strip the engine shades the new
    front in a soft band 3-15 px deep that the photo does not have (D-137), and where a joint gap runs into the strip
    the re-mix drew it grey (paint minus a fixed amount) instead of dark. Synthetic: a 5 px light strip between two
    dark old fronts, each split by a 2 px joint gap at x 199-200; the stand-in engine paints the quads flat."""
    H, W = 90, 400
    T, B_ = 40.0, 45.0                                                       # strip rows (real edges = map lines)

    def build(self, dip=0.75, photo_band=None):
        import cv2
        Hh, Ww = self.H, self.W
        photo = np.full((Hh, Ww), 40.0)
        yy, xx = np.mgrid[0:Hh, 0:Ww].astype(float)
        photo[(yy > self.T - 0.5) & (yy < self.B_ - 0.5)] = 200.0
        gap = (xx >= 199) & (xx <= 200) & ((yy < self.T - 0.5) | (yy > self.B_ - 0.5))
        photo[gap] = 6.0
        if photo_band is not None:                                          # a darker band in the photo by the strip
            d_up, d_dn = (self.T - 0.5) - yy, yy - (self.B_ - 0.5)
            band = ((d_up >= 3) & (d_up <= 10)) | ((d_dn >= 3) & (d_dn <= 10))
            photo[band & ~gap] *= photo_band
        self.photo = np.repeat(np.round(photo)[..., None], 3, axis=2).astype(np.uint8)
        t, b = self.T - 0.5, self.B_ - 0.5                                   # map lines on the real edges
        self.q = [np.array([[0.0, 0.0], [198.5, 0.0], [198.5, t], [0.0, t]]),
                  np.array([[200.5, 0.0], [Ww - 1.0, 0.0], [Ww - 1.0, t], [200.5, t]]),
                  np.array([[0.0, b], [198.5, b], [198.5, Hh - 1.0], [0.0, Hh - 1.0]]),
                  np.array([[200.5, b], [Ww - 1.0, b], [Ww - 1.0, Hh - 1.0], [200.5, Hh - 1.0]])]
        self.mask = near_polys(self.photo.shape, self.q, 1.0)
        sd = signed_dist_polys(self.photo.shape, self.q, EDGE_SD_REACH)
        paint = np.array([70.0, 95.0, 60.0])
        out = self.photo.astype(float)
        inside = sd <= 0
        mult = np.ones((Hh, Ww))
        if dip is not None:                                                  # engine shade: x dip at 5 px, gone by 14
            d_up, d_dn = (self.T - 0.5) - yy, yy - (self.B_ - 0.5)
            dd = np.where(yy < self.T, d_up, d_dn)
            mult = 1.0 - (1.0 - dip) * np.exp(-((dd - 5.0) / 3.5) ** 2)
        out[inside] = paint * mult[inside][:, None]
        self.out = np.clip(np.round(out), 0, 255).astype(np.uint8)
        self.sd, self.yy = sd, yy

    def luma(self, a):
        import cv2
        return cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(float)

    def rows(self, a, d, x0=20, x1=180):
        """mean luma of the row d px above the strip's top edge, columns x0..x1"""
        return float(self.luma(a)[int(round(self.T - 0.5 - d)), x0:x1].mean())

    def test_engine_shade_by_the_strip_follows_the_photo(self):
        self.build()
        lo = self.luma(self.out)
        self.assertLess(self.rows(self.out, 5) / self.rows(self.out, 18), 0.8)    # control: the stand-in has the band
        res, px = strip_edges(self.photo, self.out, self.mask, self.q)
        self.assertGreater(px, 0)
        ref = self.rows(res, 18)
        for d in range(3, 13):                                              # the photo is even: so is the render now
            self.assertAlmostEqual(self.rows(res, d) / ref, 1.0, delta=0.04, msg=d)
            dn = float(self.luma(res)[int(round(self.B_ - 0.5 + d)), 20:180].mean())
            self.assertAlmostEqual(dn / ref, 1.0, delta=0.04, msg=("under", d))
        lr = self.luma(res)
        deep = (self.sd < -16.0)
        self.assertTrue(np.array_equal(res[deep], self.out[deep]))           # beyond the band: the engine's paint
        far = self.sd < -4.0
        self.assertFalse(np.any(lr[far] < lo[far] - 0.5))                    # the light fix only lifts
        changed = (res != self.out).any(axis=2)
        self.assertFalse(changed[self.sd > 1.0 + 1e-9].any())                # D-115
        assert_no_bleed(self.photo, res, self.mask)
        self.assertEqual(exterior_bleed_pct(self.photo, res, self.mask), 0.0)

    def test_real_dark_band_in_the_photo_is_kept(self):
        """D-137: a band the photo really has (x0.8 at 3-10 px) is not lifted away, and a flat render is not darkened
        by it beyond the re-mix rows."""
        self.build(dip=0.8, photo_band=0.8)
        res, _ = strip_edges(self.photo, self.out, self.mask, self.q)
        for d in (4, 5, 6):                                                 # the photo's band (x0.8) stays a band
            self.assertLess(self.rows(res, d) / self.rows(res, 18), 0.86, d)
        self.build(dip=None, photo_band=0.8)
        res, _ = strip_edges(self.photo, self.out, self.mask, self.q)
        far = self.sd < -4.0
        self.assertTrue(np.array_equal(res[far], self.out[far]))             # never darkened

    def test_joint_gap_into_the_strip_stays_dark(self):
        self.build(dip=None)
        res, _ = strip_edges(self.photo, self.out, self.mask, self.q)
        lr = self.luma(res)
        paint_l = float(self.luma(np.array([[[70, 95, 60]]], np.uint8))[0, 0])
        for y in (int(self.T) - 3, int(self.T) - 2, int(self.B_) + 1, int(self.B_) + 2):
            for x in (199, 200):
                if self.mask[y, x]:
                    self.assertLess(lr[y, x], 0.35 * paint_l, (x, y))       # dark like the photo's gap, not grey


if __name__ == "__main__":
    unittest.main()
