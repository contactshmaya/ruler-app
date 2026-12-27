"""T-132 A, CTO rule for an appliance (dishwasher) end: the plinth ends at the cabinet side where the photo shows it;
where the photo does not show it (a frontal view: the band stays dark up to the appliance) it ends under the end
door's outer edge, never beyond it. engine/plinth.py T9q `appliance_door_end`. Synthetic pictures only. $0."""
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
    """Door A (x 100-250) and a dishwasher of the map from x 262 to 400, down to the floor."""
    lines = {"T": [[0, 100], [600, 100]], "BOT": [[0, 300], [600, 300]], "V100": [[100, 50], [100, 400]],
             "V250": [[250, 50], [250, 400]], "V262": [[262, 50], [262, 400]], "V400": [[400, 50], [400, 400]],
             "FB": [[0, 345], [600, 345]]}
    return {"lines": lines, "fronts": [
        {"id": "A", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V250", "BOT", "V100"]},
        {"id": "DW", "type": "appliance", "kind": "appliance", "group": "B", "sides": ["T", "V400", "FB", "V262"]}]}


def scene(plinth_to, strip=None):
    img = np.full((420, 600, 3), 200, np.uint8)
    img[335:] = 170                                      # floor
    img[100:300, 100:250] = 150                          # door
    img[300:335, 100:plinth_to] = 70                     # plinth
    if strip is not None:
        img[300:335, plinth_to:262] = strip              # the cabinet's side seen beside the plinth
    img[100:345, 262:400] = 235                          # dishwasher
    return img


def right_end(img, on=True):
    c = dict(load_pack("kitchens")["plinth_rule"], appliance_door_end=on)
    new, rep = PL.add_plinths(spec(), img, c)
    Q = quads(new)
    pls = [Q[f["id"]] for f in new["fronts"] if f.get("type") == "plinth"]
    return max(max(q[1][0], q[2][0]) for q in pls), rep


class ApplianceEndTest(unittest.TestCase):
    def test_photo_shows_the_cabinet_side(self):
        """075418-like: the plinth ends at x 236, then a light cabinet side up to the dishwasher: the end is 236."""
        x, rep = right_end(scene(236, strip=215))
        self.assertLessEqual(abs(x - 236), 1.5, (x, rep["plinths"]))

    def test_frontal_band_dark_to_the_appliance_ends_at_the_door_edge(self):
        """075445-like: the band is plinth-dark up to the dishwasher (x 262): the end is the door's edge (250)."""
        x, rep = right_end(scene(262))
        self.assertLessEqual(abs(x - 250), 1.0, (x, rep["plinths"]))

    def test_never_beyond_the_door_edge(self):
        for img in (scene(262), scene(236, strip=215), scene(258)):
            x, rep = right_end(img)
            self.assertLessEqual(x, 250.5, (x, rep["plinths"]))

    def test_pack_has_it_on(self):
        self.assertIs(load_pack("kitchens")["plinth_rule"]["appliance_door_end"], True)
        self.assertIs(PL.DEFAULTS["appliance_door_end"], False)


if __name__ == "__main__":
    unittest.main()
