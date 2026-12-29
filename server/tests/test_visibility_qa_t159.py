"""T-159 step 1 (rulebook a1): Ruler's on-screen visibility rule, copied unchanged and REPORT ONLY. $0, light:
drawn arrays and the fake renderer on the synthetic kitchen (no Yuval render, no photo).

- the copied block is Ruler's engine/qa.py lines 54-204 byte for byte (checked against Ruler when it is on this PC,
  and always against the sha256 recorded in engine/SOURCES.md), thresholds = the approved 2026-11-23 numbers;
- the rule reads as Ruler's: a clean paint passes, a 2.5 pt contrasting rim and a visible 3 x 3 pt hole fail;
- nothing in the live path calls it: the job runner's only refusal is still assert_no_bleed, whose code is unchanged;
- the app adapter (cloud/visibility_report.measure) finds the painted fronts of a map and reports on them.

Run from server/:  .venv/Scripts/python -m unittest tests.test_visibility_qa_t159 -v
"""
import hashlib
import inspect
import os
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import engine.qa as qa  # noqa: E402
import engine.visibility_qa as vq  # noqa: E402

SERVER = Path(__file__).resolve().parent.parent
RULER_QA = Path(r"C:\DIR\AIDIR\Ruler\engine\qa.py")
BLOCK_SHA = "4d427047242b1ef6738cb722c0353fa4930aca6ec3ef8162917f87ec1b007650"   # Ruler qa.py lines 54-204 (LF)
RULER_FILE_SHA = "1f7f1e1bbeabf4a5989b60e933ed404f378ebc7865896c69954c04e56780f767"


def _src_lf(p: Path) -> bytes:
    return p.read_bytes().replace(b"\r\n", b"\n")


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class TestCopiedExactly(unittest.TestCase):
    def test_block_hash_in_copy(self):
        body = _src_lf(SERVER / "engine" / "visibility_qa.py")
        start = body.index(b"VISIBILITY_DEFAULTS = {")
        block = body[start:].rstrip(b"\n")
        self.assertEqual(_sha(block), BLOCK_SHA)

    @unittest.skipUnless(RULER_QA.is_file(), "Ruler repo not on this PC")
    def test_block_equals_ruler_source(self):
        src = RULER_QA.read_bytes()
        lines = src.replace(b"\r\n", b"\n").split(b"\n")
        block = b"\n".join(lines[53:204])
        self.assertTrue(block.startswith(b"VISIBILITY_DEFAULTS = {"))
        self.assertTrue(block.endswith(b"return rows, summary"))
        self.assertEqual(_sha(block), BLOCK_SHA)
        if _sha(src) != RULER_FILE_SHA:              # Ruler moved on: the copy still matches the copied lines above
            print("note: Ruler engine/qa.py changed since the T-159 copy")

    def test_sources_md_records_it(self):
        s = (SERVER / "engine" / "SOURCES.md").read_text(encoding="utf-8")
        self.assertIn("visibility_qa.py", s)
        self.assertIn(RULER_FILE_SHA, s)
        self.assertIn(BLOCK_SHA, s)

    def test_approved_numbers(self):
        self.assertEqual(vq.VISIBILITY_DEFAULTS, {
            "view_long_pt": 1366, "rim_pt_max": 1.0, "rim_pt_max_lowcontrast": 2.0, "low_contrast_dE": 10.0,
            "hole_min_area_pt2": 4.0, "hole_visible_dE": 10.0, "large_front_pt": 100.0, "large_coverage_pct": 98.0,
            "rim_percentile": 95, "rim_door_only": True})


class TestBleedRefusalUnchanged(unittest.TestCase):
    """Condition 3: assert_no_bleed and its refusal unchanged (code as of f6b10ba)."""

    def test_assert_no_bleed_code(self):
        def h(o):
            return _sha(inspect.getsource(o).replace("\r\n", "\n").encode())
        self.assertEqual(h(qa.assert_no_bleed), "3be5cfb76349d95a3d62eeb54caa7486f4b364fe235e2d5f7f3090b10581a1d8")
        self.assertEqual(h(qa.BleedError), "bac265c8a9c4f8cbc822add87bc2cbb4554eb28c9195b6c3448ab08506d8dc0d")

    def test_live_path_does_not_call_visibility(self):
        for rel in ("cloud/jobs.py", "cloud/providers.py", "cloud/render_selftest.py", "engine/renderer.py",
                    "engine/qa.py", "app.py", "cloud_app.py"):
            p = SERVER / rel
            if p.is_file():
                t = p.read_text(encoding="utf-8")
                self.assertNotIn("visibility_qa", t, rel)
                self.assertNotIn("visibility_report", t, rel)


def _scene(rim_px=0, hole_px=0, contrast=True):
    """A 1366 x 683 photo (1 px = 1 pt): one 300 x 300 front, painted except a rim / a hole."""
    H, W = 683, 1366
    orig = np.full((H, W, 3), (60, 60, 60) if contrast else (200, 200, 200), np.uint8)    # outside: dark wall
    y0, y1, x0, x1 = 100, 400, 200, 500
    orig[y0:y1, x0:x1] = (225, 228, 230)                                                 # the old door (light)
    quad = np.zeros((H, W), bool)
    quad[y0:y1, x0:x1] = True
    paint = quad.copy()
    if rim_px:
        paint[y0:y0 + rim_px, x0:x1] = False
        paint[y1 - rim_px:y1, x0:x1] = False
        paint[y0:y1, x0:x0 + rim_px] = False
        paint[y0:y1, x1 - rim_px:x1] = False
    if hole_px:
        paint[250:250 + hole_px, 350:350 + hole_px] = False
    out = orig.copy()
    out[paint] = (59, 83, 107)                                                           # new colour (dark blue)
    occ = np.zeros((H, W), bool)
    return orig, out, paint, [("F1", quad)], occ, occ.copy()


class TestRuleReadsAsRuler(unittest.TestCase):
    def test_clean_paint_passes(self):
        rows, s = vq.visibility_qa(*_scene())
        self.assertEqual((s["fronts"], s["pass"]), (1, 1))

    def test_wide_rim_fails(self):
        rows, s = vq.visibility_qa(*_scene(rim_px=3))
        self.assertEqual(s["fail"], 1)
        self.assertTrue(any(r.startswith("rim") for r in rows[0]["reasons"]), rows[0]["reasons"])

    def test_visible_hole_fails(self):
        rows, s = vq.visibility_qa(*_scene(hole_px=3))
        self.assertEqual(rows[0]["holes_visible"], 1, rows[0])
        self.assertFalse(rows[0]["pass"])


class TestAppAdapter(unittest.TestCase):
    def test_reports_on_painted_fronts_only(self):
        from cloud.providers import FakeRenderEngine
        from cloud.visibility_report import measure
        from tests.test_yuval_render import synthetic_map
        from tests.test_cloud_api import synthetic_kitchen
        img, doc = synthetic_kitchen(900, 600), synthetic_map()
        out, mask, _ = FakeRenderEngine().render(img, doc, "#3B536B")
        qa.assert_no_bleed(img, out, mask)
        rows, s = measure(img, doc, out, mask)
        self.assertEqual(sorted(r["id"] for r in rows), ["B1", "B2", "B3", "U1", "U2", "U3"])   # glass / unquoted out
        self.assertEqual(s["scale_pt_per_px"], round(1366 / 900, 4))


if __name__ == "__main__":
    unittest.main()
