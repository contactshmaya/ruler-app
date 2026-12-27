__version__ = "T9p"
"""engine/plinth.py T9p (T-113 follow-up, owner's verdict on the T-117 + T-113 sheet, points 4, 9, 1, 3) on synthetic
pictures.
Point 4 (floor_gap): own_075318 PL1 - T9o's floor clamp stopped on the edge of the floor's shadow (a step from shaded
to lit tile, ~1088) instead of the floor line (the thin dark plinth-floor gap, ~1080). When the clamp moves a bottom
and the line it found is no thin dark gap, the nearest thin dark gap above it (within seam_gap_up x the plinth height)
is the floor line. Tests 4.1 fails on T9o (f2356d6).
Point 9 (corner_part_clip): own_075418 - the side panel SP's slanted bottom edge crosses PL2's top line ~38 px right
of the PL1 / PL2 corner joint, so PL2's top-left corner covered a triangle of the panel's face (lit from the light wood
-> "a very light triangle where they meet"). The shared joint's top point moves to where the part's bottom edge
crosses the plinth's top line; its bottom point (the real corner, D-266 / owner point 8) stays. 9.1, 9.5 fail on T9p r2.
Point 1 (top_snap): own_075318 PL2 - its top line (1015.4 -> 1009.2) did not meet the drawers' bottom line CB (1015.5
-> 1001.8): a 0-8 px strip of old plinth / door showed between them. The plinth top snaps to the bottom line of the
fronts standing on it; where those fronts' bottoms are not one line (C1b-C3b on CB, the panel W1 4 px lower), the
plinth is split at that front's side so each piece meets its own fronts and no top rises into a part (T9n kept).
1.1, 1.2, 1.5 fail on T9p r3.
Point 3 (bay_floor): own_075318 - no plinth under the open shelf bay (x 511-662) because T9m's open-bay joint
(line_bay) compared the two plinths' floor lines while PL1's was still 41 px deep in the floor's shadow (the T9o clamp
fixes it only later). line_bay now judges with the floor line found in the photo; all its other tests stay - no map
part on the band (never under an appliance), plinth colour across the gap. 3.1, 3.4 fail on T9p r4."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from engine import harness  # noqa: E402,F401  (the app bridge, T-085)
from engine import plinth as PL  # noqa: E402
from engine.quads import quads  # noqa: E402  (ruler-app copy, T-113 sync T9p: Ruler imports tools.quads)

C = dict(PL.DEFAULTS)


def _plinth_spec(bottom):
    """One plinth PL1 x 100-500, top y 300, bottom line y `bottom`."""
    return {"lines": {"PL1_t": [[0, 300], [700, 300]], "PL1_b": [[0, bottom], [700, bottom]],
                      "PL1_l": [[100, 200], [100, 500]], "PL1_r": [[500, 200], [500, 500]]},
            "fronts": [{"id": "PL1", "type": "plinth", "kind": "plinth", "group": "B",
                        "sides": ["PL1_t", "PL1_r", "PL1_b", "PL1_l"]}]}


def _gap_picture(gap=345, shade_to=357, plinth=70, gap_l=45, shade=72, floor=110):
    """Doors above y 300; the plinth (L plinth) down to the thin dark gap (2 px, gap_l) at `gap`; then the floor in
    the plinth's shadow (nearly the plinth's colour) down to `shade_to`; then the lit floor - as own_075318 PL1."""
    img = np.full((480, 700, 3), 200, np.uint8)
    img[300:gap, :] = plinth
    img[gap:gap + 2, :] = gap_l
    img[gap + 2:shade_to, :] = shade
    img[shade_to:, :] = floor
    return img


def _bottom_y(spec):
    q = np.asarray(quads(spec)["PL1"], float)
    return float(q[2][1]), float(q[3][1])


def _clamp(img, bottom, **kw):
    spec = _plinth_spec(bottom)
    out = [{"id": "PL1"}]
    PL._floor_clamp(spec, out, PL._lab(img), 700, 480, dict(C, floor_clamp=True, **kw))
    return _bottom_y(spec), out[0]["floor_clamp"]


class FloorGap(unittest.TestCase):
    def test_4_1_clamp_takes_the_dark_gap_not_the_shadow_edge(self):
        (y0, y1), rep = _clamp(_gap_picture(), 385, floor_gap=True)
        self.assertTrue(all(abs(y - 346) <= 2 for y in (y0, y1)), (y0, y1, rep))
        self.assertLess(rep["gap_up_px"], 0)

    def test_4_2_off_keeps_t9o(self):
        (y0, y1), rep = _clamp(_gap_picture(), 385, floor_gap=False)
        self.assertTrue(all(abs(y - 357) <= 3 for y in (y0, y1)), (y0, y1, rep))
        self.assertNotIn("gap_up_px", rep)

    def test_4_3_no_gap_above_t9o_result_stays(self):
        img = _gap_picture(gap_l=70)                     # no dark line: the shadow edge is all the photo shows
        (y0, y1), rep = _clamp(img, 385, floor_gap=True)
        self.assertTrue(all(abs(y - 357) <= 3 for y in (y0, y1)), (y0, y1, rep))
        self.assertNotIn("gap_up_px", rep)

    def test_4_4_gap_too_far_up_is_a_plinth_groove(self):
        img = _gap_picture(gap=345, shade_to=357, gap_l=70)
        img[318:320, :] = 45                             # a groove high in the plinth (> seam_gap_up x height above)
        (y0, y1), rep = _clamp(img, 385, floor_gap=True)
        self.assertTrue(all(abs(y - 357) <= 3 for y in (y0, y1)), (y0, y1, rep))

    def test_4_5_bottom_not_moved_by_the_clamp_stays(self):
        """Only a bottom the clamp moves is refined: a bottom already on its floor line (T9j's search placed it)
        is not pulled up onto a dark line above it."""
        (y0, y1), rep = _clamp(_gap_picture(), 357, floor_gap=True)
        self.assertEqual((y0, y1), (357.0, 357.0))

    def test_4_7_spotted_texture_is_no_gap(self):
        """hp15 old PL2 (a patterned figure in front of the plinth): scattered dark spots make one row dark in the
        medians, but not on most columns - no gap, T9o's line stays. Without the column share the line moves."""
        import cv2
        rng = np.random.default_rng(5)
        img = _gap_picture(gap_l=70)
        for _ in range(int(rng.integers(150, 400))):
            x, y, r = int(rng.integers(90, 510)), int(rng.integers(325, 372)), int(rng.integers(2, 5))
            cv2.circle(img, (x, y), r, (35, 35, 35), -1)
        _, rep = _clamp(img, 385, floor_gap=True)
        self.assertNotIn("gap_up_px", rep)
        _, rep0 = _clamp(img, 385, floor_gap=True, floor_gap_support=0.0)
        self.assertIn("gap_up_px", rep0)

    def test_4_6_engine_off_by_default_pack_on(self):
        self.assertFalse(PL.DEFAULTS["floor_gap"])
        from engine.rulepack import load_pack
        self.assertTrue(load_pack("kitchens")["plinth_rule"]["floor_gap"])


def _corner_spec():
    """own_075418's corner, as numbers: PL1 (slanted, left) and PL2 (straight) share the vertical joint PL1_r at
    x 510; the side panel SP's bottom edge runs down-left from (548, 1159) and overlaps PL2's top-left corner."""
    return {"lines": {"PL1_t": [[155.9, 1523.6], [510.8, 1197.9]], "PL1_b": [[156.1, 1571.3], [511.4, 1229.6]],
                      "PL1_l": [[150, 1400], [160, 1700]], "PL1_r": [[510.0, 1100.0], [511.5, 1300.0]],
                      "PL2_t": [[510.2, 1157.1], [1748.4, 1153.0]], "PL2_b": [[511.4, 1229.6], [1747.7, 1226.6]],
                      "PL2_r": [[1748.4, 1100], [1747.7, 1300]],
                      "ST": [[433.3, 403.6], [536.0, 467.0]], "WL": [[536.0, 467.0], [547.7, 1159.3]],
                      "SB": [[547.7, 1159.3], [445.3, 1261.6]], "SL": [[433.3, 403.6], [445.3, 1261.6]],
                      "T": [[536, 462.2], [799, 460]], "B": [[547.7, 1157.0], [808.4, 1156.1]],
                      "WR": [[798.9, 460.0], [808.4, 1156.1]]},
            "fronts": [{"id": "SP", "kind": "panel", "group": "B", "sides": ["ST", "WL", "SB", "SL"]},
                       {"id": "W1", "kind": "door", "group": "B", "sides": ["T", "WR", "B", "WL"]},
                       {"id": "PL1", "type": "plinth", "kind": "plinth", "sides": ["PL1_t", "PL1_r", "PL1_b", "PL1_l"]},
                       {"id": "PL2", "type": "plinth", "kind": "plinth", "sides": ["PL2_t", "PL2_r", "PL2_b", "PL1_r"]}]}


def _overlap(q, r):
    import cv2
    a, _ = cv2.intersectConvexConvex(np.asarray(q, np.float32), np.asarray(r, np.float32))
    return float(a)


class CornerPartClip(unittest.TestCase):
    def _run(self, spec, **kw):
        out = [{"id": "PL1"}, {"id": "PL2"}]
        PL._corner_part_clip(spec, out, dict(C, corner_part_clip=True, **kw))
        return out

    def test_9_1_panel_face_leaves_the_plinth(self):
        spec = _corner_spec()
        q0 = quads(spec)
        self.assertGreater(_overlap(q0["SP"], q0["PL2"]), 500)          # the light triangle today
        out = self._run(spec)
        q = quads(spec)
        self.assertLess(_overlap(q["SP"], q["PL2"]), 60, out)
        self.assertLess(_overlap(q["SP"], q["PL1"]), _overlap(q0["SP"], q0["PL1"]) + 60)
        # the real corner (both bottoms meet) stays, and the plinths still meet without a hole
        for pid, k in (("PL1", 2), ("PL2", 3)):
            self.assertLess(np.hypot(*(q[pid][k] - q0[pid][k])), 1.0, (pid, q[pid][k], q0[pid][k]))
        # what the two plinths covered outside the panel stays covered, except the sliver between the panel's bottom
        # line and PL1's top line (the map's two lines disagree by 0-4 px there; 188 px here, ~150 dark px on the photo)
        import cv2

        def m(*qs):
            img = np.zeros((1700, 1800), np.uint8)
            for x in qs:
                cv2.fillPoly(img, [np.round(np.asarray(x)).astype(np.int32)], 1)
            return img.astype(bool)
        lost = m(q0["PL1"], q0["PL2"]) & ~m(q0["SP"]) & ~m(q["PL1"], q["PL2"])
        self.assertLessEqual(int(lost.sum()), 200)
        self.assertIn("joint_top", out[1].get("corner_clip", {}))

    def test_9_2_off_unchanged(self):
        spec = _corner_spec()
        out = [{"id": "PL1"}, {"id": "PL2"}]
        PL._corner_part_clip(spec, out, dict(C, corner_part_clip=False))
        self.assertEqual(spec, _corner_spec())

    def test_9_3_no_overlap_no_change(self):
        spec = _corner_spec()
        spec["lines"]["SB"] = [[510.0, 1150.0], [440.0, 1190.0]]     # the panel ends above the plinths
        spec["lines"]["WL"] = [[536.0, 467.0], [510.0, 1150.0]]
        ref = __import__("copy").deepcopy(spec)
        self._run(spec)
        self.assertEqual(spec, ref)

    def test_9_4_parallel_bottom_is_t9n_business(self):
        """A part whose bottom runs along the plinth's top (a door a few px into the band) is top_below_parts' case
        (T9n): the joint does not move for it."""
        spec = _corner_spec()
        spec["fronts"] = [f for f in spec["fronts"] if f["id"] != "SP"]
        spec["lines"]["B"] = [[505.0, 1162.0], [808.4, 1161.0]]
        spec["lines"]["WL"] = [[500.0, 467.0], [505.0, 1162.0]]
        ref = __import__("copy").deepcopy(spec)
        self._run(spec)
        self.assertEqual(spec, ref)

    def test_9_5_engine_off_by_default_pack_on(self):
        self.assertFalse(PL.DEFAULTS["corner_part_clip"])
        from engine.rulepack import load_pack
        self.assertTrue(load_pack("kitchens")["plinth_rule"]["corner_part_clip"])


def _snap_spec(w1_bottom=None):
    """own_075318 PL2 as numbers: drawers C1b, C2b, C3b share the bottom line CB; panel W1 (x 1532-1690) has its own
    bottom WB; the plinth PL2 x 662-1700 has its own top line PL2_t a few px lower than CB."""
    lines = {"CB": [[655.0, 1015.5], [1540.0, 1001.8]], "WB": [[1530.0, 1006.0], [1700.0, 1006.0]],
             "CT": [[600, 760], [1800, 740]], "WT": [[1500, 760], [1800, 760]],
             "C1L": [[664.5, 700], [668.2, 1100]], "C12": [[899.7, 700], [901.5, 1100]],
             "C23": [[1305.0, 700], [1305.0, 1100]], "C3R": [[1533.0, 700], [1532.0, 1100]],
             "WR": [[1690.5, 700], [1690.5, 1100]],
             "PL2_t": [[402.05, 1016.97], [1959.75, 1007.65]], "PL2_b": [[402.0, 1076.0], [1960.0, 1050.0]],
             "PL2_l": [[661.7, 900], [662.5, 1200]], "PL2_r": [[1700.1, 900], [1699.0, 1200]]}
    if w1_bottom is not None:
        lines["WB"] = w1_bottom
    fronts = [{"id": "C1b", "kind": "drawer", "group": "B", "sides": ["CT", "C12", "CB", "C1L"]},
              {"id": "C2b", "kind": "drawer", "group": "B", "sides": ["CT", "C23", "CB", "C12"]},
              {"id": "C3b", "kind": "door", "group": "B", "sides": ["CT", "C3R", "CB", "C23"]},
              {"id": "W1", "kind": "panel", "group": "B", "sides": ["WT", "WR", "WB", "C3R"]},
              {"id": "PL2", "type": "plinth", "kind": "plinth", "group": "B", "run": "PL2",
               "sides": ["PL2_t", "PL2_r", "PL2_b", "PL2_l"]}]
    return {"lines": lines, "fronts": fronts}


def _gap_px(spec):
    """Rasterised strip between the fronts and the plinth(s): px inside the fronts' + plinths' hull band that neither
    covers (x 670-1690, y 995-1030)."""
    import cv2
    Q = quads(spec)
    cov = np.zeros((1100, 1800), np.uint8)
    for k, q in Q.items():
        cv2.fillPoly(cov, [np.round(np.asarray(q)).astype(np.int32)], 1)
    return int((cov[995:1030, 670:1690] == 0).sum())


def _inside_px(spec):
    """Largest depth (px) a plinth top lies inside a front above it, at the plinth ends (T9n's check)."""
    Q = quads(spec)
    worst = 0.0
    for pid in [f["id"] for f in spec["fronts"] if f.get("type") == "plinth"]:
        q = np.asarray(Q[pid], float)
        for p in (q[0] + [3, 0], q[1] - [3, 0]):
            for f in spec["fronts"]:
                if f.get("type") == "plinth":
                    continue
                y = PL._part_bottom_at(np.asarray(Q[f["id"]], float), float(p[0]))
                if y is not None:
                    worst = max(worst, y - float(p[1]))
    return worst


class TopSnap(unittest.TestCase):
    def _run(self, spec, **kw):
        out = [{"id": "PL2", "parts": ["C1b", "C2b", "C3b", "W1"]}]
        ids = {f["id"] for f in spec["fronts"]}
        n = [2]

        def next_id():
            n[0] += 1
            while f"PL{n[0]}" in ids:
                n[0] += 1
            ids.add(f"PL{n[0]}")
            return f"PL{n[0]}"
        PL._top_snap(spec, out, dict(C, top_snap=True, **kw), next_id)
        return out

    def test_1_1_one_bottom_line_top_snaps_to_it(self):
        spec = _snap_spec(w1_bottom=[[1530.0, 1002.0], [1700.0, 1001.0]])   # W1 on CB's line too
        g0 = _gap_px(spec)
        out = self._run(spec)
        self.assertEqual([f["id"] for f in spec["fronts"] if f.get("type") == "plinth"], ["PL2"])
        self.assertLess(_gap_px(spec), 0.1 * g0, (g0, _gap_px(spec)))
        self.assertLessEqual(_inside_px(spec), 1.0)
        self.assertIn("top_snap", out[0])

    def test_1_2_two_bottom_lines_split_at_the_front_side(self):
        spec = _snap_spec()
        g0 = _gap_px(spec)
        out = self._run(spec)
        pls = [f for f in spec["fronts"] if f.get("type") == "plinth"]
        self.assertEqual(len(pls), 2, out)
        self.assertLess(_gap_px(spec), 0.1 * g0, (g0, _gap_px(spec)))
        self.assertLessEqual(_inside_px(spec), 1.0)                     # T9n: no top end inside a part
        Q = quads(spec)
        a, b = (np.asarray(Q[f["id"]], float) for f in pls)
        self.assertLess(abs(a[1][0] - 1532.5), 2.0)                      # split at W1's left side (C3R)
        self.assertLess(np.hypot(*(a[2] - b[3])), 1.0)                   # one bottom line, no step
        self.assertEqual(len(out), 2)
        self.assertEqual({f["run"] for f in pls}, {"PL2"})           # one run: a renderer can light it as one

    def test_1_3_off_unchanged(self):
        spec = _snap_spec()
        out = [{"id": "PL2"}]
        PL._top_snap(spec, out, dict(C, top_snap=False), lambda: "PLx")
        self.assertEqual(spec, _snap_spec())

    def test_1_4_far_bottom_line_is_not_snapped(self):
        spec = _snap_spec(w1_bottom=[[1530.0, 1002.0], [1700.0, 1001.0]])
        spec["lines"]["CB"] = [[655.0, 985.5], [1540.0, 971.8]]          # 30 px above: a wrong map line, not a sliver
        spec["lines"]["WB"] = [[1530.0, 972.0], [1700.0, 971.0]]
        ref = __import__("copy").deepcopy(spec)
        self._run(spec)
        self.assertEqual(spec, ref)

    def test_1_5_engine_off_by_default_pack_on(self):
        self.assertFalse(PL.DEFAULTS["top_snap"])
        from engine.rulepack import load_pack
        self.assertTrue(load_pack("kitchens")["plinth_rule"]["top_snap"])


def _split_spec():
    """own_hob_low PL2 as numbers (x scaled by ~0.7): one plinth split by top_snap into PL2 (x 0-230, piece 0), PL3
    (230-630), PL4 (630-850) and PL5 (850-1000, under the end panel W1); top y 300, one shared bottom line PL2_b at
    y 360 (the pieces' bottoms are the parent's)."""
    xs = [0, 230, 630, 850, 1000]
    ids = ["PL2", "PL3", "PL4", "PL5"]
    lines = {"PL2_b": [[-50, 360], [1050, 360]], "E0": [[0, 200], [0, 500]], "E4": [[1000, 200], [1000, 500]]}
    fronts = []
    for i, pid in enumerate(ids):
        lines[pid + "_t"] = [[-50, 300], [1050, 300]]
        left = "E0" if i == 0 else ids[i - 1] + "_j"
        right = "E4" if i == 3 else pid + "_j"
        if i < 3:
            lines[pid + "_j"] = [[xs[i + 1], 200], [xs[i + 1], 500]]
        f = {"id": pid, "type": "plinth", "kind": "plinth", "group": "B", "run": "PL2",
             "sides": [pid + "_t", right, "PL2_b", left]}
        if i:
            f["split_from"] = "PL2"
        fronts.append(f)
    out = [{"id": "PL2"}] + [{"id": pid, "split_from": "PL2"} for pid in ids[1:]]
    return {"lines": lines, "fronts": fronts}, out


def _split_picture(x0, x1, seam0, seam1):
    """Plinth (L 70) from y 300 to the floor (L 110) at y 360; between x0 and x1 the plinth's lower part is lighter
    (L 110 from a line seam0 -> seam1 down): a false floor line that holds only there."""
    img = np.full((480, 1000, 3), 200, np.uint8)
    img[300:360, :] = 70
    img[360:, :] = 110
    for x in range(x0, x1):
        y = int(round(seam0 + (seam1 - seam0) * (x - x0) / max(1, x1 - x0)))
        img[y:360, x] = 110
    return img


def _bottoms(spec):
    Q = quads(spec)
    return {f["id"]: (float(Q[f["id"]][3][1]), float(Q[f["id"]][2][1])) for f in spec["fronts"]
            if f.get("type") == "plinth"}


class SplitFloor(unittest.TestCase):
    """T9p r6 (bench, 46 maps vs 69113b1): the T9o clamp ran on each top_snap piece. Piece 0's clamp rewrote the
    shared bottom line from its own short span (extended over the run: hp1509_old PL3 became a triangle, BR on TR);
    the other pieces' clamps wrote PLn_b lines no part used; floor_paint_px measured each short piece alone and took
    a lighter band in the plinth for floor (own_hob_low PL5 3004 px, hp10_old PL3). A split plinth is clamped and
    measured as one, over its whole span; a piece is never clamped. 6.1-6.3 fail on T9p r5."""

    def _clamp(self, img):
        spec, out = _split_spec()
        PL._floor_clamp(spec, out, PL._lab(img), 1000, 480, dict(C, floor_clamp=True))
        return spec, out

    def test_6_1_false_line_under_the_last_piece_is_no_floor(self):
        img = _split_picture(850, 1000, 338, 338)                       # own_hob_low PL5: lighter band under W1
        spec, out = self._clamp(img)
        self.assertNotIn("PL5_b", spec["lines"])                         # no line no part uses
        self.assertNotIn("floor_clamp", out[3])                          # a piece is never clamped itself
        for pid, (l, r) in _bottoms(spec).items():
            self.assertAlmostEqual(l, 360.0, delta=1.0, msg=pid)
            self.assertAlmostEqual(r, 360.0, delta=1.0, msg=pid)
        px = PL.floor_paint_px(spec, img)
        self.assertNotIn("PL5", px)                                      # measured whole, on the parent
        self.assertLessEqual(px["PL2"] or 0.0, 50.0, px)

    def test_6_2_piece_zero_does_not_tilt_the_shared_line(self):
        img = _split_picture(0, 230, 350, 338)                           # hp1509_old: a slope under piece 0 only
        spec, out = self._clamp(img)
        b = _bottoms(spec)
        self.assertGreaterEqual(b["PL5"][1], 355.0, b)                   # the run's far end stays on the floor line
        self.assertGreater(b["PL5"][1] - 300.0, 40.0, b)                 # no piece collapses onto its top

    def test_6_3_whole_span_clamp_still_moves_a_deep_bottom(self):
        img = _split_picture(0, 1000, 345, 345)                          # the floor line is 15 px up all along
        spec, out = self._clamp(img)
        b = _bottoms(spec)
        for pid, (l, r) in b.items():
            self.assertAlmostEqual(l, 345.0, delta=3.0, msg=(pid, b))
            self.assertAlmostEqual(r, 345.0, delta=3.0, msg=(pid, b))
        self.assertIn("moved_px", out[0]["floor_clamp"])
        self.assertEqual(out[0]["floor_clamp"].get("span"), ["PL2", "PL3", "PL4", "PL5"])


def _two_runs(appliance=False):
    """T9m's two runs on one line (doors A x 60-260, C x 420-640) and an open shelf bay between them."""
    lines = {"T": [[0, 100], [700, 100]], "BOT": [[0, 300], [700, 300]], "V60": [[60, 50], [60, 400]],
             "V260": [[260, 50], [260, 400]], "V420": [[420, 50], [420, 400]], "V640": [[640, 50], [640, 400]]}
    fronts = [{"id": "A", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V260", "BOT", "V60"]},
              {"id": "C", "type": "front", "kind": "door", "group": "B", "sides": ["T", "V640", "BOT", "V420"]}]
    if appliance:                                      # a built-in appliance in the gap, its door into the band
        lines.update({"V265": [[265, 50], [265, 400]], "V415": [[415, 50], [415, 400]],
                      "AB": [[0, 318], [700, 318]]})
        fronts.append({"id": "DW", "type": "appliance", "kind": "appliance", "group": "B",
                       "sides": ["T", "V415", "AB", "V265"]})
    return {"lines": lines, "fronts": fronts}


def _bay_picture():
    img = np.full((420, 700, 3), 215, np.uint8)
    img[100:300, 60:260] = 175
    img[100:300, 420:640] = 175
    img[100:300, 260:420] = 90                        # the bay's inside
    img[300:335, 60:640] = 110                        # plinth
    img[335:, :] = 160                                # floor
    img[300:335, 418:421] = 25                        # the joint between the boards
    return img


class BayFloor(unittest.TestCase):
    """Run A's floor line is found 30 px deep (in the floor), as own_075318 PL1 before the clamp."""

    def _add(self, spec, **kw):
        orig = PL.search_floor

        def deep(run, *a, **k):
            r = orig(run, *a, **k)
            if r.get("accepted") and run[0]["f"]["id"] == "A":
                r["floor"] = [[x, y + 30.0] for x, y in r["floor"]]
                r["height_px"] = [h + 30.0 for h in r["height_px"]]
            return r
        PL.search_floor = deep
        try:
            from engine.rulepack import load_pack
            cfg = dict(load_pack("kitchens")["plinth_rule"], top_snap=False, **kw)
            return PL.add_plinths(spec, _bay_picture(), cfg)
        finally:
            PL.search_floor = orig

    def _right_end_of_a(self, new):
        Q = quads(new)
        qs = sorted([np.asarray(Q[f["id"]]) for f in new["fronts"] if f.get("type") == "plinth"], key=lambda q: q[0][0])
        return qs, max(qs[0][1][0], qs[0][2][0])

    def test_3_1_bay_joint_with_the_photo_floor(self):
        new, rep = self._add(_two_runs(), bay_floor=True)
        qs, xr = self._right_end_of_a(new)
        self.assertEqual(len(qs), 2, rep["plinths"])
        self.assertLess(abs(xr - 419.5), 2.5, (qs, rep["plinths"]))
        self.assertTrue(any(e.get("bay_floor") for p in rep["plinths"] for e in p["ends"]))
        self.assertTrue(all(abs(q[k][1] - 335) <= 3 for q in qs for k in (2, 3)), qs)   # floors on the seam

    def test_3_5_bay_plinth_joins_the_run_it_continues(self):
        """T9p r7 (owner's eye on the synced render, own_075318: PL1 from the tall unit through the shelf bay rendered
        92 vs 70 beside the drawer-run plinth PL2 - its own run, so its own light and no cap from the drawers): the
        plinth carried across an open bay (line_bay, it meets the next one in a joint) takes the run id of the plinth
        it continues, so a renderer lights them as one run. Fails on T9p r6."""
        new, rep = self._add(_two_runs(), bay_floor=True, bay_run=True)
        pls = [f for f in new["fronts"] if f.get("type") == "plinth"]
        self.assertEqual(len(pls), 2, rep["plinths"])
        self.assertEqual(len({f["run"] for f in pls}), 1, pls)
        right = max(pls, key=lambda f: np.asarray(quads(new)[f["id"]])[0][0])
        self.assertEqual(pls[0]["run"], right["id"])                     # the run of the plinth it continues
        self.assertEqual({p.get("run") for p in rep["plinths"]}, {right["id"]})

    def test_3_6_bay_run_off_keeps_own_runs_pack_off(self):
        new, rep = self._add(_two_runs(), bay_floor=True, bay_run=False)
        pls = [f for f in new["fronts"] if f.get("type") == "plinth"]
        self.assertEqual(sorted(f["run"] for f in pls), sorted(f["id"] for f in pls))
        self.assertFalse(PL.DEFAULTS["bay_run"])
        from engine.rulepack import load_pack
        # r7b, deliberate intent change (not a loosening): the pack turns bay_run OFF after the app renders - a shared
        # run kept two boards' photo difference (own_hob_low PL1 44 vs PL2 62); 3.5 still proves the switch works
        self.assertFalse(load_pack("kitchens")["plinth_rule"]["bay_run"])

    def test_3_2_off_bay_stays_open(self):
        new, rep = self._add(_two_runs(), bay_floor=False)
        _, xr = self._right_end_of_a(new)
        self.assertLess(xr, 330, rep["plinths"])

    def test_3_3_never_under_an_appliance(self):
        new, rep = self._add(_two_runs(appliance=True), bay_floor=True)
        qs, xr = self._right_end_of_a(new)
        self.assertLess(xr, 330, (qs, rep["plinths"]))

    def test_3_4_engine_off_by_default_pack_on(self):
        self.assertFalse(PL.DEFAULTS["bay_floor"])
        from engine.rulepack import load_pack
        self.assertTrue(load_pack("kitchens")["plinth_rule"]["bay_floor"])


if __name__ == "__main__":
    unittest.main()
