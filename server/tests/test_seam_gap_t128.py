"""T-128 (CTO decision D-286, Ruler T12): seam gap centre + gap width. The live plinth step (cloud/plinths.py) runs the
pack's seam_gap last in its post_map call: a same-material seam's shared line moves onto the photo's gap centre and the
map gets seam_gaps [{line, gap_px, at}]. Its guard accepts exactly those changes. The render allow-list lets seam_gaps
through narrowly (cap 12 px, the line still where the step put it) and the render keeps the photo inside the gap.
Fail-safe: an unsure seam keeps today's one line exactly. Synthetic pictures only, $0.
Fails first on e62bb50: no engine.seam_gap, the step never moves a seam, the allow-list drops seam_gaps, the render
paints the gap."""
import copy
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.mapdoc import validate_map  # noqa: E402
from cloud.plinths import PlinthStep, undo_seam_gaps  # noqa: E402
from cloud.providers import YUVAL_AGENT, YuvalRenderEngine, engine_map, keep_seam_gaps  # noqa: E402
from engine.qa import assert_no_bleed, exterior_bleed_pct  # noqa: E402

H, W = 900, 1200
GAP_C, GAP_W, LINE_X = 599.0, 4.0, 603.0     # the photo's gap (centre, width); the agent's line 4 px to one side
GRAPHITE = "#5C5F66"


def _cover(x, a, b):
    return np.clip(np.minimum(x + 0.5, b) - np.maximum(x - 0.5, a), 0, 1)


def picture(gap_on=True, right=(215, 215, 215)):
    """Two light fronts x 300-599 / 599-900, y 200-700, on a mid wall, a 4 px dark gap between them at x 599."""
    img = np.full((H, W, 3), 120, np.float32)
    img[200:700, 300:599] = (215, 215, 215)
    img[200:700, 599:900] = right
    if gap_on:
        c = _cover(np.arange(W, dtype=np.float32), GAP_C - GAP_W / 2, GAP_C + GAP_W / 2)[:, None]
        img[200:700] = img[200:700] * (1 - c) + np.array((20, 20, 20), np.float32) * c   # r2: a real dark core
    img += np.random.default_rng(1).normal(0, 1.0, img.shape)
    return np.clip(np.round(img), 0, 255).astype(np.uint8)


def two_fronts(line_x=LINE_X):
    return validate_map({
        "lines": {"T": [[0.0, 200.0], [1200.0, 200.0]], "BOT": [[0.0, 700.0], [1200.0, 700.0]],
                  "VL": [[300.0, 0.0], [300.0, 900.0]], "C": [[line_x, 0.0], [line_x, 900.0]],
                  "VR": [[900.0, 0.0], [900.0, 900.0]]},
        "fronts": [{"id": "A", "type": "front", "kind": "door", "group": "U", "sides": ["T", "C", "BOT", "VL"]},
                   {"id": "B", "type": "front", "kind": "door", "group": "U", "sides": ["T", "VR", "BOT", "C"]}]})


def with_gap(line_x=GAP_C, **g):
    m = two_fronts(line_x)
    m["seam_gaps"] = [dict({"line": "C", "gap_px": GAP_W, "at": m["lines"]["C"], "source": "seam_gap T12"}, **g)]
    return m


class TestTheLiveStep(unittest.TestCase):
    def test_1_seam_moves_to_the_gap_centre_with_its_width(self):
        img, m = picture(), two_fronts()
        new, info = PlinthStep().apply(copy.deepcopy(m), img)
        self.assertEqual(info.get("seam_gaps"), ["C"], info)
        self.assertIsNone(info["kept"])
        for p in new["lines"]["C"]:
            self.assertAlmostEqual(p[0], GAP_C, delta=0.5)                # 603 -> ~599
        g = new["seam_gaps"]
        self.assertEqual([e["line"] for e in g], ["C"])
        self.assertAlmostEqual(g[0]["gap_px"], GAP_W, delta=0.8)
        self.assertEqual(g[0]["at"], new["lines"]["C"])
        self.assertEqual({k: v for k, v in new["lines"].items() if k != "C"},
                         {k: v for k, v in m["lines"].items() if k != "C"})
        self.assertEqual(validate_map(copy.deepcopy(new)), new)

    def test_2_failsafe_no_gap_in_the_photo_keeps_the_one_line(self):
        m = two_fronts()
        new, info = PlinthStep().apply(copy.deepcopy(m), picture(gap_on=False))
        self.assertNotIn("seam_gaps", new)
        self.assertEqual(new["lines"], m["lines"])
        self.assertNotIn("seam_gaps", info)

    def test_3_failsafe_material_step_keeps_the_one_line(self):
        m = two_fronts()
        new, info = PlinthStep().apply(copy.deepcopy(m), picture(right=(60, 110, 160)))
        self.assertNotIn("seam_gaps", new)
        self.assertEqual(new["lines"], m["lines"])

    def test_10_failsafe_edge_band_without_dark_core_keeps_the_one_line(self):
        """T-128 r2 (owner's eye FIX, own_075318 RR): the "gap" was the old fronts' warm edge band (RGB 117,91,74 |
        83,57,40 | 66,45,26 | 85,69,54 across it), no dark core - it must keep the one line."""
        img = picture(gap_on=False)
        img[200:700, 300:900] = (160, 168, 176)
        for x, rgb in zip(range(597, 601), ((117, 91, 74), (83, 57, 40), (66, 45, 26), (85, 69, 54))):
            img[200:700, x] = rgb[::-1]
        m = two_fronts()
        new, info = PlinthStep().apply(copy.deepcopy(m), img)
        self.assertNotIn("seam_gaps", new)
        self.assertEqual(new["lines"], m["lines"])
        self.assertNotIn("seam_gaps", info)

    def test_4_pack_off_keeps_the_one_line(self):
        m = two_fronts()
        new, info = PlinthStep({"seam_gap": {"enabled": False}}).apply(copy.deepcopy(m), picture())
        self.assertNotIn("seam_gaps", new)
        self.assertEqual(new["lines"], m["lines"])

    def test_5_guard_accepts_only_what_the_step_may_do(self):
        old = two_fronts()
        good = with_gap()
        self.assertEqual(undo_seam_gaps(old, good, ["C"]), old)
        self.assertIs(undo_seam_gaps(old, old, []), old)
        bad = [(with_gap(gap_px=12.5), ["C"]),                            # wider than the cap
               (with_gap(at=[[0.0, 0.0], [1.0, 1.0]]), ["C"]),            # stale "at"
               (with_gap(), []),                                          # an entry the step did not report
               (two_fronts(GAP_C), ["C"]),                                # a moved line without its entry
               (with_gap(line_x=LINE_X - 15.0), ["C"])]                   # moved too far (15 px)
        for new, lines in bad:
            self.assertIsNone(undo_seam_gaps(old, new, lines), (new.get("seam_gaps"), lines))
        moved_other = with_gap()
        moved_other["lines"]["VR"] = [[905.0, 0.0], [905.0, 900.0]]      # another line moved: the plinth guard refuses
        from cloud.plinths import only_plinths_changed
        self.assertFalse(only_plinths_changed(old, undo_seam_gaps(old, moved_other, ["C"])))


