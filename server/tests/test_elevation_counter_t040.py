"""T-040 item 3: "B2 rises above the countertop" (owner's kitchen, map v27). Synthetic map of the same shape, $0:
a lowered cooktop section in the middle, side columns that use the middle's top line as theirs (a shared line that
ends at the middle section), one higher door at the left, a plinth under all, and stray lines outside the photo.

Cause: the countertop was one level for the whole wall (the 20th percentile of the base tops) and it ran from the first
base part to the last, the plinth included – so it was drawn at the low level across the higher door, which then stood
above it, and the floor went one more toe-kick band under the mapped plinth.
"""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.elevation import elevation_json  # noqa: E402
from cloud.elevation_pdf import build_pdf  # noqa: E402

W, H = 2016, 1512


def h(y, x0, x1):
    return [[x0, y], [x1, y]]


def v(x, y0, y1):
    return [[x, y0], [x, y1]]


def stepped_map(stray=True):
    L = {
        "T": h(910, 842, 1300),                    # the cooktop section's top – the sides use it too (shared, extended)
        "C1": v(842, 910, 1290), "C2": v(1300, 910, 1290), "C3": h(1102, 842, 1300), "C4": h(1106, 842, 1300),
        "F": h(1290, 580, 1560),                   # the bottom line of the base row
        "L1": v(580, 910, 1290), "L2": v(838, 910, 1290), "L3": h(1002, 580, 838), "L4": h(1006, 580, 838),
        "R1": v(1304, 910, 1292), "R2": v(1560, 1006, 1292), "R3": h(1004, 1304, 1560), "R4": h(1008, 1304, 1560),
        "D1": h(810, 145, 410), "D2": v(410, 810, 1290), "D3": v(145, 810, 1290),     # the higher door at the left
        "P1": h(1292, 60, 1800), "P2": v(1800, 1292, 1345), "P3": h(1345, 60, 1800), "P4": v(60, 1292, 1345),
    }
    if stray:                                      # as the owner's E20 / E21 / E22: above and right of the photo
        L["S1"] = [[1060.6, -450.7], [1023.9, -454.8]]
        L["S2"] = [[1746, 1295.1], [4930.7, 1288.5]]
        L["S3"] = [[4930.7, 1288.5], [4013.4, 1286.2]]
    fr = [
        ("K1", "drawer", ["T", "C2", "C3", "C1"]), ("K2", "drawer", ["C4", "C2", "F", "C1"]),
        ("S1t", "drawer", ["T", "L2", "L3", "L1"]), ("S1b", "drawer", ["L4", "L2", "F", "L1"]),
        ("S2t", "drawer", ["T", "R2", "R3", "R1"]), ("S2b", "drawer", ["R4", "R2", "F", "R1"]),
        ("DR", "door", ["D1", "D2", "F", "D3"]),
    ]
    fronts = [{"id": i, "kind": k, "type": "front", "sides": s} for i, k, s in fr]
    fronts.append({"id": "PL", "kind": "plinth", "type": "plinth", "sides": ["P1", "P2", "P3", "P4"]})
    return {"lines": L, "fronts": fronts}


def level_map():
    """The same kitchen with the door level with the rest: one countertop level."""
    m = stepped_map(stray=False)
    m["lines"]["D1"] = h(910, 145, 410)
    m["lines"]["D2"] = v(410, 910, 1290)
    m["lines"]["D3"] = v(145, 910, 1290)
    return m


def two_sided_map():
    """George's check of photo 2 (T-040 follow-up): the drawer block under the cooktop is lower than the counters on
    BOTH sides. The stepped map plus a higher door at the right (top 810 px like the left one), plinth under all."""
    m = stepped_map()
    m["lines"].update({"E1r": h(810, 1610, 1880), "E2r": v(1880, 810, 1290), "E3r": v(1610, 810, 1290)})
    m["lines"]["P1"] = h(1292, 60, 1950)
    m["lines"]["P2"] = v(1950, 1292, 1345)
    m["lines"]["P3"] = h(1345, 60, 1950)
    m["fronts"].insert(-1, {"id": "DR2", "kind": "door", "type": "front", "sides": ["E1r", "E2r", "F", "E3r"]})
    return m


