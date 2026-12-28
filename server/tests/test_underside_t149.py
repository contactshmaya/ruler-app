"""T-149 (D-295, design 2026-12-27_underside-part-type.md rev 2): the wall-cabinet underside cover.

- The map holds the strip a wall cabinet shows from below (type "underside", top side = the doors' bottom line) and a
  mark per cabinet (`underside_covers`: fronts, cover, depth_mm, strip, extra_work). validate_map checks the ids, the
  depth (> 0, <= 3000) and facing (front | side | under); an old map round-trips unchanged.
- The picture paints the strip only while its cabinet's mark is on (a strip no entry names counts as on: the map found
  it). `engine_map` hands it to Yuval's engine as one of its own strips (type "strip", kind "underside"): the new colour
  on the photo's own shade, so it stays darker than the doors by about the photo's ratio. One vendor change (r2):
  photo_base.RULER_UNDERSIDE_FRONT_WINS lets the doors keep the row they share with the strip (SOURCES.md entry).
- Bleed 0.00 %; the render of a map without a painted strip is pixel-identical to the map without the strip.
Synthetic kitchen only, $0.
"""
import copy
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.mapdoc import MapInvalid, validate_map  # noqa: E402
from cloud.providers import YuvalRenderEngine, engine_map, underside_painted  # noqa: E402
from engine.qa import assert_no_bleed, exterior_bleed_pct  # noqa: E402
from engine.quads import quads  # noqa: E402
from tests import test_render_t091 as t091  # noqa: E402  (module import: its test classes do not run twice)
from tests.test_yuval_render import H, W, inner, synthetic_map  # noqa: E402

COLOR = "#3B536B"
UB_Y = 260                      # the wall row's bottom line (synthetic_map "UB" at 520 x 0.5)
US_Y = 276                      # the strip's back edge at the wall
DARK = 0.62                     # the photographed underside: this much of the doors' level


def by_id(m, fid):
    return next(f for f in m["fronts"] if f["id"] == fid)


def under_map(cover=None, entry=True):
    """U1-U3 (one wall cabinet run) with its underside strip UD1 under them (top = their bottom line UB). cover=None and
    entry=False: no underside_covers entry (the default: on)."""
    m = synthetic_map()
    m["lines"]["US"] = [[0, US_Y], [W, US_Y]]
    m["fronts"].append({"id": "UD1", "type": "underside", "kind": "underside", "facing": "under",
                        "sides": ["UB", "V3", "US", "V0"]})
    if entry:
        c = {"fronts": ["U1", "U2", "U3"], "cover": True if cover is None else cover, "strip": "UD1", "depth_mm": 320}
        m["underside_covers"] = [c]
    return m


def photo():
    """The synthetic kitchen with the cabinets' undersides photographed darker under U1-U3 (generated, no photo)."""
    img = t091.TestGrainStablePerElement.noisy().astype(np.float32)
    x0, x1 = 100, int(round(1101.5 * W / 1800))
    img[UB_Y:US_Y, x0:x1] = img[UB_Y:US_Y, x0:x1] * 0 + np.array([228, 230, 232], np.float32) * DARK
    img[UB_Y:US_Y, x0:x1] += np.random.default_rng(1).normal(0, 2.0, (US_Y - UB_Y, x1 - x0, 3))
    return np.clip(img, 0, 255).astype(np.uint8)


def lin_luma(img):
    x = img.astype(np.float64) / 255.0
    x = np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)
    return 0.0722 * x[..., 0] + 0.7152 * x[..., 1] + 0.2126 * x[..., 2]


def luma(img):
    b, g, r = img[..., 0].astype(float), img[..., 1].astype(float), img[..., 2].astype(float)
    return 0.114 * b + 0.587 * g + 0.299 * r


