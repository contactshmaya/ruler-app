"""T-157 (rulebook a7, rule 4.7) - each render result's `bleed_pct` is the measured exterior bleed of the image the
server returns, not a typed 0.0. The refusal itself is unchanged: `assert_no_bleed` still refuses any changed pixel
outside the paint mask (HTTP job error RENDER_QA_FAILED). $0: fake login, fake renderer, synthetic kitchen only.

r2 (one pass): `assert_no_bleed` measures the share of changed pixels outside the mask once and returns it; the
refusal uses that same count (any changed pixel outside the mask refuses, no tolerance), and the job writes the returned
value. A render that passed the refusal has no changed exterior pixel, so the measured number of any returned render is
0.0: the point is that it is measured. The old condition (`np.array_equal(orig[~mask], out[~mask])`) is kept below as
the reference the new one must match case by case.

Run from server/:  .venv/Scripts/python -m unittest tests.test_bleed_measured_t157 -v
"""
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cloud.jobs as jobs  # noqa: E402
from engine.qa import BleedError, assert_no_bleed, exterior_bleed_pct  # noqa: E402
from cloud.providers import FakeRenderEngine  # noqa: E402
from tests.test_cloud_api import BleedingRenderer, rid  # noqa: E402
from tests import test_straighten_preview as sp  # noqa: E402  (module import: its class is not collected here)

SENTINEL = 0.000123          # a value no code path types; only a measurement through the spy can produce it


class Spy:
    """Wraps the real check: records each call's arrays; a refusal goes through; else answers the real measured
    number (or a sentinel standing for it)."""

    def __init__(self, answer=None):
        self.calls, self.answer = [], answer

    def __call__(self, orig, out, region):
        self.calls.append((orig, out, region))
        real = assert_no_bleed(orig, out, region)            # raises BleedError on any exterior change
        self.calls[-1] += (real,)
        return real if self.answer is None else self.answer


class OneValueBleedRenderer(FakeRenderEngine):
    """The smallest possible bleed: one channel of one pixel outside the fronts, off by 1."""

    def render(self, image_bgr, map_doc, color_hex, **kw):
        out, mask, info = super().render(image_bgr, map_doc, color_hex, **kw)
        assert not mask[0, 0]
        out[0, 0, 1] = (int(out[0, 0, 1]) + 1) % 256
        return out, mask, info


def old_refuses(orig, out, mask):
    """The refusal condition before T-157 r2 (c6d6d3c), as the reference."""
    return not np.array_equal(orig[~mask], out[~mask])


class TestCheckOnePass(unittest.TestCase):
    def test_same_refusal_as_before_case_by_case(self):
        rng = np.random.default_rng(157)
        for k in range(300):
            h, w = int(rng.integers(1, 40)), int(rng.integers(1, 40))
            orig = rng.integers(0, 256, (h, w, 3), dtype=np.uint8) if k % 3 else rng.integers(0, 256, (h, w), dtype=np.uint8)
            mask = rng.random((h, w)) < rng.choice([0.0, 0.3, 0.9, 1.0])
            out = orig.copy()
            for _ in range(int(rng.integers(0, 4))):         # 0-3 changed values anywhere (inside or outside)
                y, x = int(rng.integers(0, h)), int(rng.integers(0, w))
                if out.ndim == 3:
                    c = int(rng.integers(0, 3))
                    out[y, x, c] = (int(out[y, x, c]) + int(rng.integers(1, 256))) % 256
                else:
                    out[y, x] = (int(out[y, x]) + int(rng.integers(1, 256))) % 256
            out[mask] = rng.integers(0, 256, out[mask].shape, dtype=np.uint8)   # painting inside is free
            try:
                got, refused = assert_no_bleed(orig, out, mask), False
            except BleedError:
                got, refused = None, True
            self.assertEqual(refused, old_refuses(orig, out, mask), k)
            if not refused:
                self.assertEqual(got, exterior_bleed_pct(orig, out, mask), k)
                self.assertEqual(got, 0.0)

    def test_one_value_off_by_one_refused(self):
        orig = np.full((30, 40, 3), 120, np.uint8)
        mask = np.zeros((30, 40), bool); mask[5:25, 5:35] = True
        out = orig.copy(); out[mask] = (59, 83, 107)
        self.assertEqual(assert_no_bleed(orig, out, mask), 0.0)
        out[0, 0, 2] = 121
        with self.assertRaises(BleedError) as e:
            assert_no_bleed(orig, out, mask)
        n_out = 30 * 40 - 20 * 30
        self.assertIn(f"{100.0 / n_out:.4f} %", str(e.exception))     # the same share as exterior_bleed_pct reports
        self.assertEqual(round(100.0 / n_out, 4), round(exterior_bleed_pct(orig, out, mask), 4))

    def test_shape_mismatch_still_refused(self):
        a = np.zeros((4, 4, 3), np.uint8)
        with self.assertRaises(BleedError):
            assert_no_bleed(a, np.zeros((4, 5, 3), np.uint8), np.zeros((4, 4), bool))
        with self.assertRaises(BleedError):
            assert_no_bleed(a, a.copy(), np.zeros((4, 5), bool))


