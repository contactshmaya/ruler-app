"""T-149 (D-295, design 2026-12-27_underside-part-type.md rev 2): the wall-cabinet underside cover.

- The map holds the strip a wall cabinet shows from below (type "underside", top side = the doors' bottom line) and a
  mark per cabinet (`underside_covers`: fronts, cover, depth_mm, strip, extra_work). validate_map checks the ids, the
  depth (> 0, <= 3000) and facing (front | side | under); an old map round-trips unchanged.
- The picture paints the strip only while its cabinet's mark is on (a strip no entry names counts as on: the map found
  it). `engine_map` hands it to Yuval's engine as one of its own strips (type "strip", kind "underside"): the new colour
  on the photo's own shade, so it stays darker than the doors by about the photo's ratio. No vendor change.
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
        """The doors keep their colour and light with the strip (it is outside the rows, sizes and light): each door's
        median within 1 level of the render without the strip, and at most 0.1 % of its inner px more than 1 level off.
        (Measured 2026-12-28: U2 13 of 23,625 px, one 5 x 5 grain patch, up to 8 levels; U1 / U3 / B1 / B2 none.)"""
        d = np.abs(self.out.astype(int) - self.out_old.astype(int)).max(2)
        for fid in ("U1", "U2", "U3", "B1", "B2"):
            m = inner(self.q[fid], self.img.shape)
            med = np.abs(np.median(self.out[m].astype(float), 0) - np.median(self.out_old[m].astype(float), 0)).max()
            self.assertLessEqual(float(med), 1.0, fid)
            self.assertLessEqual(int((d[m] > 1).sum()), int(0.001 * m.sum()), fid)


if __name__ == "__main__":
    unittest.main()
