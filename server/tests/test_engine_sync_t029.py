"""T-029 engine sync (Ruler T9e 79c9a71 + T10b 5cf2323): every new behaviour is behind a flag that is OFF in the app,
and with the app's pack the engine gives exactly the results of the T10 copy (5f7706e) it replaced.

The golden hashes below were taken with the T10 engine files (before the copy) on the synthetic kitchen of this file,
on the dev PC (Windows, the server venv). Synthetic images only - drawn rectangles, never a customer photo. $0.

Run from the repo root:  server/.venv/Scripts/python -m unittest discover -s server/tests -t server
"""
import copy
import hashlib
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.providers import FakeMapProvider  # noqa: E402
from engine import masks, plinth, renderer, straighten  # noqa: E402
from engine.rulepack import load_pack  # noqa: E402
from cloud.mapdoc import validate_map  # noqa: E402
from tests.test_cloud_api import ApiCase  # noqa: E402

# T10 (5f7706e) results with the app pack, synthetic kitchen below (see the module doc)
GOLDEN = {
    "mask": "73a87eb3b98f73ffd485f4c8e798aa0d93a3eb7986e477ee8d554b7c0b75e934",
    "render": "383c0e4c326f6b3a67e54b58b59aa0ee50b9d72d507d7badce693ec1dbfb5770",
    "straighten": "ecb26e606d739c2332cb17483fad00d4dd8d6c347f81edcff46eec2f6f979c59",
}


def kitchen_with_handles(w=900, h=600):
    """Upper and base fronts 1-2 px apart (shared seams), a dark bar handle on each, a plinth strip and a floor."""
    img = np.full((h, w, 3), (175, 185, 190), np.uint8)                       # wall
    img[540:, :] = (95, 110, 125)                                             # floor
    img[520:540, 100:700] = (60, 62, 64)                                      # plinth under the base row
    s = 0.5
    boxes = [(200, 140, 500, 520), (503, 140, 800, 520), (803, 140, 1100, 520), (1103, 140, 1400, 520),
             (200, 680, 600, 1040), (603, 680, 1000, 860), (603, 863, 1000, 1040), (1003, 680, 1400, 1040)]
    for x0, y0, x1, y1 in boxes:
        X0, Y0, X1, Y1 = int(x0 * s), int(y0 * s), int(x1 * s), int(y1 * s)
        img[Y0:Y1, X0:X1] = (228, 230, 232)
        cx = X1 - 14 if (X1 - X0) < 1.5 * (Y1 - Y0) else (X0 + X1) // 2
        img[Y0 + 30:Y0 + 60, cx - 2:cx + 2] = (40, 40, 40)                    # bar handle (dark metal)
    return img


def kitchen_map(img):
    m = FakeMapProvider().auto_map(img).map
    m["carpenter_checked"] = "2026-12-20T10:00:00Z"
    return m


def sha(a):
    return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()


def run_all(pack):
    img = kitchen_with_handles()
    m = kitchen_map(img)
    final, _, info = masks.build_mask(img, renderer.to_lab(img), copy.deepcopy(m), pack)
    out, _, rinfo = renderer.render(img, copy.deepcopy(m), "#3b536b", pack)
    sp = copy.deepcopy(pack)
    sp["straighten"] = dict(sp.get("straighten") or {}, enabled=True)
    simg, sqa = straighten.straighten(img, copy.deepcopy(m), out, sp)
    return {"mask": final, "render": out, "straighten": simg, "info": info, "qa": sqa}


class TestFlagsOffInTheApp(unittest.TestCase):
    def test_pack_flags_off(self):
        p = load_pack("kitchens")
        self.assertFalse(p["handles"].get("paint_over", False))                   # T10b D-185 handles painted over
        self.assertFalse(p["seam_fill"]["enabled"])                               # T10b seam split
        self.assertEqual(p["straighten"]["rim_fill_pt"], 0.0)                     # T10b no white rim (0 = off)
        self.assertEqual(p["straighten"]["min_move_pt"], 0.0)                     # T10b min_move (0 = off)
        self.assertFalse(p["straighten"]["enabled"])                              # step 2 itself still off (T-023)
        self.assertTrue(p["plinth_rule"]["enabled"])     # T-085 flag on 2026-12-25 (owner's eye + Vera, r2): deliberate
        self.assertFalse(plinth.DEFAULTS["enabled"])

    def test_plinth_rule_off_leaves_the_map(self):
        img = kitchen_with_handles()
        m = kitchen_map(img)
        # T-085 flag on: the pack is on now, so the off case is set here (the rule can still be turned off)
        new, rep = plinth.add_plinths(m, img, dict(load_pack("kitchens")["plinth_rule"], enabled=False))
        self.assertEqual(new, m)
        self.assertEqual(rep["runs"], [])

    def test_results_same_as_the_t10_copy(self):
        r = run_all(load_pack("kitchens"))
        self.assertTrue(r["qa"]["shown"], r["qa"].get("reason"))
        for k in GOLDEN:
            self.assertEqual(sha(r[k]), GOLDEN[k], k)
        self.assertEqual(r["info"]["seam_fill_px"], 0)
        self.assertNotIn("handles_painted_over_px", r["info"])
        self.assertEqual(set(r["qa"]["rim_filled_px"]), set())
        self.assertFalse([s for s in r["qa"]["skipped"] if s.get("rule") == "small_move"])


