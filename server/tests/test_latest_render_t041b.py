"""T-041b: a photo's newest finished preview is part of the photo payload (GET /photos/{id}, GET / PATCH /projects/{id}),
so the app shows it after a reload and on every device. $0: fake login, fake map + render engines, synthetic images.
The same tests run through the Supabase adapters (fake Supabase) below. Own rows only (app-CLAUDE §4 cross-user).

Run from server/:  .venv/Scripts/python -m unittest tests.test_latest_render_t041b -v
"""
import os
import sys
import unittest
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.repo import Job, new_id  # noqa: E402
from tests.test_cloud_api import ApiCase, FlakyRenderer, rid  # noqa: E402


class TestLatestRender(ApiCase):
    def render(self, ph, color="#3B536B", c=None):
        r = (c or self.a).post("/api/v1/jobs/render", json={"photo_id": ph["photo_id"], "request_id": rid(), "color": color})
        self.assertEqual(r.status_code, 202, r.content)
        self.drain()
        return r.json()["job_id"]

    def tick(self, minutes=1):
        self.clock.t = self.clock.t + timedelta(minutes=minutes)

    def latest(self, ph, c=None):
        """The photo's latest_render from both routes (they must agree)."""
        c = c or self.a
        one = c.get(f"/api/v1/photos/{ph['photo_id']}")
        self.assertEqual(one.status_code, 200, one.content)
        pr = c.get(f"/api/v1/projects/{ph['project_id']}")
        self.assertEqual(pr.status_code, 200, pr.content)
        listed = next(x for x in pr.json()["photos"] if x["photo_id"] == ph["photo_id"])
        self.assertEqual(listed["latest_render"], one.json()["latest_render"])
        return one.json()["latest_render"]

    def test_none(self):
        self.make()
        ph = self.photo()
        self.assertIsNone(ph["latest_render"])                     # the upload answer: a new photo has none
        self.assertIsNone(self.latest(ph))
        ph, _ = self.mapped_photo()
        self.assertIsNone(self.latest(ph))                         # mapped, no preview made

    def test_done(self):
        self.make()
        ph, _ = self.mapped_photo()
        jid = self.render(ph, "#3b536b")
        lr = self.latest(ph)
        self.assertEqual({k: lr[k] for k in ("job_id", "color", "map_version")}, {"job_id": jid, "color": "#3B536B", "map_version": 1})
        self.assertTrue(lr["finished_at"])
        self.assertEqual(self.a.get(f"/api/v1/jobs/{lr['job_id']}/image").status_code, 200)   # the image the app loads

    def test_newest_done_wins(self):
        self.make()
        ph, _ = self.mapped_photo()
        self.render(ph, "#112233")
        self.tick()
        second = self.render(ph, "#445566")
        self.assertEqual((self.latest(ph)["job_id"], self.latest(ph)["color"]), (second, "#445566"))

    def test_failed_then_done(self):
        self.make(renderer=FlakyRenderer(3))                       # the first job fails all 3 tries, the next works
        ph, _ = self.mapped_photo()
        failed = self.render(ph)
        self.assertEqual(self.a.get(f"/api/v1/jobs/{failed}").json()["status"], "failed")
        self.assertIsNone(self.latest(ph))                         # a failed render is never offered
        self.tick()
        done = self.render(ph, "#445566")
        self.assertEqual(self.latest(ph)["job_id"], done)

    def test_done_then_failed_keeps_the_done_one(self):
        self.make()
        ph, _ = self.mapped_photo()
        done = self.render(ph)
        self.tick()
        repo = self.app.state.repo
        repo.add_job_or_existing(Job(new_id(), self.A, "render", rid(), "x", ph["photo_id"], {"color": "#000000", "map_version": 1},
                                     status="failed", created_at=self.clock(), finished_at=self.clock()))
        self.assertEqual(self.latest(ph)["job_id"], done)

    def test_newer_queued_or_running_job_does_not_hide_the_last_done(self):
        self.make()
        ph, _ = self.mapped_photo()
        done = self.render(ph)
        self.tick()
        repo = self.app.state.repo
        for status in ("queued", "running"):                       # put in directly: the runner never picks them up
            repo.add_job_or_existing(Job(new_id(), self.A, "render", rid(), "x", ph["photo_id"],
                                         {"color": "#000000", "map_version": 1}, status=status, created_at=self.clock()))
        self.assertEqual(self.latest(ph)["job_id"], done)

    def test_align_fronts_job_is_not_the_preview(self):
        self.make()
        ph, _ = self.mapped_photo()
        done = self.render(ph)
        self.tick()
        self.app.state.repo.add_job_or_existing(Job(
            new_id(), self.A, "render", rid(), "straighten|x", ph["photo_id"], {"color": "#000000", "map_version": 1, "mode": "straighten"},
            status="done", created_at=self.clock(), finished_at=self.clock()))
        self.assertEqual(self.latest(ph)["job_id"], done)

    def test_each_photo_its_own(self):
        self.make()
        ph1, _ = self.mapped_photo()
        r = self.a.post(f"/api/v1/projects/{ph1['project_id']}/photos", content=self._jpeg(),
                        params={"request_id": rid()}, headers={"content-type": "image/jpeg"})
        self.assertEqual(r.status_code, 201, r.content)
        ph2 = r.json()
        self.assertEqual(self.auto_map(ph2["photo_id"]).status_code, 202)
        self.drain()
        j1 = self.render(ph1, "#112233")
        self.tick()
        self.assertEqual(self.latest(ph1)["job_id"], j1)
        self.assertIsNone(self.latest(ph2))
        j2 = self.render(ph2, "#445566")
        self.assertEqual((self.latest(ph1)["job_id"], self.latest(ph2)["job_id"]), (j1, j2))

    def test_photos_purged_hides_older_renders(self):
        """D-17: after the retention purge the render files are gone, so an older render is not offered."""
        self.make()
        ph, _ = self.mapped_photo()
        self.render(ph)
        self.tick()
        repo = self.app.state.repo
        pr = repo.get_project(self.A, ph["project_id"])
        repo.set_closed(self.A, pr.id, self.clock())
        self.tick()
        self.assertTrue(repo.mark_photos_purged(self.A, pr.id, self.clock(), repo.get_project(self.A, pr.id).closed_at))
        self.assertIsNone(self.latest(ph))

    def test_cross_user_b_never_sees_a_latest_render(self):
        self.make()
        ph, _ = self.mapped_photo()
        jid = self.render(ph)
        # B: A's photo and job are 404, B's own job list shows nothing of A's
        self.assertEqual(self.b.get(f"/api/v1/photos/{ph['photo_id']}").status_code, 404)
        self.assertEqual(self.b.get(f"/api/v1/projects/{ph['project_id']}").status_code, 404)
        self.assertEqual(self.b.get(f"/api/v1/jobs/{jid}/image").status_code, 404)
        for pr in self.b.get("/api/v1/projects").json():
            self.assertNotIn(jid, str(pr))
        # B's own photo with its own render: only B's render, never A's
        phb = self.photo(c=self.b)
        self.assertIsNone(self.latest(phb, c=self.b))
        self.assertEqual(self.auto_map(phb["photo_id"], c=self.b).status_code, 202)
        self.drain()
        jb = self.render(phb, c=self.b)
        self.assertEqual(self.latest(phb, c=self.b)["job_id"], jb)
        self.assertEqual(self.latest(ph)["job_id"], jid)
        # the repo itself: B asking for A's photo id gets nothing
        repo = self.app.state.repo
        self.assertEqual(repo.latest_renders(self.B, [ph["photo_id"]]), {})
        self.assertEqual(set(repo.latest_renders(self.A, [ph["photo_id"], phb["photo_id"]])), {ph["photo_id"]})

    @staticmethod
    def _jpeg():
        from tests.test_cloud_api import jpeg, synthetic_kitchen
        return jpeg(synthetic_kitchen())


class SupabaseLatestRender(TestLatestRender):
    SUPABASE = True

    def test_one_read_filtered_by_user(self):
        self.make()
        ph, _ = self.mapped_photo()
        self.render(ph)
        n = len(self.fake.requests)
        self.a.get(f"/api/v1/photos/{ph['photo_id']}")
        reads = [q for m, path, q in self.fake.requests[n:] if path == "/rest/v1/jobs" and m == "GET"]
        self.assertEqual(len(reads), 1)
        # T-094 r2: the same one read now also brings the finished automatic maps (the unfinished-map flag)
        self.assertEqual((reads[0]["user_id"], reads[0]["kind"], reads[0]["status"]), (f"eq.{self.A}", "in.(render,auto_map)", "eq.done"))


if __name__ == "__main__":
    unittest.main()
