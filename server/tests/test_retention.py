"""T-025 photo retention (D-17; numbers in cloud/retention.py): which jobs the daily run closes and purges, what it
deletes, that a second run does nothing, and the purge script's refusals. $0, synthetic bytes only, through both the
in-memory repo + local disk and the Supabase adapters + fake Supabase.
"""
import os
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import retention  # noqa: E402
from cloud.jobs import photo_path, render_path  # noqa: E402
from cloud.repo import InMemoryRepo, Job, Photo, Project  # noqa: E402
from cloud.spend import InMemorySpendGuard, Limits  # noqa: E402
from cloud.storage import LocalDiskStorage  # noqa: E402
from cloud.training import training_path  # noqa: E402

UTC = timezone.utc
NOW = datetime(2027, 9, 1, 3, 0, tzinfo=UTC)
A, B = str(uuid.UUID(int=1)), str(uuid.UUID(int=2))


class TestNumbers(unittest.TestCase):
    def test_the_two_numbers(self):                       # CTO 2026-12-19: one constants place; the owner may change
        self.assertEqual((retention.PHOTO_RETENTION_DAYS, retention.INACTIVE_CLOSE_MONTHS), (90, 6))

    def test_add_months(self):
        am = retention.add_months
        self.assertEqual(am(datetime(2026, 8, 31, tzinfo=UTC), 6), datetime(2027, 2, 28, tzinfo=UTC))
        self.assertEqual(am(datetime(2027, 8, 31, tzinfo=UTC), 6), datetime(2028, 2, 29, tzinfo=UTC))
        self.assertEqual(am(datetime(2026, 12, 19, 10, tzinfo=UTC), 6), datetime(2027, 6, 19, 10, tzinfo=UTC))
        self.assertEqual(am(datetime(2027, 3, 31, tzinfo=UTC), -6), datetime(2026, 9, 30, tzinfo=UTC))

    def test_delete_date(self):
        c = datetime(2027, 1, 1, tzinfo=UTC)
        self.assertEqual(retention.photos_delete_at(c, False, None), c + timedelta(days=90))
        self.assertIsNone(retention.photos_delete_at(None, False, None))      # open
        self.assertIsNone(retention.photos_delete_at(c, True, None))          # training tick
        self.assertIsNone(retention.photos_delete_at(c, False, c))            # done


class RetentionCase(unittest.TestCase):
    SUPABASE = False

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ruler-retention-test-")
        if self.SUPABASE:
            from cloud.supabase import SupabaseClient, SupabaseRepo, SupabaseStorage
            from tests.fake_supabase import FakeSupabase
            self.fake = FakeSupabase(InMemorySpendGuard(Limits(False, 20, 10.0, 200.0), UTC), lambda: NOW)
            self.client = SupabaseClient("https://fake.supabase.test", self.fake.key, transport=self.fake.transport())
            self.repo, self.storage = SupabaseRepo(self.client), SupabaseStorage(self.client)
        else:
            self.repo, self.storage = InMemoryRepo(), LocalDiskStorage(self.tmp)

    def job(self, owner=A, *, created, closed=None, consent=False, photos=1, activity=None):
        """A job with `photos` photos (work image, one render, a training copy if ticked); `activity` = when its last
        photo was taken (default: when the job was made)."""
        pr = self.repo.add_project(Project(str(uuid.uuid4()), owner, "", consent, created))
        ids = []
        for i in range(photos):
            ph = Photo(str(uuid.uuid4()), owner, pr.id, 1800, 1200, False, str(uuid.uuid4()), activity or created)
            self.repo.add_photo(ph)
            ids.append(ph.id)
            self.storage.put("photos", owner, photo_path(pr.id, ph.id), b"synthetic work image")
            self.storage.put("renders", owner, render_path(pr.id, ph.id, str(uuid.uuid4())), b"synthetic render")
            if consent:
                self.storage.put("training", owner, training_path(pr.id, ph.id), b"synthetic copy")
        if closed:
            self.repo.set_closed(owner, pr.id, closed)
        return pr.id, ids

    def files(self, owner, project):
        out = []
        for b in ("photos", "renders", "training"):
            if self.SUPABASE:
                out += [(b, k) for (bb, k) in self.fake.objects if bb == b and k.startswith(f"{owner}/{project}/")]
            else:
                d = os.path.join(self.tmp, b, owner, project)
                out += [(b, f) for _, _, fs in os.walk(d) for f in fs]
        return out

    def run_once(self, **kw):
        return retention.run(self.repo, self.storage, NOW, **kw)