class TestAllowList(unittest.TestCase):
    def test_6_seam_gaps_pass_narrowly(self):
        self.assertEqual(engine_map(with_gap())["seam_gaps"], [{"line": "C", "gap_px": GAP_W}])   # line + width only
        for g in ({"gap_px": 12.5}, {"gap_px": 0}, {"gap_px": True}, {"line": "NOPE"},
                  {"at": [[GAP_C + 3, 0.0], [GAP_C + 3, 900.0]]}):
            self.assertNotIn("seam_gaps", engine_map(with_gap(**g)), g)
        self.assertNotIn("seam_gaps", engine_map(two_fronts()))


class TestKeepTheGap(unittest.TestCase):
    def _flat(self, img):
        out = img.copy()
        mask = np.zeros((H, W), bool)
        mask[199:701, 299:901] = True
        out[mask] = (102, 95, 92)                                         # a flat paint over both fronts and the gap
        return out, mask

    def test_7_core_back_to_the_photo_borders_never_lighter(self):
        img = picture()
        out, mask = self._flat(img)
        res, m2, px = keep_seam_gaps(img, out, mask, with_gap())
        rows = slice(300, 600)
        self.assertGreater(px, 0)
        np.testing.assert_array_equal(res[rows, 598:601], img[rows, 598:601])
        self.assertFalse(m2[rows, 598:601].any())
        self.assertTrue(m2[rows, 590:597].all() and m2[rows, 602:608].all())
        np.testing.assert_array_equal(res[rows, 590:596], out[rows, 590:596])      # the fronts keep their paint
        np.testing.assert_array_equal(res[rows, 603:608], out[rows, 603:608])
        self.assertLessEqual(int(res[rows, 596:603].max()), int(out[rows, 596:603].max()))   # no old-colour rim
        assert_no_bleed(img, res, m2)

    def test_8_failsafe_without_valid_gaps_nothing_changes(self):
        img = picture()
        out, mask = self._flat(img)
        for m in (two_fronts(GAP_C), with_gap(gap_px=13.0), with_gap(at=[[GAP_C + 3, 0.0], [GAP_C + 3, 900.0]])):
            res, m2, px = keep_seam_gaps(img, out, mask, m)
            self.assertIs(res, out)
            self.assertIs(m2, mask)
            self.assertEqual(px, 0)


class TestRealRender(unittest.TestCase):
    """The real render path (YuvalRenderEngine): the gap stays as photographed, both fronts painted, bleed 0.00 %."""

    @classmethod
    def setUpClass(cls):
        if YUVAL_AGENT not in sys.path:
            sys.path.insert(0, YUVAL_AGENT)
        cls.img = picture()
        cls.new, _ = PlinthStep().apply(two_fronts(), cls.img)
        cls.out, cls.mask, cls.info = YuvalRenderEngine().render(cls.img, cls.new, GRAPHITE)

    def test_9_gap_kept_fronts_painted_no_bleed(self):
        import render as R
        self.assertIs(R.RULER_SEAM_GAP_NO_JOINT, True)
        self.assertEqual(exterior_bleed_pct(self.img, self.out, self.mask), 0.0)
        self.assertGreater(self.info["seam_gap_px"], 0)
        rows = slice(300, 600)
        np.testing.assert_array_equal(self.out[rows, 598:601], self.img[rows, 598:601])
        for cols in (slice(400, 590), slice(608, 800)):                   # both fronts repainted
            self.assertTrue(self.mask[rows, cols].all())
            self.assertGreater(float(np.abs(self.out[rows, cols].astype(int) - self.img[rows, cols]).mean()), 40)


if __name__ == "__main__":
    unittest.main()