class TestBleedMeasured(sp.TestStraightenPreview):
    """Reuses the straighten helpers (check_map, straighten); the base class's own tests are not run here."""

    def render(self, ph, **kw):
        return self.a.post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(),
                                                         "color": "#3b536b", **kw})

    def job(self, r):
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        return self.a.get(f"/api/v1/jobs/{r.json()['job_id']}").json()

    def test_result_carries_measured_number(self):
        self.make()
        ph, _ = self.mapped_photo()
        spy = Spy()
        with mock.patch.object(jobs, "assert_no_bleed", spy, create=False):
            j = self.job(self.render(ph))
        self.assertEqual(j["status"], "done", j.get("error"))
        self.assertEqual(len(spy.calls), 1)
        orig, out, region, real = spy.calls[0]   # one call: the check measured once, no second pass
        # measured on the render the server returned, against its paint mask, with the photo it started from
        self.assertEqual((out.shape, region.shape, region.dtype), (orig.shape, orig.shape[:2], np.dtype(bool)))
        self.assertEqual(int(region.sum()), j["result"]["painted_px"])
        self.assertEqual(j["result"]["bleed_pct"], real)
        self.assertEqual(real, 0.0)          # it passed the refusal, so nothing outside the mask changed

    def test_number_is_the_measurement_not_a_constant(self):
        self.make()
        ph, _ = self.mapped_photo()
        with mock.patch.object(jobs, "assert_no_bleed", Spy(SENTINEL), create=False):
            j = self.job(self.render(ph))
        self.assertEqual((j["status"], j["result"]["bleed_pct"]), ("done", SENTINEL))

    def test_straighten_step1_number_measured(self):
        self.make(straighten_preview="stub")
        ph, _ = self.mapped_photo()
        v = self.check_map(ph)
        with mock.patch.object(jobs, "assert_no_bleed", Spy(SENTINEL), create=False):
            j = self.job(self.straighten(ph, map_version=v))
        self.assertEqual(j["status"], "done", j.get("error"))
        # D-176: still no number claimed for the step-2 image; the step-1 number is the measured one
        self.assertEqual((j["result"]["bleed_pct"], j["result"]["step1_bleed_pct"]), (None, SENTINEL))

    def test_refusal_unchanged(self):
        """A render with 1 bleed pixel (BleedingRenderer: one pixel outside the fronts) is still refused."""
        self.make(renderer=BleedingRenderer())
        ph, _ = self.mapped_photo()
        j = self.job(self.render(ph))
        self.assertEqual((j["status"], j["error"]["reason"]), ("failed", "RENDER_QA_FAILED"))

    def test_one_value_off_by_one_refused(self):
        """The smallest bleed (one channel of one pixel, off by 1) is still refused, no tolerance."""
        self.make(renderer=OneValueBleedRenderer())
        ph, _ = self.mapped_photo()
        j = self.job(self.render(ph))
        self.assertEqual((j["status"], j["error"]["reason"]), ("failed", "RENDER_QA_FAILED"))


# the inherited straighten tests run in their own module, not twice
for _name in [n for n in dir(sp.TestStraightenPreview) if n.startswith("test_")]:
    if getattr(TestBleedMeasured, _name) is getattr(sp.TestStraightenPreview, _name):
        setattr(TestBleedMeasured, _name, None)

if __name__ == "__main__":
    unittest.main()
