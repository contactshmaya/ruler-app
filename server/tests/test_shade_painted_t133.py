"""T-133: Ruler patch 3 (export_web._ruler_shade_lines) repaints the band around a joint in the LOCAL PAINT colour. That
colour is a mean over a 21x21 window. It must count only pixels the renderer painted: an occluder kept as photo (a
chair in front of a cabinet) or unpainted photo inside the paint union must never feed it. Before T-133 a light chair
under the window turned the band over the chair rail light (own_075332 / own_075445: 115 against 92 with the step off).
Synthetic arrays only, $0."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PAINT = 90          # the renderer's flat paint
PHOTO = 200         # light photo: old fronts, and the occluder kept as photo


def _scene():
    from cloud.providers import _yuval_engine
    _yuval_engine()
    import export_web
    shape = (100, 100, 3)
    spec = {"fronts": [{"id": "A", "type": "front", "quad": [[20, 20], [80, 20], [80, 50], [20, 50]]},
                       {"id": "B", "type": "front", "quad": [[20, 50], [80, 50], [80, 80], [20, 80]]}]}
    fo = export_web._ruler_fronts_only(shape, spec, 100)
    fronts = np.zeros(shape[:2], bool)
    fronts[20:80, 20:80] = True                     # the paint union, occluder included (as _front_mask gives it)
    before = np.full(shape, PHOTO, np.uint8)
    after = before.copy()
    after[fronts] = PAINT
    after[53:80, 20:80] = before[53:80, 20:80]      # a light occluder over front B, from just under the joint band
    return export_web, before, after, fronts, fo


class TestShadePaintedOnly(unittest.TestCase):
    def _band_is_paint(self, out):
        """The +-2 px band around the joint at y 50: rows 48 / 52 are the paint; rows 49 / 51 carry the anti-aliased
        edge of the line, so they lie between the line's shade and the paint, never lighter than the paint."""
        for y in (48, 52):
            band = out[y, 30:70].astype(int)
            self.assertLessEqual(int(np.abs(band - PAINT).max()), 3, f"row {y}: {band.min()}-{band.max()}")
        for y in (49, 51):
            band = out[y, 30:70].astype(int)
            self.assertLessEqual(int(band.max()), PAINT + 3, f"row {y}: {band.min()}-{band.max()}")
            self.assertGreaterEqual(int(band.min()), int(0.65 * PAINT) - 3, f"row {y}: {band.min()}-{band.max()}")

    def test_band_keeps_painted_tone_beside_light_occluder(self):
        export_web, before, after, fronts, fo = _scene()
        rep = {}
        out = export_web._ruler_finish(after, before, fronts, None, rep, fo)
        self.assertNotIn("shade_error", rep)
        self.assertNotIn("edge_error", rep)
        self._band_is_paint(out)
        line = out[50, 30:70].astype(int)
        self.assertLess(int(line.max()), PAINT)      # the joint line is still drawn, a darker shade of the paint
        self.assertGreater(int(line.min()), 0.65 * PAINT - 4)                  # ... of the PAINT, not of the photo
        self.assertTrue(np.array_equal(out[55:80, 20:80], before[55:80, 20:80]))   # the occluder stays photo

    def test_all_painted_unchanged(self):
        """With no occluder (every front pixel painted) the step does what it did before T-133."""
        export_web, before, after, fronts, fo = _scene()
        after[fronts] = PAINT
        rep = {}
        out = export_web._ruler_finish(after, before, fronts, None, rep, fo)
        self._band_is_paint(out)
        self.assertLess(int(out[50, 30:70].max()), PAINT)
        self.assertGreater(rep.get("shade_line_px", 0), 0)


class TestEdgeFinishPaintedOnly(unittest.TestCase):
    """T-133 Patch 2: the edge finish (_ruler_finish, patch 2) measures the local paint (ref luma, fill colour) over
    painted pixels only. Before, a light occluder kept as photo inside the paint union lifted ref, so the paint at a
    front's rim counted as "dark" and was refilled with the light mean (own_075445 r4d: 89 -> 127-129)."""

    def test_rim_keeps_paint_beside_light_occluder(self):
        from cloud.providers import _yuval_engine
        _yuval_engine()
        import export_web
        before = np.full((100, 100, 3), PHOTO, np.uint8)
        fronts = np.zeros((100, 100), bool)
        fronts[20:80, 20:80] = True
        after = before.copy()
        after[fronts] = PAINT
        after[26:80, 20:80] = before[26:80, 20:80]      # a light occluder (photo) just under the front's top rim
        rep = {}
        out = export_web._ruler_finish(after, before, fronts, None, rep, None)
        self.assertNotIn("edge_error", rep)
        rim = out[20:24, 30:70].astype(int)
        self.assertLessEqual(int(np.abs(rim - PAINT).max()), 3, f"rim {rim.min()}-{rim.max()}")
        self.assertTrue(np.array_equal(out[30:80, 20:80], before[30:80, 20:80]))   # the occluder stays photo


if __name__ == "__main__":
    unittest.main()
