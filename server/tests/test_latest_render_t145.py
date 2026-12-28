"""T-145: the photo's latest preview carries the ids of the fronts T-144's worktop band trimmed in that render
(`latest_render.worktop_trimmed`), so the carpenter's price step can remind him to check their top line on the map
(the map's top line - and so the quoted size - is still too high). Empty when nothing was trimmed; a refused front is
not listed (nothing changed there). $0: fake login, fake map engine, a stub renderer on the fake one, synthetic images.
The same tests run through the Supabase adapters (fake Supabase) below.

Run from server/:  .venv/Scripts/python -m unittest tests.test_latest_render_t145 -v
"""
import os
import sys
import unittest
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.providers import FakeRenderEngine  # noqa: E402
from tests.test_cloud_api import ApiCase, rid  # noqa: E402


class TrimRenderer(FakeRenderEngine):
    """The fake render, reporting the worktop band T-144 would record (ids set per test)."""
    def __init__(self):
        self.trimmed, self.refused = [], []

    def render(self, *a, **kw):
        out, mask, info = super().render(*a, **kw)
        info = dict(info, worktop_band={"trimmed": [{"id": i, "trimmed_height_px": 8.0} for i in self.trimmed],
                                        "refused": [{"id": i, "why": "not_straight"} for i in self.refused]})
        return out, mask, info


class TestWorktopTrimmed(ApiCase):
    def setUp(self):
        self.rend = TrimRenderer()
        self.make(renderer=self.rend)
        self.ph, _ = self.mapped_photo()

    def render(self):
        r = self.a.post("/api/v1/jobs/render", json={"photo_id": self.ph["photo_id"], "request_id": rid(), "color": "#3B536B"})
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        self.clock.t = self.clock.t + timedelta(minutes=1)
        return r.json()["job_id"]

    def latest(self):
        one = self.a.get(f"/api/v1/photos/{self.ph['photo_id']}").json()["latest_render"]
        listed = next(x for x in self.a.get(f"/api/v1/projects/{self.ph['project_id']}").json()["photos"]
                      if x["photo_id"] == self.ph["photo_id"])["latest_render"]
        self.assertEqual(one, listed)                                  # both routes agree
        return one

    def test_nothing_trimmed_is_an_empty_list(self):
        self.render()
        self.assertEqual(self.latest()["worktop_trimmed"], [])

    def test_trimmed_ids_listed_refused_not(self):
        self.rend.trimmed, self.rend.refused = ["F5", "F7"], ["F6"]
        jid = self.render()
        lr = self.latest()
        self.assertEqual(lr["job_id"], jid)
        self.assertEqual(lr["worktop_trimmed"], ["F5", "F7"])

    def test_the_newest_render_decides(self):
        self.rend.trimmed = ["F5"]
        self.render()
        self.rend.trimmed = []
        self.render()
        self.assertEqual(self.latest()["worktop_trimmed"], [])

    def test_old_result_without_the_band_reads_empty(self):
        self.render()
        repo = self.app.state.repo
        j = repo.get_job(self.A, self.latest()["job_id"])
        j.result = None                                                # a render from before T-144
        repo.update_job(j)
        self.assertEqual(self.latest()["worktop_trimmed"], [])


class SupabaseWorktopTrimmed(TestWorktopTrimmed):
    SUPABASE = True


if __name__ == "__main__":
    unittest.main()