class TestMapChecks(unittest.TestCase):
    def test_marked_map_is_valid_and_kept(self):
        m = validate_map(under_map())                     # (B4's old quote false gets its D-96 class once)
        self.assertEqual(m["underside_covers"], under_map()["underside_covers"])
        self.assertEqual(by_id(m, "UD1"), by_id(under_map(), "UD1"))
        self.assertEqual(validate_map(copy.deepcopy(m)), m)

    def test_old_map_round_trips_unchanged(self):
        m = validate_map(synthetic_map())
        self.assertNotIn("underside_covers", m)
        self.assertEqual(validate_map(copy.deepcopy(m)), m)

    def test_strip_takes_no_elevation_code(self):
        """The strip is no cabinet of the elevation: the doors keep their codes (it would take a W and push them)."""
        from cloud.elevation import analyse_map
        import json
        dump = lambda m: json.dumps(analyse_map(m, W, H)["walls"], sort_keys=True, default=lambda x: x.tolist())
        self.assertEqual(dump(synthetic_map()), dump(under_map()))

    def test_missing_front_or_strip_is_refused(self):
        m = under_map()
        m["underside_covers"][0]["fronts"].append("U9")
        with self.assertRaises(MapInvalid):
            validate_map(m)
        m = under_map()
        m["underside_covers"][0]["strip"] = "UD9"
        with self.assertRaises(MapInvalid):
            validate_map(m)

    def test_depth_must_be_above_0_and_at_most_3000(self):
        for bad in (0, -5, 3001, "320"):
            m = under_map()
            m["underside_covers"][0]["depth_mm"] = bad
            with self.assertRaises(MapInvalid, msg=repr(bad)):
                validate_map(m)
        for ok in (0.5, 320, 3000):
            m = under_map()
            m["underside_covers"][0]["depth_mm"] = ok
            validate_map(m)

    def test_cover_and_fronts_required(self):
        for k in ("cover", "fronts"):
            m = under_map()
            del m["underside_covers"][0][k]
            with self.assertRaises(MapInvalid, msg=k):
                validate_map(m)
        m = under_map()
        m["underside_covers"][0]["fronts"] = []
        with self.assertRaises(MapInvalid):
            validate_map(m)

    def test_facing_takes_front_side_under(self):
        for ok in ("front", "side", "under"):
            m = synthetic_map()
            m["fronts"][0]["facing"] = ok
            validate_map(m)
        m = synthetic_map()
        m["fronts"][0]["facing"] = "below"
        with self.assertRaises(MapInvalid):
            validate_map(m)

    def test_underside_part_is_never_quoted(self):
        m = under_map()
        by_id(m, "UD1")["quote"] = True                  # an underside is no front: priced through its mark only
        out = validate_map(m)
        self.assertNotIn("quote", by_id(out, "UD1"))


class TestEngineMap(unittest.TestCase):
    def test_marked_strip_goes_in_as_an_engine_strip(self):
        em = {f["id"]: f for f in engine_map(under_map())["fronts"]}
        self.assertEqual(em["UD1"], {"id": "UD1", "type": "strip", "kind": "underside",
                                     "sides": ["UB", "V3", "US", "V0"], "group": "U"})

    def test_mark_off_leaves_it_out(self):
        self.assertNotIn("UD1", [f["id"] for f in engine_map(under_map(cover=False))["fronts"]])

    def test_strip_with_no_entry_counts_as_on(self):
        self.assertEqual(underside_painted(under_map(entry=False)), {"UD1": None})
        self.assertIn("UD1", [f["id"] for f in engine_map(under_map(entry=False))["fronts"]])

    def test_entry_without_strip_paints_nothing(self):
        m = synthetic_map()
        m["underside_covers"] = [{"fronts": ["U1"], "cover": True, "depth_mm": 300}]
        self.assertEqual(engine_map(m), engine_map(synthetic_map()))

    def test_old_map_engine_copy_unchanged(self):
        m = synthetic_map()
        self.assertEqual(underside_painted(m), {})
        self.assertEqual([f["id"] for f in engine_map(m)["fronts"]], ["U1", "U2", "U3", "B1", "B2", "B3"])

    def test_saved_map_not_changed(self):
        m = under_map()
        before = copy.deepcopy(m)
        engine_map(m)
        self.assertEqual(m, before)


