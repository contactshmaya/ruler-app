__version__ = "T9p"
"""engine/thin_panel.py (T9p r2, T-113 follow-up, owner verdict point 10, own_075418 S2): a thin "panel" the agent
map puts in the gap between two fronts (x 131-156, ~22 px wide) is no panel - the engine painted the wood gap in the
front colour. A panel narrower than max_w_frac x the photo's long side (30 px on a 2016 px photo), standing between
fronts on both sides, is dropped (post_map, before the plinth rule). Wide panels, end panels (front on one side
only) and short pieces are kept. Synthetic maps, no photo. Fails first on T9p (09ef8dd): no engine.thin_panel."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import harness  # noqa: E402,F401  (the app bridge, T-085)
from engine import map_post as MP  # noqa: E402
from engine.rulepack import load_pack  # noqa: E402
from engine.quads import quads  # noqa: E402  (ruler-app copy, T-113 sync T9p: Ruler imports tools.quads)

SHAPE = (1512, 2016, 3)


def _spec(panel_w=22, left=True, right=True, kind="panel", shared=True):
    """Two drawers A (x 100-300) and B; a panel S between them, y 600-1400. shared: S uses A's / B's side lines."""
    x0, x1 = 300, 300 + panel_w
    lines = {"T": [[0, 600], [2016, 600]], "BOT": [[0, 1400], [2016, 1400]],
             "VA0": [[100, 0], [100, 1512]], "VA1": [[x0, 0], [x0, 1512]],
             "VB0": [[x1, 0], [x1, 1512]], "VB1": [[x1 + 200, 0], [x1 + 200, 1512]]}
    fronts = []
    if left:
        fronts.append({"id": "A", "kind": "drawer", "group": "B", "sides": ["T", "VA1", "BOT", "VA0"]})
    if right:
        fronts.append({"id": "B", "kind": "drawer", "group": "B", "sides": ["T", "VB1", "BOT", "VB0"]})
    if shared:
        sides = ["T", "VB0", "BOT", "VA1"]
    else:                                                  # its own lines, 2 px inside the fronts' sides
        lines.update({"SL": [[x0 + 2, 0], [x0 + 2, 1512]], "SR": [[x1 - 2, 0], [x1 - 2, 1512]]})
        sides = ["T", "SR", "BOT", "SL"]
    fronts.append({"id": "S", "kind": kind, "group": "B", "sides": sides})
    return {"lines": lines, "fronts": fronts}


def _ids(spec):
    return [f["id"] for f in spec["fronts"]]


class ThinPanel(unittest.TestCase):
    def setUp(self):
        from engine import thin_panel as TP
        self.TP = TP
        self.cfg = dict(TP.DEFAULTS, enabled=True)

    def test_10_1_thin_panel_between_fronts_dropped(self):
        for shared in (True, False):
            new, rep = self.TP.drop_thin_panels(_spec(shared=shared), SHAPE, self.cfg)
            self.assertEqual(_ids(new), ["A", "B"], shared)
            self.assertEqual([d["id"] for d in rep["dropped"]], ["S"])
            self.assertNotIn("SL", new["lines"])           # its own lines go with it
            self.assertIn("VA1", new["lines"])             # lines the fronts use stay
            self.assertEqual(quads(new)["A"].tolist(), quads(_spec())["A"].tolist())

    def test_10_2_wide_end_or_short_kept(self):
        for spec in (_spec(panel_w=40), _spec(right=False), _spec(left=False), _spec(kind="door")):
            new, rep = self.TP.drop_thin_panels(spec, SHAPE, self.cfg)
            self.assertIn("S", _ids(new))
            self.assertEqual(rep["dropped"], [])
        short = _spec()
        short["lines"]["T"] = [[0, 1380], [2016, 1380]]    # 20 px tall: not a strip between fronts
        short["fronts"][-1]["sides"][0] = "T"
        self.assertIn("S", _ids(self.TP.drop_thin_panels(short, SHAPE, self.cfg)[0]))

    def test_10_3_scales_with_the_photo(self):
        new, _ = self.TP.drop_thin_panels(_spec(panel_w=22), (756, 1008, 3), self.cfg)   # 22 px = 44 px at 2016
        self.assertIn("S", _ids(new))

    def test_10_5_photo_gap_dropped_light_filler_kept(self):
        """With the photo: a dark gap goes (own_075418 S2: L 40 vs 153 / 154); a strip of the fronts' colour or
        lighter is a real filler / carcass edge and stays (sh08 t7A B8: 159 vs 160 / 69)."""
        img = np.full(SHAPE, 200, np.uint8)
        img[600:1400, 100:300] = 150                       # drawer A
        img[600:1400, 322:522] = 150                       # drawer B
        img[600:1400, 300:322] = 40                        # the gap
        new, rep = self.TP.drop_thin_panels(_spec(), SHAPE, self.cfg, img)
        self.assertEqual(_ids(new), ["A", "B"])
        img[600:1400, 300:322] = 160                       # a light filler
        new, rep = self.TP.drop_thin_panels(_spec(), SHAPE, self.cfg, img)
        self.assertIn("S", _ids(new))
        self.assertEqual(rep["kept"][0]["id"], "S")

    def test_10_4_post_map_runs_it_pack_on_engine_off(self):
        self.assertFalse(self.TP.DEFAULTS["enabled"])
        pack = load_pack("kitchens", {"near_edge": {"enabled": False}, "plinth_rule": {"enabled": False}})
        self.assertTrue(pack["thin_panel"]["enabled"])
        img = np.full(SHAPE, 180, np.uint8)
        img[600:1400, 300:322] = 40                        # the gap
        new, rep = MP.post_map(_spec(), img, pack)
        self.assertEqual(_ids(new), ["A", "B"])
        self.assertTrue(rep["changed"])
        off = load_pack("kitchens", {"near_edge": {"enabled": False}, "plinth_rule": {"enabled": False},
                                     "thin_panel": {"enabled": False}})
        self.assertIn("S", _ids(MP.post_map(_spec(), img, off)[0]))
        chk = dict(_spec(), owner_checked="2026-12-27T00:00:00Z")
        self.assertIn("S", _ids(MP.post_map(chk, img, pack)[0]))   # a checked map is never changed


if __name__ == "__main__":
    unittest.main()
