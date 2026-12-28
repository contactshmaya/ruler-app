"""T-157 (rulebook a7, rule 4.7) - each render result's `bleed_pct` is the measured exterior bleed of the image the
server returns, not a typed 0.0. The refusal itself is unchanged: `assert_no_bleed` still refuses any changed pixel
outside the paint mask (HTTP job error RENDER_QA_FAILED). $0: fake login, fake renderer, synthetic kitchen only.

The measured value comes from `engine.qa.exterior_bleed_pct` on the same (photo, render, paint mask) triple the
refusal checked, the same pixel comparison the refusal reports in its own error text. A render that passed the refusal
has no changed exterior pixel, so the measured number of any returned render is 0.0: the point is that it is measured.

Run from server/:  .venv/Scripts/python -m unittest tests.test_bleed_measured_t157 -v
"""
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cloud.jobs as jobs  # noqa: E402
from engine.qa import exterior_bleed_pct  # noqa: E402
from tests.test_cloud_api import BleedingRenderer, rid  # noqa: E402
from tests import test_straighten_preview as sp  # noqa: E402  (module import: its class is not collected here)

SENTINEL = 0.000123          # a value no code path types; only a measurement through the spy can produce it


class Spy:
    """Wraps the real measurement: records each call's arrays and answers the real number (or a sentinel)."""

    def __init__(self, answer=None):
        self.calls, self.answer = [], answer

    def __call__(self, orig, out, region):
        real = exterior_bleed_pct(orig, out, region)
        self.calls.append((orig, out, region, real))
        return real if self.answer is None else self.answer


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
        with mock.patch.object(jobs, "exterior_bleed_pct", spy, create=False):
            j = self.job(self.render(ph))
        self.assertEqual(j["status"], "done", j.get("error"))
        self.assertEqual(len(spy.calls), 1)
        orig, out, region, real = spy.calls[0]
        # measured on the render the server returned, against its paint mask, with the photo it started from
        self.assertEqual((out.shape, region.shape, region.dtype), (orig.shape, orig.shape[:2], np.dtype(bool)))
        self.assertEqual(int(region.sum()), j["result"]["painted_px"])
        self.assertEqual(j["result"]["bleed_pct"], real)
        self.assertEqual(real, 0.0)          # it passed the refusal, so nothing outside the mask changed

    def test_number_is_the_measurement_not_a_constant(self):
        self.make()
        ph, _ = self.mapped_photo()
        with mock.patch.object(jobs, "exterior_bleed_pct", Spy(SENTINEL), create=False):
            j = self.job(self.render(ph))
        self.assertEqual((j["status"], j["result"]["bleed_pct"]), ("done", SENTINEL))

    def test_straighten_step1_number_measured(self):
        self.make(straighten_preview="stub")
        ph, _ = self.mapped_photo()
        v = self.check_map(ph)
        with mock.patch.object(jobs, "exterior_bleed_pct", Spy(SENTINEL), create=False):
            j = self.job(self.straighten(ph, map_version=v))
        self.assertEqual(j["status"], "done", j.get("error"))
        # D-176: still no number claimed for the step-2 image; the step-1 number is the measured one
        self.assertEqual((j["result"]["bleed_pct"], j["result"]["step1_bleed_pct"]), (None, SENTINEL))

    def test_refusal_unchanged(self):
        """The check decides, not the number: a bleeding render is refused even if the measurement said 0.0."""
        self.make(renderer=BleedingRenderer())
        ph, _ = self.mapped_photo()
        with mock.patch.object(jobs, "exterior_bleed_pct", Spy(0.0), create=False):
            j = self.job(self.render(ph))
        self.assertEqual((j["status"], j["error"]["reason"]), ("failed", "RENDER_QA_FAILED"))


# the inherited straighten tests run in their own module, not twice
for _name in [n for n in dir(sp.TestStraightenPreview) if n.startswith("test_")]:
    if getattr(TestBleedMeasured, _name) is getattr(sp.TestStraightenPreview, _name):
        setattr(TestBleedMeasured, _name, None)

if __name__ == "__main__":
    unittest.main()