class TestPurge(RetentionCase):
    def test_picks_only_closed_over_90_days_without_the_tick(self):
        due, _ = self.job(created=NOW - timedelta(days=200), closed=NOW - timedelta(days=90))       # exactly 90 days
        due_b, _ = self.job(B, created=NOW - timedelta(days=300), closed=NOW - timedelta(days=150))  # another user
        young, _ = self.job(created=NOW - timedelta(days=100), closed=NOW - timedelta(days=89))
        ticked, _ = self.job(created=NOW - timedelta(days=200), closed=NOW - timedelta(days=120), consent=True)
        open_, _ = self.job(created=NOW - timedelta(days=150))                                      # open, < 6 months
        rep = self.run_once()
        self.assertEqual(sorted(rep.purged), sorted([due, due_b]))
        self.assertEqual((rep.objects, rep.failed, rep.auto_closed), (4, [], []))
        self.assertEqual(self.files(A, due), [])
        self.assertEqual(self.files(B, due_b), [])
        self.assertEqual(len(self.files(A, young)), 2)
        self.assertEqual(len(self.files(A, ticked)), 3)                       # photo, render and training copy kept
        self.assertEqual(len(self.files(A, open_)), 2)
        # the job, its photo rows (sizes) and its mark stay; the others are not marked
        pr = self.repo.get_project(A, due)
        self.assertEqual((pr.photos_purged_at, len(self.repo.list_photos(A, due))), (NOW, 1))
        self.assertIsNone(self.repo.get_project(A, young).photos_purged_at)
        self.assertIsNone(self.repo.get_project(A, ticked).photos_purged_at)

    def test_idempotent(self):
        self.job(created=NOW - timedelta(days=400), closed=NOW - timedelta(days=100), photos=3)
        self.job(created=NOW - timedelta(days=400), activity=NOW - timedelta(days=380))   # inactive: closed, purged
        first = self.run_once()
        self.assertEqual((len(first.purged), len(first.auto_closed), first.objects), (2, 1, 8))
        again = self.run_once()
        self.assertEqual((again.purged, again.auto_closed, again.objects, again.failed), ([], [], 0, []))

    def test_dry_run_changes_nothing(self):
        due, _ = self.job(created=NOW - timedelta(days=200), closed=NOW - timedelta(days=100))
        idle, _ = self.job(created=NOW - timedelta(days=400))
        rep = self.run_once(dry_run=True)
        # QA L1: the idle job would be closed (created + 6 months ≈ 218 days ago) AND purged in the same real run
        self.assertEqual((rep.purged, rep.auto_closed, rep.objects), ([due, idle], [idle], 0))
        self.assertEqual(len(self.files(A, due)), 2)
        self.assertEqual(len(self.files(A, idle)), 2)
        self.assertIsNone(self.repo.get_project(A, due).photos_purged_at)
        self.assertIsNone(self.repo.get_project(A, idle).closed_at)

    def test_dry_run_lists_exactly_what_the_real_run_does(self):              # QA L1
        self.job(created=NOW - timedelta(days=200), closed=NOW - timedelta(days=100))          # purged
        self.job(created=NOW - timedelta(days=400), activity=NOW - timedelta(days=300))       # closed + purged
        self.job(created=NOW - timedelta(days=400), activity=NOW - timedelta(days=200))       # closed, 90 days not yet
        self.job(created=NOW - timedelta(days=500), activity=NOW - timedelta(days=400), consent=True)  # closed, kept
        self.job(created=NOW - timedelta(days=400), activity=NOW - timedelta(days=20))        # open, kept
        dry = self.run_once(dry_run=True)
        real = self.run_once()
        self.assertEqual((sorted(dry.auto_closed), sorted(dry.purged)), (sorted(real.auto_closed), sorted(real.purged)))
        self.assertEqual((len(real.auto_closed), len(real.purged)), (3, 2))

    def test_a_failed_delete_is_left_for_the_next_run(self):
        due, _ = self.job(created=NOW - timedelta(days=200), closed=NOW - timedelta(days=100))
        real = self.storage.delete_prefix
        def broken(*a, **k):
            raise OSError("storage down")
        self.storage.delete_prefix = broken
        with self.assertLogs("ruler.engine.retention", "ERROR") as logs:
            rep = self.run_once()
        self.assertEqual((rep.purged, rep.failed), ([], [due]))
        self.assertIsNone(self.repo.get_project(A, due).photos_purged_at)
        self.assertNotIn("storage down", "\n".join(logs.output))              # error type only
        self.storage.delete_prefix = real
        self.assertEqual(self.run_once().purged, [due])

    def test_logs_ids_and_counts_only(self):
        self.repo.add_project(Project(str(uuid.uuid4()), A, "Mrs Cohen's kitchen, 5 Herzl St", False,
                                      NOW - timedelta(days=400)))
        with self.assertLogs("ruler.engine.retention", "INFO") as logs:
            self.run_once()
        text = "\n".join(logs.output)
        self.assertNotIn("Cohen", text)
        self.assertNotIn("Herzl", text)