class TestRender(unittest.TestCase):
    """Three renders: the strip marked on, marked off, and the map without it."""
    @classmethod
    def setUpClass(cls):
        cls.img = photo()
        eng = YuvalRenderEngine()
        cls.map = under_map()
        cls.out, cls.mask, cls.info = eng.render(cls.img, cls.map, COLOR)
        cls.out_off, cls.mask_off, _ = eng.render(cls.img, under_map(cover=False), COLOR)
        cls.out_old, cls.mask_old, _ = eng.render(cls.img, synthetic_map(), COLOR)
        cls.q = quads(cls.map)

    def test_zero_bleed(self):
        for out, mask in ((self.out, self.mask), (self.out_off, self.mask_off), (self.out_old, self.mask_old)):
            assert_no_bleed(self.img, out, mask)
            self.assertEqual(exterior_bleed_pct(self.img, out, mask), 0.0)

    def test_painted_when_the_mark_is_on(self):
        core = np.zeros((H, W), bool)
        core[UB_Y + 3:US_Y - 3, 110:540] = True
        self.assertTrue(self.mask[core].all())
        self.assertGreater(float(np.any(self.out != self.img, axis=2)[core].mean()), 0.95)

    def test_not_painted_when_the_mark_is_off(self):
        """Mark off = exactly the render of the map without the strip (the strip keeps the photo)."""
        self.assertTrue(np.array_equal(self.out_off, self.out_old))
        self.assertTrue(np.array_equal(self.mask_off, self.mask_old))
        core = np.zeros((H, W), bool)
        core[UB_Y + 3:US_Y - 3, 110:540] = True
        self.assertFalse(self.mask_off[core].any())

    def test_darker_than_the_door_by_about_the_photo_ratio(self):
        core = np.zeros((H, W), bool)
        core[UB_Y + 3:US_Y - 3, 110:540] = True
        door = inner(self.q["U2"], self.img.shape)
        Lp = luma(self.img)
        Lr = luma(self.out)
        photo_ratio = float(np.median(Lp[core]) / np.median(Lp[door]))
        render_ratio = float(np.median(Lr[core]) / np.median(Lr[door]))
        self.assertLess(render_ratio, 0.9, f"render {render_ratio:.3f}, photo {photo_ratio:.3f}")
        self.assertLess(abs(render_ratio / photo_ratio - 1), 0.15, f"render {render_ratio:.3f}, photo {photo_ratio:.3f}")

    def test_light_ratio_to_the_door_is_the_photos(self):
        """export_web.RULER_UNDERSIDE_TONE: the strip's light against its door (linear luminance, medians) is the photo's,
        within 3 % (render.py's strip alone, before the look step re-levels the doors: off by 28 % on the owner's
        low-angle photo, 0.37 against 0.52 in sRGB)."""
        core = np.zeros((H, W), bool)
        core[UB_Y + 3:US_Y - 3, 110:540] = True
        door = inner(self.q["U2"], self.img.shape)
        Yp, Yr = lin_luma(self.img), lin_luma(self.out)
        photo_ratio = float(np.median(Yp[core]) / np.median(Yp[door]))
        render_ratio = float(np.median(Yr[core]) / np.median(Yr[door]))
        self.assertLess(abs(render_ratio / photo_ratio - 1), 0.03, f"render {render_ratio:.4f}, photo {photo_ratio:.4f}")

    def test_new_colour_on_the_strip(self):
        """Same hue as the door (the fronts' material and shade, D-295): the strip's colour is the door's, darker."""
        core = np.zeros((H, W), bool)
        core[UB_Y + 3:US_Y - 3, 110:540] = True
        door = inner(self.q["U2"], self.img.shape)
        s = np.median(self.out[core].astype(float), 0)
        d = np.median(self.out[door].astype(float), 0)
        cs, cd = s / max(s.sum(), 1e-6), d / max(d.sum(), 1e-6)
        self.assertLess(float(np.abs(cs - cd).max()), 0.03, f"strip {s}, door {d}")

    def test_no_photo_line_between_door_and_strip(self):
        """On the shared line every row from the door into the strip is painted (no old-colour row left between)."""
        band = np.zeros((H, W), bool)
        band[UB_Y - 3:UB_Y + 4, 110:540] = True
        self.assertTrue(self.mask[band].all())

    def test_doors_unchanged_by_the_strip(self):
        """The strip never reaches a door's colour, light or grain patches: U1, U3 and the base fronts are pixel-identical
        to the render without the strip; U2 differs by at most 1 level (the per-front grain gain, see
        TestDoorGrainGainCause). Before photo_base.RULER_UNDERSIDE_FRONT_WINS: U2 13 px up to 8 levels (a 5 x 5
        synthetic-grain patch)."""
        d = np.abs(self.out.astype(int) - self.out_old.astype(int)).max(2)
        for fid in ("U1", "U3", "B1", "B2", "B3"):
            m = inner(self.q[fid], self.img.shape)
            self.assertEqual(int((d[m] > 0).sum()), 0, fid)
        m = inner(self.q["U2"], self.img.shape)
        self.assertEqual(int((d[m] > 1).sum()), 0, f"U2 max {int(d[m].max())}")


