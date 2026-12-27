"""T-129 r3 (owner rule D-288): a plinth is never in front of a front; it is recessed by definition. Where a plinth's
quad overlaps a front's quad the front wins, whatever the map's `behind` lists say (own_hob_low: the leftmost plinth
drawn over the door above it left a dark line across the door's bottom). Synthetic kitchen only, $0.

Before the fix (photo_base.RULER_PLINTH_RECESSED = False) the whole plinth quad kept the engine's drawing (T-091), so
the plinth's top line became the front's edge inside the door: the overlap was no front for PHOTO_BASE.
"""
import copy
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.providers import YuvalRenderEngine  # noqa: E402
from engine.qa import assert_no_bleed  # noqa: E402
from tests import test_render_t091 as t091  # noqa: E402  (module import: its test classes do not run twice)
from tests.test_yuval_render import H, W, synthetic_map  # noqa: E402

COLOR = "#3B536B"
PLINTH = (100, 515, 500, 575)          # under B1 / B3 (base run bottom y 530): its top 15 px lie over the fronts
TOUCH = (100, 530, 500, 575)           # the same plinth starting at the fronts' bottom line (no overlap)
OVER = (106, 516, 494, 531)            # the overlap down to the fronts' bottom line, away from their sides


def with_plinth(m, behind=None, rect=PLINTH):
    m = copy.deepcopy(m)
    x0, y0, x1, y1 = rect
    m["lines"].update({"KT": [[0, y0], [W, y0]], "KB": [[0, y1], [W, y1]],
                       "KL": [[x0, 0], [x0, H]], "KR": [[x1, 0], [x1, H]]})
    k = {"id": "K1", "type": "plinth", "kind": "plinth", "sides": ["KT", "KR", "KB", "KL"]}
    if behind is not None:
        k["behind"] = list(behind)
    m["fronts"].append(k)
    return m


def box(x0, y0, x1, y1):
    b = np.zeros((H, W), bool)
    b[y0:y1, x0:x1] = True
    return b


def _pb():
    from cloud.providers import YUVAL_AGENT
    if YUVAL_AGENT not in sys.path:
        sys.path.insert(0, YUVAL_AGENT)
    import photo_base as PB
    return PB


class TestOverlapIsTheFronts(unittest.TestCase):
    """photo_base._photo: the overlap of a plinth and a front is labelled as the front (it is measured and drawn with
    it), with no `behind` on the plinth and with one; the plinth's own pixels below the fronts stay no front."""
    def labels(self, m):
        import cv2
        PB = _pb()
        img = t091.TestGrainStablePerElement.noisy()
        spec = t091._spec(m)
        eng = img.copy()
        for f in spec["fronts"]:
            if f.get("type", "front") in ("front", "plinth") and f.get("quote", True) is not False:
                mk = np.zeros(img.shape[:2], np.uint8)
                cv2.fillPoly(mk, [np.round(np.asarray(f["quad"])).astype(np.int32)], 1)
                eng[mk > 0] = (90, 70, 50)
        PB._CACHE.clear()
        return PB._photo(img, eng, spec, img.shape[1], None, set(), "clean", dict(PB.V3), PB.R10)["lbl"]

    def test_front_not_in_behind_keeps_the_overlap(self):
        lbl = self.labels(with_plinth(synthetic_map()))
        over = box(*OVER)
        self.assertEqual(int((lbl[over] == 0).sum()), 0, "overlap pixels given to the plinth")
        x0, _, x1, y1 = PLINTH
        below = box(x0 + 3, 540, x1 - 3, y1 - 3)                    # the plinth under the fronts: no front
        self.assertEqual(int((lbl[below] > 0).sum()), 0)

    def test_behind_list_still_works(self):
        lbl = self.labels(with_plinth(synthetic_map(), behind=["B1", "B3"]))
        self.assertEqual(int((lbl[box(*OVER)] == 0).sum()), 0)

    def test_helper_is_the_overlap_only(self):
        PB = _pb()
        spec = t091._spec(with_plinth(synthetic_map()))
        ov = PB.plinth_under_fronts(spec, (H, W)) > 0
        self.assertTrue(ov[box(*OVER)].all())
        self.assertFalse(ov[box(106, 535, 494, 570)].any())         # plinth only
        self.assertFalse(ov[box(106, 400, 494, 510)].any())         # front only