class TestRaceWithNewWork(RetentionCase):
    """QA M1: new work opens a job again at any moment, also in the middle of its purge. No new file may go, and an
    open job is never marked purged (else its next close would never purge again)."""

    def new_photo(self, pid):
        ph = Photo(str(uuid.uuid4()), A, pid, 1800, 1200, False, str(uuid.uuid4()), NOW)
        self.storage.put("photos", A, photo_path(pid, ph.id), b"synthetic new work image")
        self.repo.add_photo(ph)
        return ph.id

    def test_opened_again_while_its_files_go(self):
        due, (old,) = self.job(created=NOW - timedelta(days=200), closed=NOW - timedelta(days=100))
        real = self.storage.delete_prefix
        new = []
        def reopen_midway(bucket, owner, prefix):
            if not new:                               # the carpenter adds a photo while the purge is on this job
                self.repo.set_closed(A, due, None)
                new.append(self.new_photo(due))
            return real(bucket, owner, prefix)
        self.storage.delete_prefix = reopen_midway
        rep = self.run_once()
        self.storage.delete_prefix = real
        self.assertEqual((rep.purged, rep.skipped), ([], [due]))
        pr = self.repo.get_project(A, due)
        self.assertEqual((pr.closed_at, pr.photos_purged_at), (None, None))     # open and NOT marked
        self.assertEqual(self.files(A, due), [("photos", "work.jpg")] if not self.SUPABASE
                         else [("photos", f"{A}/{photo_path(due, new[0])}")])    # the new photo's file is there
        self.assertIn(new[0], [p.id for p in self.repo.list_photos(A, due)])
        # closed again later: it is a candidate again and the new photo goes 90 days after that close
        self.repo.set_closed(A, due, NOW)
        later = retention.run(self.repo, self.storage, NOW + timedelta(days=90))
        self.assertEqual(later.purged, [due])
        self.assertEqual(self.files(A, due), [])

    def test_opened_again_after_the_list_was_read(self):
        due, _ = self.job(created=NOW - timedelta(days=200), closed=NOW - timedelta(days=100))
        real = self.repo.purge_candidates
        def then_reopen(cutoff):
            out = real(cutoff)
            self.repo.set_closed(A, due, None)                                  # new work before its turn
            return out
        self.repo.purge_candidates = then_reopen
        rep = self.run_once()
        self.assertEqual((rep.purged, rep.skipped, rep.objects), ([], [due], 0))
        self.assertEqual(len(self.files(A, due)), 2)                            # nothing deleted
        self.assertIsNone(self.repo.get_project(A, due).photos_purged_at)

    def test_closed_again_with_another_date_is_not_marked_by_the_old_snapshot(self):
        due, _ = self.job(created=NOW - timedelta(days=200), closed=NOW - timedelta(days=100))
        snap = self.repo.get_project(A, due)
        self.repo.set_closed(A, due, NOW - timedelta(days=1))                  # opened and closed again yesterday
        self.assertFalse(self.repo.mark_photos_purged(A, due, NOW, closed_at=snap.closed_at))
        self.assertIsNone(retention.purge_job(self.repo, self.storage, snap, NOW))
        self.assertEqual(len(self.files(A, due)), 2)
        self.assertIsNone(self.repo.get_project(A, due).photos_purged_at)