class TestDoorGrainGainCause(unittest.TestCase):
    """The one door difference left, pinned to its cause (in process, Yuval's export_web.render_job, three renders).

    photo_base fits each front's grain gain so that, after the page's JPEG, its noise matches the photo's
    (_grain_fit_per_front, T-093). The noise is read 16 px inside the front's own outline, but the activity filter that
    picks the calm pixels (_sig_by_label: blur 2 + Laplacian + blur 3) reaches ~15 px further, into the 8 x 8 JPEG blocks
    that hold both the doors' bottom rows and the strip (rows 256-263 here). So the strip's new paint changes U2's measured
    noise after the JPEG by up to 1.3 % (the three readings 3.0777 / 1.3771 / 1.7838 -> 3.0786 / 1.3722 / 1.8074,
    measured 2026-12-28), its fitted gain slightly, and U2's grain by at most 1 level (1,364 of 23,625 inner px).
    Asserted: (1) the page entering the grain fit is pixel-identical on every door; (2) the photo's and the base page's
    noise (sb, s0) are identical for every front; (3) only U2's post-JPEG noise readings change; (4) with the strip on but
    those post-JPEG readings replayed from the no-strip render (so every grain gain is the no-strip one), every door is
    pixel-identical to the no-strip render, after the grain fit and at the end. A measurement of the delivered JPEG,
    not paint or light from the strip."""
    @classmethod
    def setUpClass(cls):
        import json
        import tempfile
        import cv2
        from cloud import providers as P
        ew = P._yuval_engine()
        import photo_base as pb
        cls.img = photo()
        eng = YuvalRenderEngine()
        cls.runs = []
        og, osig, ofin = pb.grain_fit, pb._sig_by_label, ew._ruler_finish
        try:
            # no strip / strip / strip with the no-strip post-JPEG noise readings replayed
            for m, replay in ((synthetic_map(), None), (under_map(), None), (under_map(), 0)):
                cap = {"grain_in": None, "grain_out": None, "final": None, "sig": []}
                src = None if replay is None else cls.runs[replay]["sig"]

                def gf(base, *a, _c=cap, **k):
                    _c["grain_in"] = base.copy()
                    r = og(base, *a, **k)
                    _c["grain_out"] = r[0].copy()
                    return r

                def sig(*a, _c=cap, _src=src, **k):
                    r = osig(*a, **k)
                    n = len(_c["sig"])
                    _c["sig"].append(dict(r))
                    if _src is not None and n >= 2:            # calls 0, 1: the photo's and the base page's noise
                        return dict(_src[n])
                    return r

                def fin(*a, _c=cap, **k):
                    r = ofin(*a, **k)
                    _c["final"] = np.array(r, copy=True)
                    return r
                pb.grain_fit, pb._sig_by_label, ew._ruler_finish = gf, sig, fin
                with tempfile.TemporaryDirectory(prefix="t149_") as d:
                    ok, buf = cv2.imencode(".png", cls.img)        # lossless bytes; the engine reads by content
                    with open(os.path.join(d, "work.jpg"), "wb") as fh:
                        fh.write(buf.tobytes())
                    with open(os.path.join(d, "map_final.json"), "w", encoding="utf-8") as fh:
                        json.dump(P.engine_map(m), fh)
                    ew.render_job((d, COLOR, eng.style, W, eng.quality, eng.grow, eng.margin, "map_final.json", None))
                cls.runs.append(cap)
        finally:
            pb.grain_fit, pb._sig_by_label, ew._ruler_finish = og, osig, ofin
        cls.q = quads(under_map())
        cls.u2 = 1 + [f["id"] for f in engine_map(under_map())["fronts"]].index("U2")   # photo_base label of U2

    def _diff(self, a, b, fid):
        d = np.abs(a.astype(int) - b.astype(int)).max(2)
        return d[inner(self.q[fid], self.img.shape)]

    def test_page_before_the_grain_fit_is_identical_on_every_door(self):
        a, b = self.runs[0]["grain_in"], self.runs[1]["grain_in"]
        for fid in ("U1", "U2", "U3", "B1", "B2", "B3"):
            self.assertEqual(int((self._diff(a, b, fid) > 0).sum()), 0, fid)

    def test_only_u2s_post_jpeg_noise_changes(self):
        sa, sb = self.runs[0]["sig"], self.runs[1]["sig"]
        self.assertEqual(len(sa), len(sb))
        self.assertEqual(sa[:2], sb[:2])                      # the photo's noise and the base page's: identical
        changed = {i for x, y in zip(sa[2:], sb[2:]) for i in x if abs(x[i] - y.get(i, -1.0)) > 1e-9}
        self.assertEqual(changed, {self.u2})
        for x, y in zip(sa[2:], sb[2:]):
            self.assertLess(abs(y[self.u2] / x[self.u2] - 1), 0.02)

    def test_u2s_no_strip_grain_gain_leaves_every_door_identical(self):
        a, b, c = self.runs
        self.assertEqual(c["sig"][:2], a["sig"][:2])          # the replay touched only the post-JPEG readings
        self.assertGreater(int((self._diff(a["final"], b["final"], "U2") > 0).sum()), 0)   # the effect is there...
        for key in ("grain_out", "final"):                    # ...and gone with U2's no-strip gain, nothing else left
            for fid in ("U1", "U2", "U3", "B1", "B2", "B3"):
                self.assertEqual(int((self._diff(a[key], c[key], fid) > 0).sum()), 0, f"{key} {fid}")


