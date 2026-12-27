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
from tests.test_render_t091 import TestGrainStablePerElement, _spec  # noqa: E402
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
        img = TestGrainStablePerElement.noisy()
        spec = _spec(m)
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
        spec = _spec(with_plinth(synthetic_map()))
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
        cls.img = TestGrainStablePerElement.noisy()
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

    def test_no_line_above_the_plinth_top(self):
        """rows just above and below the plinth's top line, inside B1: the same light as the front a little higher"""
        g = self.out_pl.astype(float).mean(2)
        ref = g[480:505, 110:290].mean()
        rows = g[508:528, 110:290].mean(1)
        self.assertLess(float(np.abs(rows - ref).max()), 3.0, rows.round(1).tolist())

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


if __name__ == "__main__":
    unittest.main()