class TestFlagsWorkWhenOn(unittest.TestCase):
    """The flags are wired: switched on (review runs only), each changes the result, and the bleed rule still holds."""

    def test_seam_fill_and_paint_over(self):
        p = load_pack("kitchens", {"seam_fill": {"enabled": True}, "handles": {"paint_over": True}})
        img = kitchen_with_handles()
        m = kitchen_map(img)
        final, _, info = masks.build_mask(img, renderer.to_lab(img), m, p)
        self.assertGreater(info["seam_fill_px"], 0)
        self.assertGreater(info["handles_painted_over_px"], 0)
        out, fm, _ = renderer.render(img, m, "#3b536b", p)                       # asserts 0.00 % bleed inside
        self.assertEqual(int(np.any(out != img, axis=2)[~fm].sum()), 0)
        base = load_pack("kitchens")
        self.assertGreater(int(final.sum()), int(masks.build_mask(img, renderer.to_lab(img), m, base)[0].sum()))

    def test_rim_fill_and_min_move(self):
        on = run_all(load_pack("kitchens", {"straighten": {"rim_fill_pt": 4.0}}))
        self.assertTrue(on["qa"]["rim_filled_px"])
        big = run_all(load_pack("kitchens", {"straighten": {"min_move_pt": 1000.0}}))
        self.assertTrue(any(s.get("rule") == "small_move" for s in big["qa"]["skipped"]))

    def test_plinth_rule_on_adds_named_plinth_lines(self):
        img = kitchen_with_handles()
        m = kitchen_map(img)
        for f in m["fronts"]:
            f["group"] = "B" if f["id"] in {"F5", "F6", "F7", "F8"} else "U"
        new, rep = plinth.add_plinths(m, img, {"enabled": True})
        added = [f for f in new["fronts"] if f.get("type") == "plinth"]
        self.assertEqual([f["id"] for f in added], ["PL1"])                    # the drawn plinth under the base row
        for f in added:
            n = f["id"][2:]
            self.assertRegex(f["id"], r"^PL\d+$")
            for s in f["sides"]:
                self.assertRegex(s, r"^PL\d+_[tblr]$")
                self.assertIn(s, new["lines"])
            self.assertIn(f"PL{n}_t", f["sides"])
            self.assertIn(f"PL{n}_b", f["sides"])
        self.assertEqual({k: v for k, v in new["lines"].items() if k in m["lines"]}, m["lines"])   # never moves a line


# The engine's plinth lines (plinth.py add_plinths, T9e): PLn_t / _b / _l / _r, one shared corner line named after the
# plinth that made it (PL2's left side is PL1_r); the parts carry plinth / run / source. Synthetic map.
PLINTH_MAP = {
    "lines": {"T": [[0, 100], [400, 100]], "B": [[0, 300], [400, 300]], "V0": [[0, 0], [0, 400]],
              "V1": [[200, 0], [200, 400]], "V2": [[400, 0], [400, 400]],
              "PL1_t": [[0, 300.5], [400, 300.5]], "PL1_b": [[0, 330], [400, 330]], "PL1_l": [[0, 300], [0, 330]],
              "PL1_r": [[400, 300.5], [404, 331]], "PL2_t": [[400, 300.5], [600, 290]], "PL2_b": [[404, 331], [600, 318]],
              "PL2_r": [[600, 290], [600, 318]]},
    "fronts": [
        {"id": "F1", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V1", "B", "V0"]},
        {"id": "F2", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V2", "B", "V1"]},
        {"id": "PL1", "type": "plinth", "kind": "plinth", "plinth": "auto", "group": "B", "run": "PL1",
         "sides": ["PL1_t", "PL1_r", "PL1_b", "PL1_l"], "source": "plinth_rule T9e"},
        {"id": "PL2", "type": "plinth", "kind": "plinth", "plinth": "auto", "group": "B", "run": "PL2",
         "sides": ["PL2_t", "PL2_r", "PL2_b", "PL1_r"], "source": "plinth_rule T9e"},
    ],
}


class TestPlinthLinesInTheMap(ApiCase):
    def kept(self, m):
        for n in ("PL1_t", "PL1_b", "PL1_l", "PL1_r", "PL2_t", "PL2_b", "PL2_r"):
            self.assertEqual(m["lines"][n], PLINTH_MAP["lines"][n], n)
        for want in PLINTH_MAP["fronts"][2:]:
            got = next(f for f in m["fronts"] if f["id"] == want["id"])
            for k in ("sides", "type", "kind", "plinth", "run", "source", "group"):
                self.assertEqual(got[k], want[k], (want["id"], k))

    def test_schema_takes_them(self):
        self.kept(validate_map(copy.deepcopy(PLINTH_MAP)))

    def test_saved_and_read_back_intact(self):
        self.make()
        ph, _ = self.mapped_photo()
        cur = self.a.get(f"/api/v1/photos/{ph['photo_id']}/map").json()
        r = self.a.put(f"/api/v1/photos/{ph['photo_id']}/map", json={"map": PLINTH_MAP, "base_version": cur["version"]})
        self.assertEqual(r.status_code, 200, r.content)
        self.kept(self.a.get(f"/api/v1/photos/{ph['photo_id']}/map").json()["map"])


if __name__ == "__main__":
    unittest.main()
