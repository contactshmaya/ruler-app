"""T-095 – "You can leave this screen" is true on the engine side ($0, fake provider, synthetic kitchen only).

The app may say the carpenter can leave the processing screen only if the automatic map job carries on with nobody
polling it, and the map is there when the app comes back. What the app does on return (web/src/core/shellStore.ts
startMaps): it sends the same request id again (kept on the device) and polls that job. So:

1. A job held inside the provider keeps running while no client asks about it; once the provider answers, the job
   ends `done` with a saved map, still without any poll.
2. On return, the same request id gives the same job (200, not a new one), `done`, and the map is there; the provider
   was called once and one ledger row was settled (no second paid call).
3. A return while the map still runs gets the same running job, never a second paid call.
"""
import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_cloud_api import ApiCase, CountingProvider, rid  # noqa: E402


class HeldProvider(CountingProvider):
    """Answers only after `release` is set (the map 'takes long'); `started` is set once it runs."""

    def __init__(self):
        super().__init__()
        self.started, self.release = threading.Event(), threading.Event()

    def auto_map(self, image_bgr, job_params=None):
        self.started.set()
        if not self.release.wait(10):
            raise AssertionError("never released")
        return super().auto_map(image_bgr, job_params)


class TestJobRunsWithScreenClosed(ApiCase):
    def setUp(self):
        self.make(provider=HeldProvider())
        self.ph = self.photo()
        self.same = rid()

    def tearDown(self):
        self.provider.release.set()
        super().tearDown()

    def test_job_finishes_without_any_poll_and_the_map_is_there_on_return(self):
        r = self.auto_map(self.ph["photo_id"], request_id=self.same)
        self.assertEqual(r.status_code, 202, r.content)
        job_id = r.json()["job_id"]
        # the screen is closed: no GET /jobs from here on until the return
        self.assertTrue(self.provider.started.wait(5), "the job did not start without a client")
        time.sleep(0.2)
        self.assertEqual(self.app.state.runner.open_jobs(), 1)              # still running, nobody asking
        self.provider.release.set()
        self.drain()
        self.assertEqual(self.app.state.runner.open_jobs(), 0)
        # the return: the same request id (as startMaps sends it), then the job and the map
        back = self.auto_map(self.ph["photo_id"], request_id=self.same)
        self.assertEqual(back.status_code, 200, back.content)
        self.assertEqual(back.json()["job_id"], job_id)
        self.assertEqual(back.json()["status"], "done")
        j = self.a.get(f"/api/v1/jobs/{job_id}").json()
        self.assertEqual((j["status"], j["result"]["map_version"]), ("done", 1))
        m = self.a.get(f"/api/v1/photos/{self.ph['photo_id']}/map")
        self.assertEqual(m.status_code, 200)
        self.assertEqual(m.json()["version"], 1)
        self.assertEqual(self.provider.calls, 1)
        self.assertEqual([(x.status, x.actual_usd) for x in self.guard.rows()], [("settled", 0.05)])

    def test_return_while_still_running_gets_the_same_job(self):
        r = self.auto_map(self.ph["photo_id"], request_id=self.same)
        self.assertTrue(self.provider.started.wait(5))
        back = self.auto_map(self.ph["photo_id"], request_id=self.same)
        self.assertEqual(back.status_code, 200, back.content)
        self.assertEqual((back.json()["job_id"], back.json()["status"]), (r.json()["job_id"], "running"))
        self.provider.release.set()
        self.drain()
        self.assertEqual(self.provider.calls, 1)
        self.assertEqual(len(self.guard.rows()), 1)


if __name__ == "__main__":
    unittest.main()