class TestRenderFrontWins(unittest.TestCase):
    """Full render: inside the front, the overlap is drawn as the front - pixel for pixel the render of the same plinth
    starting at the fronts' bottom line (no overlap: the front's own bottom edge next to a painted plinth), no plinth
    shade or line over it - and bleed stays 0.00 %."""
    @classmethod
    def setUpClass(cls):
        cls.img = t091.TestGrainStablePerElement.noisy()
        eng = YuvalRenderEngine()
        cls.base = synthetic_map()
        cls.out0, cls.mask0, _ = eng.render(cls.img, with_plinth(cls.base, rect=TOUCH), COLOR)
        cls.out_pl, cls.mask_pl, _ = eng.render(cls.img, with_plinth(cls.base), COLOR)

    def test_zero_bleed(self):
        for out, mask in ((self.out0, self.mask0), (self.out_pl, self.mask_pl)):
            assert_no_bleed(self.img, out, mask)

    def test_overlap_painted_as_the_front(self):
        over = box(*OVER)
        self.assertTrue(self.mask_pl[over].all())
        self.assertTrue(self.mask0[over].all())
        d = np.abs(self.out_pl.astype(int) - self.out0.astype(int)).max(2)
        self.assertEqual(int((d[over] > 1).sum()), 0, f"overlap px off the front's own render: max {int(d[over].max())}")

    def test_no_line_or_shade_rows(self):
        """row by row over the plinth's top line and the overlap (y 505-530), inside B1 and inside B3: the mean light of
        each row is the touching-plinth render's within 0.5 levels - no line along the plinth's top (with the fix off:
        0.68 / 0.72 at y 515-516) and no plinth shade over the front's bottom rows (-6.2 / -6.6 at y 528-529)"""
        g1, g0 = self.out_pl.astype(float).mean(2), self.out0.astype(float).mean(2)
        for x0, x1 in ((110, 290), (310, 490)):
            d = g1[505:531, x0:x1].mean(1) - g0[505:531, x0:x1].mean(1)
            self.assertLess(float(np.abs(d).max()), 0.5, (x0, np.round(d, 2).tolist()))

    def test_plinth_below_still_painted(self):
        below = box(106, 540, 494, 570)
        self.assertTrue(self.mask_pl[below].all())
        self.assertTrue(np.any(self.out_pl[below] != self.img[below]))


class TestFrontBehindAPlinth(unittest.TestCase):
    """A front's `behind` naming a plinth covers nothing (engine/masks.recessed_ids, Ruler T12 r3): the overlap is not
    hidden (providers.hidden_mask) and stays in the front's visible quad (masks.visible_quad_mask)."""
    def test_hidden_mask_ignores_plinths(self):
        from cloud.providers import hidden_mask
        m = with_plinth(synthetic_map())
        b1 = next(f for f in m["fronts"] if f["id"] == "B1")
        b1["behind"] = ["K1"]
        self.assertIsNone(hidden_mask(m, (H, W, 3)))
        k = next(f for f in m["fronts"] if f["id"] == "K1")
        k["type"] = "appliance"                                     # any other part still hides what is behind it
        hid = hidden_mask(m, (H, W, 3))
        self.assertTrue(hid is not None and hid[box(110, 518, 290, 528)].all())

    def test_visible_quad_keeps_the_overlap(self):
        from engine.masks import recessed_ids, visible_quad_mask
        from engine.quads import quads
        m = with_plinth(synthetic_map())
        b1 = next(f for f in m["fronts"] if f["id"] == "B1")
        b1["behind"] = ["K1"]
        self.assertEqual(recessed_ids(m), frozenset({"K1"}))
        vq = visible_quad_mask((H, W), b1, quads(m), recessed_ids(m))
        self.assertTrue(vq[box(110, 518, 290, 528)].all())


class TestPanelOverAPlinth(unittest.TestCase):
    """T-129 r3 follow-up: a side panel (type "panel") standing over a plinth wins too - the plinth never paints over
    it (render.RULER_PLINTH_UNDER_PANELS) and the overlap is no plinth for PHOTO_BASE (photo_base.plinth_under_fronts).
    T-132 B: the panel is now painted (engine_map hands it to the engine as a kind "panel" front), so the overlap is the
    panel's paint, not the photo; that it is the panel's own render, untouched by the plinth, is checked pixel for
    pixel in tests/test_render_t132_panels.py (test_plinth_never_covers_the_panel)."""
    @classmethod
    def setUpClass(cls):
        cls.img = t091.TestGrainStablePerElement.noisy()
        m = with_plinth(synthetic_map())
        b1 = next(f for f in m["fronts"] if f["id"] == "B1")
        b1["type"], b1["kind"] = "panel", "panel"
        cls.map = m
        cls.out, cls.mask, _ = YuvalRenderEngine().render(cls.img, m, COLOR)

    def test_zero_bleed(self):
        assert_no_bleed(self.img, self.out, self.mask)

    def test_plinth_not_over_the_panel(self):
        """B1 (100..300 x ..530) over the plinth, away from its sides, above its bottom line (row 530 is the panel's
        edge pixel, shared with the plinth below): painted as the panel (T-132 B; before: the photo's) - in the paint
        mask, changed, and down to 2 px above its bottom line (the edge rows hold the front's own edge shade) the same
        paint as the panel's rows just above the plinth (within 6 levels row mean)"""
        over = box(106, 516, 296, 530)
        self.assertTrue(self.mask[over].all())
        self.assertTrue(np.all(np.any(self.out[over] != self.img[over], axis=1)), "panel overlap not painted")
        g = self.out.astype(float).mean(2)
        above = float(g[500:514, 106:296].mean())
        rows = g[516:528, 106:296].mean(1)
        self.assertLess(float(np.abs(rows - above).max()), 6.0, np.round(rows - above, 2).tolist())

    def test_plinth_still_painted_beside_and_below(self):
        for b in (box(306, 518, 494, 528), box(106, 540, 494, 570)):  # under B3 (a front's paint); the plinth below
            self.assertTrue(self.mask[b].all())
            self.assertTrue(np.all(np.any(self.out[b] != self.img[b], axis=1)))

    def test_overlap_is_no_plinth_for_photo_base(self):
        PB = _pb()
        ov = PB.plinth_under_fronts(t091._spec(self.map), (H, W)) > 0
        self.assertTrue(ov[box(106, 516, 296, 531)].all())


if __name__ == "__main__":
    unittest.main()