class StepCounterTest(unittest.TestCase):
    def wall(self, m):
        e = elevation_json(m, W, H)
        self.assertEqual(len(e["walls"]), 1)
        return e["walls"][0]

    def test_stray_lines_are_not_used(self):
        """Lines no front uses (the owner's E20–E22) change nothing in the elevation."""
        a, b = self.wall(stepped_map(stray=True)), self.wall(stepped_map(stray=False))
        self.assertEqual(a, b)

    def test_no_base_part_stands_above_its_countertop(self):
        w = self.wall(stepped_map())
        self.assertTrue(w["drawn"])
        box = {f["id"]: f["box"] for f in w["fronts"]}
        pieces = w["counters"]
        self.assertEqual(len(pieces), 2, pieces)               # the higher door's level and the cooktop section's
        for k in ("K1", "K2", "S1t", "S1b", "S2t", "S2b", "DR"):
            b = box[k]
            cx = (b[0] + b[2]) / 2
            over = [p for p in pieces if p["x0"] - 1e-6 <= cx <= p["x1"] + 1e-6]
            self.assertEqual(len(over), 1, (k, pieces))
            self.assertLessEqual(over[0]["y"], b[1] + 1e-3, (k, over[0], b))   # the slab is on or over the part
        dr = [p for p in pieces if p["x0"] <= box["DR"][0] + 1e-6][0]
        self.assertAlmostEqual(dr["y"], box["DR"][1], places=3)  # the door carries its own, higher slab
        low = [p for p in pieces if p is not dr][0]
        self.assertGreater(low["y"], dr["y"] + 0.03)            # the cooktop section is lower
        self.assertAlmostEqual(low["x0"], box["S1t"][0], places=3)
        self.assertAlmostEqual(low["x1"], box["S2t"][2], places=3)
        # the main countertop (base.ct_*) is the low level over the middle three columns – not across the door
        self.assertAlmostEqual(w["base"]["ct_y"], low["y"], places=4)
        self.assertGreaterEqual(w["base"]["ct_x0"], box["DR"][2])

    def test_plinth_is_not_under_the_countertop(self):
        w = self.wall(stepped_map())
        box = {f["id"]: f["box"] for f in w["fronts"]}
        pl = box["PL"]
        self.assertGreater(min(p["x0"] for p in w["counters"]), pl[0] + 1e-3)
        self.assertLess(max(p["x1"] for p in w["counters"]), pl[2] - 1e-3)
        self.assertAlmostEqual(w["base"]["floor_y"], pl[3], places=4)    # the mapped plinth is the toe kick
        # T-137 (CTO go): the plinth takes no code and no longer pushes the base fronts' numbers – the door is B1
        lab = {f["id"]: f["label"] for f in w["fronts"]}
        self.assertEqual((lab["PL"], lab["DR"]), ("", "B1"))

    def test_one_level_one_piece(self):
        w = self.wall(level_map())
        box = {f["id"]: f["box"] for f in w["fronts"]}
        self.assertEqual(len(w["counters"]), 1)
        p = w["counters"][0]
        self.assertAlmostEqual(p["x0"], box["DR"][0], places=3)
        self.assertAlmostEqual(p["x1"], box["S2t"][2], places=3)
        self.assertEqual((w["base"]["ct_x0"], w["base"]["ct_x1"], w["base"]["ct_y"]), (p["x0"], p["x1"], p["y"]))

    def test_lower_middle_between_higher_sides_on_both_sides(self):
        """Three countertop pieces (high · low · high), no base part above its own piece, codes left to right."""
        w = self.wall(two_sided_map())
        box = {f["id"]: f["box"] for f in w["fronts"]}
        lab = {f["id"]: f["label"] for f in w["fronts"]}
        pieces = sorted(w["counters"], key=lambda p: p["x0"])
        self.assertEqual(len(pieces), 3, pieces)
        left, mid, right = pieces
        self.assertAlmostEqual(left["y"], box["DR"][1], places=3)
        self.assertAlmostEqual(right["y"], box["DR2"][1], places=3)
        self.assertGreater(mid["y"], left["y"] + 0.03)                 # the middle is lower than both sides
        self.assertGreater(mid["y"], right["y"] + 0.03)
        self.assertAlmostEqual(mid["x0"], box["S1t"][0], places=3)
        self.assertAlmostEqual(mid["x1"], box["S2t"][2], places=3)
        self.assertAlmostEqual(w["base"]["ct_y"], mid["y"], places=4)  # the main piece: the low middle
        for k in ("DR", "S1t", "S1b", "K1", "K2", "S2t", "S2b", "DR2"):
            b = box[k]
            cx = (b[0] + b[2]) / 2
            own = [p for p in pieces if p["x0"] - 1e-6 <= cx <= p["x1"] + 1e-6]
            self.assertEqual(len(own), 1, (k, pieces))
            self.assertLessEqual(own[0]["y"], b[1] + 1e-3, (k, own[0], b))
        # codes in order, left to right (top before bottom in a column); T-137: the plinth has none and pushes nobody
        order = ["DR", "S1t", "S1b", "K1", "K2", "S2t", "S2b", "DR2"]
        self.assertEqual([lab[k] for k in order], [f"B{i}" for i in range(1, 9)])
        self.assertEqual(lab["PL"], "")
        self.assertAlmostEqual(w["base"]["floor_y"], box["PL"][3], places=4)

    def test_pdf_draws_the_stepped_map(self):
        pdf, strings = build_pdf(stepped_map(), W, H, "en", title="Synthetic", date_text="22.12.2026")
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertIn("B2", strings)


if __name__ == "__main__":
    unittest.main()