def sloped(m):
    """the wall run's bottom line UB sloped by 5 px over the width (as on a low-angle photo): the doors' bottom pixels
    are partly covered, so the engine draws them anti-aliased"""
    m["lines"]["UB"] = [[0, UB_Y], [W, UB_Y + 5]]
    if "US" in m["lines"]:
        m["lines"]["US"] = [[0, US_Y], [W, US_Y + 5]]
    return m


class TestSlopedLineDoorCause(unittest.TestCase):
    """r4 (the owner's low-angle photo: door N1 moved by up to 2 levels, 931 px, with the strip on): on a sloped shared
    line the doors' partly covered bottom pixels are painted as door with or without the strip
    (photo_base._underside_and_fronts: the engine's anti-aliased fill). Left: pixels the door touches by under ~1.2 %
    (its paint there rounds to no change without the strip, so the no-strip photo preparation leaves them out), and the
    per-front grain readings after the JPEG (TestDoorGrainGainCause). Asserted: every door within 1 level; and with the
    no-strip photo preparation (photo_base._photo) and the no-strip post-JPEG grain readings, the strip render's doors are
    pixel-identical - nothing else in the pipeline reaches a door."""
    @classmethod
    def setUpClass(cls):
        import json
        import tempfile
        import cv2
        from cloud import providers as P
        ew = P._yuval_engine()
        import photo_base as pb
        cls.img = photo()
        eng = YuvalRenderEngine()
        cls.finals, prep = [], {}
        ophoto, ofin, osig = pb._photo, ew._ruler_finish, pb._sig_by_label
        sig_off = []
        try:
            for m, use_off_prep in ((sloped(synthetic_map()), False), (sloped(under_map()), False),
                                    (sloped(under_map()), True)):
                cap = {}

                def ph(*a, _u=use_off_prep, **k):
                    r = ophoto(*a, **k)
                    prep.setdefault("off", r)
                    return prep["off"] if _u else r

                def fin(*a, _c=cap, **k):
                    r = ofin(*a, **k)
                    _c["final"] = np.array(r, copy=True)
                    return r

                def sig(*a, _u=use_off_prep, _n=[0], **k):
                    r = osig(*a, **k)
                    if not _u and not prep.get("off_done"):
                        sig_off.append(dict(r))
                    i = _n[0]
                    _n[0] += 1
                    return dict(sig_off[i]) if (_u and i >= 2) else r
                pb._photo, ew._ruler_finish, pb._sig_by_label = ph, fin, sig
                pb._CACHE.clear()
                with tempfile.TemporaryDirectory(prefix="t149_") as d:
                    ok, buf = cv2.imencode(".png", cls.img)        # lossless bytes; the engine reads by content
                    with open(os.path.join(d, "work.jpg"), "wb") as fh:
                        fh.write(buf.tobytes())
                    with open(os.path.join(d, "map_final.json"), "w", encoding="utf-8") as fh:
                        json.dump(P.engine_map(m), fh)
                    ew.render_job((d, COLOR, eng.style, W, eng.quality, eng.grow, eng.margin, "map_final.json", None))
                cls.finals.append(cap["final"])
                prep["off_done"] = True
        finally:
            pb._photo, ew._ruler_finish, pb._sig_by_label = ophoto, ofin, osig
            pb._CACHE.clear()
        cls.q = quads(sloped(under_map()))

    def _d(self, a, b, fid):
        return np.abs(a.astype(int) - b.astype(int)).max(2)[inner(self.q[fid], self.img.shape)]

    def test_doors_within_one_level(self):
        for fid in ("U1", "U2", "U3", "B1", "B2", "B3"):
            self.assertLessEqual(int(self._d(self.finals[0], self.finals[1], fid).max()), 1, fid)

    def test_with_the_no_strip_photo_prep_and_grain_readings_every_door_is_identical(self):
        for fid in ("U1", "U2", "U3", "B1", "B2", "B3"):
            self.assertEqual(int((self._d(self.finals[0], self.finals[2], fid) > 0).sum()), 0, fid)

if __name__ == "__main__":
    unittest.main()
