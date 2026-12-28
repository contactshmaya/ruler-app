__version__ = "T9q"
"""T-138 (075418 dishwasher end): at an appliance end the cabinet's own side can show as a light strip
between the plinth's end and the appliance, separated from the plinth by a full-height vertical edge. The plinth is
shaded towards that side, so the strip has about the plinth's lit colour (within end_de of the run's plinth colour)
and the visible-end search (setback_de, unchanged) takes the strip for plinth and ends at the appliance. side_strip:
the strip's inner edge is the end when the plinth is followed to it step by step (no jump >= setback_de: shading, not
a new object), the strip differs from the plinth beside it by >= setback_de at every height of the plinth, and it runs
on to the end found so far. engine/plinth.py T9q r5 `side_strip` (Ruler tests/test_plinth_side_strip.py). Synthetic
pictures only. $0."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import harness  # noqa: E402,F401  (the app bridge)
from engine import plinth as PL  # noqa: E402
from engine.quads import quads  # noqa: E402
from engine.rulepack import load_pack  # noqa: E402


def spec():
    """Door A (x 100-262) and a dishwasher of the map from x 264 to 400, down to the floor."""
    lines = {"T": [[0, 100], [600, 100]], "BOT": [[0, 300], [600, 300]], "V100": [[100, 50], [100, 400]],
             "V262": [[262, 50], [262, 400]], "V264": [[264, 50], [264, 400]], "V400": [[400, 50], [400, 400]],
             "FB": [[0, 370], [600, 370]]}
    return {"lines": lines, "fronts": [
        {"id": "A", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V262", "BOT", "V100"]},
        {"id": "DW", "type": "appliance", "kind": "appliance", "group": "B", "sides": ["T", "V400", "FB", "V264"]}]}


def scene(end=230, strip=105, joint=True, strip_rows=(300, 360), after=105):
    """075418-like: the plinth (grey 110) shades down to 60 over the last 30 px before `end`, a thin dark joint, then
    the cabinet side (`strip`, about the plinth's lit colour) up to x 249, a dark gap, the dishwasher from 258."""
    img = np.full((420, 600, 3), 200, np.uint8)
    img[360:] = 170                                      # floor
    img[100:300, 100:262] = 150                          # door
    img[300:360, 100:end] = 110                          # plinth
    for i, x in enumerate(range(end - 30, end)):
        img[300:360, x] = int(round(110 - 50 * (i + 1) / 30.0))   # shade towards the cabinet side
    if joint:
        img[300:360, end - 1:end + 1] = 30
    img[300:360, end + 1:249] = after                    # beyond the joint (plinth board or cabinet side)
    if strip is not None:
        img[strip_rows[0]:strip_rows[1], end + 1:249] = strip
    img[300:360, 249:258] = 35                           # dark gap
    img[300:370, 258:400] = 235                          # dishwasher
    return img


def right_end(img, on=True):
    c = dict(load_pack("kitchens")["plinth_rule"], side_strip=on)
    new, rep = PL.add_plinths(spec(), img, c)
    Q = quads(new)
    pls = [Q[f["id"]] for f in new["fronts"] if f.get("type") == "plinth"]
    return max(max(q[1][0], q[2][0]) for q in pls), rep


class SideStripTest(unittest.TestCase):
    def test_shaded_plinth_then_light_side_strip_ends_at_the_strip(self):
        x, rep = right_end(scene())
        self.assertLessEqual(abs(x - 230), 2.0, (x, rep["plinths"]))

    def test_without_the_switch_the_end_is_the_appliance_side(self):
        x, rep = right_end(scene(), on=False)
        self.assertGreater(x, 240, (x, rep["plinths"]))

    def test_strip_only_in_the_top_half_is_no_cabinet_side(self):
        """Not a full-height edge (an appliance foot / a reflection over the plinth): no change."""
        x0, _ = right_end(scene(), on=False)
        x, rep = right_end(scene(strip_rows=(300, 328), after=70))
        self.assertGreater(x, 240, (x, x0, rep["plinths"]))

    def test_plinth_board_joint_is_no_end(self):
        """A dark joint with the same shaded plinth beyond it: no strip, no change."""
        x0, _ = right_end(scene(strip=None, after=70), on=False)
        x, rep = right_end(scene(strip=None, after=70))
        self.assertAlmostEqual(x, x0, delta=0.5, msg=(x, rep["plinths"]))

    def test_never_beyond_the_door_edge(self):
        for img in (scene(), scene(end=240)):
            x, rep = right_end(img)
            self.assertLessEqual(x, 262.5, (x, rep["plinths"]))

    def test_pack_has_it_on(self):
        self.assertIs(load_pack("kitchens")["plinth_rule"]["side_strip"], True)
        self.assertIs(PL.DEFAULTS["side_strip"], False)


if __name__ == "__main__":
    unittest.main()