class SupabaseRaceWithNewWork(TestRaceWithNewWork):
    SUPABASE = True


class TestInactivity(RetentionCase):
    def test_closed_at_is_last_activity_plus_6_months(self):
        last = NOW - timedelta(days=200)
        idle, _ = self.job(created=NOW - timedelta(days=400), activity=last)
        rep = self.run_once()
        self.assertEqual(rep.auto_closed, [idle])
        self.assertEqual(self.repo.get_project(A, idle).closed_at, retention.add_months(last, 6))
        self.assertEqual(rep.purged, [])                       # closed 18 days "ago": its 90 days are still running
        self.assertEqual(len(self.files(A, idle)), 2)

    def test_closed_long_ago_by_inactivity_is_purged_the_same_run(self):
        idle, _ = self.job(created=NOW - timedelta(days=500), activity=NOW - timedelta(days=300))
        rep = self.run_once()
        self.assertEqual((rep.auto_closed, rep.purged), ([idle], [idle]))
        self.assertEqual(self.files(A, idle), [])

    def test_recent_activity_keeps_an_old_job_open(self):
        recent, _ = self.job(created=NOW - timedelta(days=400), activity=NOW - timedelta(days=30))
        empty, _ = self.job(created=NOW - timedelta(days=100), photos=0)
        rep = self.run_once()
        self.assertEqual(rep.auto_closed, [])
        self.assertIsNone(self.repo.get_project(A, recent).closed_at)
        self.assertIsNone(self.repo.get_project(A, empty).closed_at)

    def test_activity_counts_maps_and_jobs(self):
        pid, (ph,) = self.job(created=NOW - timedelta(days=400), activity=NOW - timedelta(days=390))
        if self.SUPABASE:      # a map saved / a job run recently (the fake stores the times the engine sends)
            self.fake.tables["jobs"].append({"id": str(uuid.uuid4()), "user_id": A, "kind": "render",
                                             "request_id": str(uuid.uuid4()), "fingerprint": "f", "photo_id": ph,
                                             "params": {}, "status": "done", "attempts": 1, "result": None,
                                             "error": None, "ledger_id": None,
                                             "created_at": (NOW - timedelta(days=20)).isoformat(),
                                             "started_at": None, "finished_at": None})
        else:
            self.repo.add_job_or_existing(Job(str(uuid.uuid4()), A, "render", str(uuid.uuid4()), "f", ph, {},
                                              created_at=NOW - timedelta(days=20)))
        self.assertEqual(self.repo.last_activity(A, pid), NOW - timedelta(days=20))
        self.assertEqual(self.run_once().auto_closed, [])
        self.assertIsNone(self.repo.last_activity(B, pid))                     # another user's job: nothing

    def test_a_job_closed_by_the_carpenter_keeps_its_date(self):
        closed = NOW - timedelta(days=10)
        pid, _ = self.job(created=NOW - timedelta(days=400), closed=closed)
        self.assertEqual(self.run_once().auto_closed, [])
        self.assertEqual(self.repo.get_project(A, pid).closed_at, closed)


class SupabasePurge(TestPurge):
    SUPABASE = True

    def test_every_user_query_is_engine_only_and_filtered(self):
        self.job(created=NOW - timedelta(days=200), closed=NOW - timedelta(days=100))
        self.run_once()
        reads = [q for (m, p, q) in self.fake.requests if m == "GET" and p == "/rest/v1/projects" and "user_id" not in q]
        self.assertEqual(len(reads), 2)                                 # the two engine-only scans, nothing else
        idle = next(q for q in reads if q.get("closed_at") == "is.null")
        self.assertTrue(idle["created_at"].startswith("lt."))
        purge = next(q for q in reads if "photos_purged_at" in q)
        self.assertEqual((purge["training_consent"], purge["photos_purged_at"]), ("eq.false", "is.null"))
        self.assertTrue(purge["closed_at"].startswith("lte."))
        writes = [q for (m, p, q) in self.fake.requests if m == "PATCH" and p == "/rest/v1/projects"]
        self.assertTrue(writes and all("user_id" in q and "id" in q for q in writes))


