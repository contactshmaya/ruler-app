"""T-035 (T-034 follow-up 6): a retried or parallel photo delete never counts the job's D-151 map tries twice.

Repro of the old code (T-033: add the tries with one call, delete the photo row with a second call):
  - the row delete fails after the add → the delete sent again adds the tries a second time;
  - two deletes of the same photo at once → both add.
Now the row delete and the add are one step (repo.delete_photo_keep_tries; Supabase: one SQL function, migration
20261221000002) that adds only when it deleted the row. Each test runs in memory and through the Supabase adapters.
All $0, synthetic images, fake login.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud.supabase import SupabaseError  # noqa: E402
from tests.test_ops_t033 import OpsCase  # noqa: E402


class TestDeleteCountsTriesOnce(OpsCase):
    def _job_with_one_try(self):
        """A job whose photo carries one D-151 cap try (its accepted automatic map)."""
        self.make(caps=(5, 10.0, 200.0), est=0.5)
        pid = self.project()
        x = self.upload(pid)
        self.assertEqual(self.auto_map(x).status_code, 202)
        self.drain()
        return pid, x

    def counter(self, pid):
        return self.app.state.repo.get_project(self.A, pid).map_tries_deleted

    def _fail_row_delete_once(self):
        """The photo-row step fails once before it changes anything (old code: `delete_photo` after the add; new code:
        the one-step `delete_photo_keep_tries`, which then did nothing)."""
        repo = self.app.state.repo
        name = "delete_photo_keep_tries" if hasattr(repo, "delete_photo_keep_tries") else "delete_photo"
        real, state = getattr(repo, name), {"failed": False}

        def flaky(*a, **kw):
            if not state["failed"] and not kw.get("check"):     # the real step, not the T-035 check before files
                state["failed"] = True
                raise SupabaseError(500, None, "database error")       # → 500 SERVER_ERROR to the app
            return real(*a, **kw)
        setattr(repo, name, flaky)
        return state

    def test_retry_after_failed_row_delete_counts_once(self):
        """Repro: the first delete fails at the photo row (500); sending it again must leave the counter at 1.
        Old code: 2 (the add of the failed attempt stayed, the retry added again)."""
        pid, x = self._job_with_one_try()
        state = self._fail_row_delete_once()
        self.assertEqual(self.a.delete(f"/api/v1/photos/{x}").status_code, 500)
        self.assertTrue(state["failed"])
        self.assertEqual(self.a.delete(f"/api/v1/photos/{x}").status_code, 204)
        self.assertEqual(self.a.get(f"/api/v1/photos/{x}").status_code, 404)
        self.assertEqual(self.counter(pid), 1)                                   # old code: 2

    def test_parallel_deletes_count_once(self):
        """Repro: two deletes of the same photo both read its tries before either deletes it. Old code: both add (2)."""
        pid, x = self._job_with_one_try()
        repo, inner, raced = self.app.state.repo, [], []
        real = repo.auto_map_jobs

        def read_then_race(user_id, photo_id):
            jobs = real(user_id, photo_id)
            if not raced:                                # the first delete has read the tries: the second one runs now
                raced.append(True)
                inner.append(self.a.delete(f"/api/v1/photos/{x}").status_code)
            return jobs
        repo.auto_map_jobs = read_then_race
        self.assertEqual(self.a.delete(f"/api/v1/photos/{x}").status_code, 204)
        self.assertEqual(inner, [204])
        self.assertEqual(self.a.get(f"/api/v1/photos/{x}").status_code, 404)
        self.assertEqual(self.counter(pid), 1)                                   # old code: 2

    def test_repo_step_adds_only_when_it_deleted_the_row(self):
        pid, x = self._job_with_one_try()
        repo = self.app.state.repo
        if not hasattr(repo, "delete_photo_keep_tries"):
            self.fail("repo has no one-step photo delete (old code)")
        self.assertFalse(repo.delete_photo_keep_tries(self.B, x, 3))             # another user's photo: nothing
        self.assertEqual(self.counter(pid), 0)
        self.assertIsNotNone(repo.get_photo(self.A, x))
        self.assertTrue(repo.delete_photo_keep_tries(self.A, x, 3))
        self.assertFalse(repo.delete_photo_keep_tries(self.A, x, 3))             # again: row gone, nothing added
        self.assertEqual(self.counter(pid), 3)
        self.assertIsNone(repo.get_photo(self.A, x))
        self.assertEqual(repo.auto_map_jobs(self.A, x), [])                     # its jobs went with it
        with self.assertRaises(ValueError):
            repo.delete_photo_keep_tries(self.A, x, -1)

    def test_photo_without_tries_still_deleted(self):
        self.make()
        pid = self.project()
        x = self.upload(pid)
        self.assertEqual(self.a.delete(f"/api/v1/photos/{x}").status_code, 204)
        self.assertEqual(self.a.get(f"/api/v1/photos/{x}").status_code, 404)
        self.assertEqual(self.counter(pid), 0)


class SupabaseDeleteCountsTriesOnce(TestDeleteCountsTriesOnce):
    SUPABASE = True

    def test_answer_lost_after_commit_counts_once(self):
        """The function ran (row gone, tries added) but its answer was lost (500 to the app): the retry finds no photo
        (404) and adds nothing."""
        pid, x = self._job_with_one_try()
        self.fake.lose_answer_rpc.add("engine_delete_photo_keep_tries")
        self.assertEqual(self.a.delete(f"/api/v1/photos/{x}").status_code, 503)
        self.assertEqual(self.a.delete(f"/api/v1/photos/{x}").status_code, 404)
        self.assertEqual(self.counter(pid), 1)

    def test_function_missing_fails_closed(self):
        """Migration 20261221000002 not applied: the photo delete is refused, the photo row stays."""
        pid, x = self._job_with_one_try()
        self.fake.missing_rpc.add("engine_delete_photo_keep_tries")
        self.assertEqual(self.a.delete(f"/api/v1/photos/{x}").status_code, 500)
        self.assertEqual(self.a.get(f"/api/v1/photos/{x}").status_code, 200)
        self.assertEqual(self.counter(pid), 0)

    def test_function_missing_deletes_no_file_either(self):
        """QA F1: migration 20261221000002 not applied: 500, the row AND every file of the photo stay (the check runs
        before any file is deleted); once the function is there, the same delete goes through."""
        pid, x = self._job_with_one_try()
        before = sorted(k for k in self.fake.objects)
        self.assertTrue([k for (b, k) in before if b == "photos" and x in k])
        self.fake.missing_rpc.add("engine_delete_photo_keep_tries")
        self.assertEqual(self.a.delete(f"/api/v1/photos/{x}").status_code, 500)
        self.assertEqual(sorted(k for k in self.fake.objects), before)                 # no object deleted
        self.assertEqual(self.a.get(f"/api/v1/photos/{x}").status_code, 200)
        self.assertEqual(self.a.get(f"/api/v1/photos/{x}/image").status_code, 200)
        self.assertEqual(self.counter(pid), 0)
        self.assertFalse([1 for (m, path, q) in self.fake.requests if m == "DELETE" and path.startswith("/storage/")])
        self.fake.missing_rpc.discard("engine_delete_photo_keep_tries")
        self.assertEqual(self.a.delete(f"/api/v1/photos/{x}").status_code, 204)
        self.assertFalse([k for (b, k) in self.fake.objects if x in k])
        self.assertEqual(self.counter(pid), 1)

    def test_database_down_at_check_deletes_nothing(self):
        pid, x = self._job_with_one_try()
        before = sorted(k for k in self.fake.objects)
        self.fake.fail_rpc.add("engine_delete_photo_keep_tries")
        self.assertEqual(self.a.delete(f"/api/v1/photos/{x}").status_code, 503)
        self.assertEqual(sorted(k for k in self.fake.objects), before)
        self.assertEqual(self.counter(pid), 0)


if __name__ == "__main__":
    unittest.main()