class SupabaseInactivity(TestInactivity):
    SUPABASE = True


class TestMigrationText(unittest.TestCase):
    """supabase/migrations/20261219000001_photo_retention.sql, read from the file (applied to dev only after QA)."""

    @classmethod
    def setUpClass(cls):
        import re
        p = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "supabase",
                         "migrations", "20261219000001_photo_retention.sql")
        with open(p, encoding="utf-8") as f:
            text = f.read()
        cls.norm = " ".join(re.sub(r"--[^\n]*", "", text).split()).lower()

    def test_one_nullable_column_and_indexes_only(self):
        n = self.norm
        self.assertIn("alter table public.projects add column if not exists photos_purged_at timestamptz;", n)
        self.assertIn("create index if not exists projects_purge_idx on public.projects (closed_at) where closed_at is not "
                      "null and photos_purged_at is null and training_consent = false;", n)
        self.assertIn("create index if not exists projects_open_idx on public.projects (created_at) where closed_at is null;", n)
        for bad in ("not null default", "create policy", "grant ", "revoke ", "drop ", "delete ", "update ", "truncate",
                    "extension", "cron", "disable row level security", "security definer"):
            self.assertNotIn(bad, n, bad)


class TestScript(unittest.TestCase):
    ENV = {"RULER_ENV": "development", "AUTH_MODE": "supabase", "DATA_MODE": "supabase", "STORAGE_MODE": "supabase", "SPEND_MODE": "memory",
           "SUPABASE_URL": "https://fake.supabase.test", "SUPABASE_SECRET_KEY": "sb_secret_test_only"}

    @classmethod
    def setUpClass(cls):
        import importlib.util
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        spec = importlib.util.spec_from_file_location("retention_purge", os.path.join(here, "scripts", "retention_purge.py"))
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    def run_script(self, env, argv=(), fake=None):
        lines = []
        code = self.mod.main(list(argv), env, transport=fake.transport() if fake else None, now=NOW, out=lines.append)
        return code, "\n".join(lines)

    def test_refuses_local_modes(self):
        code, text = self.run_script({**self.ENV, "DATA_MODE": "memory"})
        self.assertEqual(code, 2)
        self.assertIn("DATA_MODE", text)

    def test_runs_and_prints_ids_and_counts_only(self):
        from tests.fake_supabase import FakeSupabase
        fake = FakeSupabase(InMemorySpendGuard(Limits(False, 20, 10.0, 200.0), UTC), lambda: NOW)
        pid = str(uuid.uuid4())
        fake.tables["projects"].append({"id": pid, "user_id": A, "title": "Mrs Cohen", "training_consent": False,
                                        "created_at": (NOW - timedelta(days=300)).isoformat(), "job_number": 1,
                                        "closed_at": (NOW - timedelta(days=95)).isoformat(), "photos_purged_at": None})
        ph = str(uuid.uuid4())                              # the purge deletes the files of the job's photo rows
        fake.tables["photos"].append({"id": ph, "user_id": A, "project_id": pid, "width": 1800, "height": 1200,
                                      "small_override": False, "request_id": str(uuid.uuid4()),
                                      "created_at": (NOW - timedelta(days=200)).isoformat()})
        fake.objects[("photos", f"{A}/{pid}/{ph}/work.jpg")] = b"synthetic"
        code, text = self.run_script(self.ENV, ["--dry-run"], fake)
        self.assertEqual(code, 0, text)
        self.assertIn("dry run", text)
        self.assertEqual(len(fake.objects), 1)
        code, text = self.run_script(self.ENV, [], fake)
        self.assertEqual(code, 0, text)
        self.assertIn(f"purged: {pid}", text)
        self.assertIn("1 objects deleted", text)
        self.assertEqual(fake.objects, {})
        for secret in ("sb_secret_test_only", "Cohen"):
            self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()
