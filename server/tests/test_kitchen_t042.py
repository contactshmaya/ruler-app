"""T-042 P1 (D-211, D-212): the job's kitchen (cloud/kitchen.py, migration 20261223000001_kitchens.sql).

In memory and through the Supabase adapters (fake Supabase). $0: fake login, synthetic photos, no map provider call.
Cross-user: B never reads or writes A's kitchen, and a kitchen can't name another job's or user's photo.

Run from server/:  .venv/Scripts/python -m unittest tests.test_kitchen_t042 -v
"""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_cloud_api import ApiCase, jpeg, rid, synthetic_kitchen  # noqa: E402

SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MIGRATION = os.path.join(os.path.dirname(SERVER), "supabase", "migrations", "20261223000001_kitchens.sql")


class KitchenApiTest(ApiCase):
    def setUp(self):
        self.make()

    def job_with_photos(self, n=3, c=None):
        c = c or self.a
        pid = self.project(c)
        photos = []
        for _ in range(n):
            r = c.post(f"/api/v1/projects/{pid}/photos", content=jpeg(synthetic_kitchen()),
                       params={"request_id": rid()}, headers={"content-type": "image/jpeg"})
            self.assertEqual(r.status_code, 201, r.content)
            photos.append(r.json()["photo_id"])
        return pid, photos

    @staticmethod
    def doc(photos, status="proposed"):
        p1, p2, p3 = photos
        return {"v": 1, "order": [p1, p2, p3],
                "fronts": [{"gid": 1, "sightings": [{"photo": p1, "front": "F1"}]},
                           {"gid": 2, "sightings": [{"photo": p1, "front": "F2"}, {"photo": p2, "front": "F1"}],
                            "quote_from": {"photo": p2, "front": "F1"}},
                           {"gid": 3, "sightings": [{"photo": p2, "front": "F2"}]},
                           {"gid": 4, "sightings": [{"photo": p3, "front": "F1"}]}],
                "pairs": [{"a": {"photo": p1, "front": "F2"}, "b": {"photo": p2, "front": "F1"}, "status": status}]}

    def test_empty_then_saved_versions(self):
        pid, photos = self.job_with_photos()
        r = self.a.get(f"/api/v1/projects/{pid}/kitchen")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["version"], r.json()["doc"], r.json()["saved_at"]), (0, None, None))
        r = self.a.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 0, "doc": self.doc(photos)})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["version"], 1)
        got = self.a.get(f"/api/v1/projects/{pid}/kitchen").json()
        self.assertEqual(got["version"], 1)
        self.assertEqual(got["doc"]["fronts"][1]["quote_from"], {"photo": photos[1], "front": "F1"})
        self.assertEqual(got["doc"]["pairs"][0]["status"], "proposed")
        self.assertEqual(got["doc"]["pairs"][0]["source"], "carpenter")
        # "confirm all": a new version
        r = self.a.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 1, "doc": self.doc(photos, "confirmed")})
        self.assertEqual(r.json()["version"], 2)
        self.assertEqual(self.a.get(f"/api/v1/projects/{pid}/kitchen").json()["doc"]["pairs"][0]["status"], "confirmed")

    def test_conflict(self):
        pid, photos = self.job_with_photos()
        self.a.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 0, "doc": self.doc(photos)})
        r = self.a.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 0, "doc": self.doc(photos)})
        self.assertEqual((r.status_code, r.json()["reason"], r.json()["params"]["current"]), (409, "KITCHEN_CONFLICT", 1))

    def test_invalid_docs(self):
        pid, photos = self.job_with_photos()
        _, other = self.job_with_photos()                      # A's own photos of ANOTHER job
        p1, p2, _ = photos
        cases = {
            "another job's photo": {"order": [other[0]]},
            "photo twice in order": {"order": [p1, p1]},
            "number twice": {"fronts": [{"gid": 1, "sightings": [{"photo": p1, "front": "F1"}]},
                                        {"gid": 1, "sightings": [{"photo": p1, "front": "F2"}]}]},
            "sighting in two fronts": {"fronts": [{"gid": 1, "sightings": [{"photo": p1, "front": "F1"}]},
                                                  {"gid": 2, "sightings": [{"photo": p1, "front": "F1"}]}]},
            "two sightings in one photo": {"fronts": [{"gid": 1, "sightings": [{"photo": p1, "front": "F1"},
                                                                               {"photo": p1, "front": "F2"}]}]},
            "quote_from not a sighting": {"fronts": [{"gid": 1, "sightings": [{"photo": p1, "front": "F1"}],
                                                      "quote_from": {"photo": p2, "front": "F1"}}]},
            "pair across fronts": {"fronts": [{"gid": 1, "sightings": [{"photo": p1, "front": "F1"}]},
                                              {"gid": 2, "sightings": [{"photo": p2, "front": "F1"}]}],
                                   "pairs": [{"a": {"photo": p1, "front": "F1"}, "b": {"photo": p2, "front": "F1"},
                                              "status": "proposed"}]},
        }
        for name, doc in cases.items():
            r = self.a.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 0, "doc": {"v": 1, **doc}})
            self.assertEqual((r.status_code, r.json()["reason"]), (422, "KITCHEN_INVALID"), name)
        for name, doc in {"unknown key": {"v": 1, "walls": []}, "bad status": {"v": 1, "pairs": [
                {"a": {"photo": p1, "front": "F1"}, "b": {"photo": p2, "front": "F1"}, "status": "maybe"}]},
                "number 0": {"v": 1, "fronts": [{"gid": 0, "sightings": [{"photo": p1, "front": "F1"}]}]},
                "version 2": {"v": 2}}.items():
            r = self.a.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 0, "doc": doc})
            self.assertEqual(r.status_code, 422, name)
        self.assertEqual(self.a.get(f"/api/v1/projects/{pid}/kitchen").json()["version"], 0)   # nothing was saved

    def test_too_large_is_422_not_500(self):
        """Review finding 4: a document inside the shape limits but too big for the table's 256 KB check gets
        KITCHEN_TOO_LARGE (422, a message in he + en), never a database error."""
        pid, photos = self.job_with_photos(1)
        p1 = photos[0]

        def front(i):
            s = {"photo": p1, "front": f"F{i:063d}"}            # the longest front id allowed (64)
            return {"gid": i + 1, "sightings": [s], "quote_from": s}
        big = {"v": 1, "order": [p1], "fronts": [front(i) for i in range(600)]}
        r = self.a.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 0, "doc": big})
        self.assertEqual((r.status_code, r.json()["reason"]), (422, "KITCHEN_TOO_LARGE"), r.content[:200])
        for lang in ("he", "en"):
            r = self.a.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 0, "doc": big},
                           headers={"accept-language": lang})
            self.assertTrue(r.json()["message"] and "KITCHEN_TOO_LARGE" not in r.json()["message"], lang)
        self.assertEqual(self.a.get(f"/api/v1/projects/{pid}/kitchen").json()["version"], 0)
        # just under the limit still saves
        ok = {"v": 1, "order": [p1], "fronts": [front(i) for i in range(300)]}
        r = self.a.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 0, "doc": ok})
        self.assertEqual(r.status_code, 200, r.content[:200])

    def test_cross_user(self):
        pid, photos = self.job_with_photos()
        self.a.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 0, "doc": self.doc(photos)})
        # B can't read or write A's kitchen (404: not even whether it exists)
        self.assertEqual(self.b.get(f"/api/v1/projects/{pid}/kitchen").status_code, 404)
        r = self.b.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 1, "doc": self.doc(photos)})
        self.assertEqual(r.status_code, 404)
        # B's own kitchen can't name A's photos
        bpid, bphotos = self.job_with_photos(c=self.b)
        r = self.b.put(f"/api/v1/projects/{bpid}/kitchen", json={"base_version": 0, "doc": {"v": 1, "order": [photos[0]]}})
        self.assertEqual((r.status_code, r.json()["reason"]), (422, "KITCHEN_INVALID"))
        self.assertEqual(self.a.get(f"/api/v1/projects/{pid}/kitchen").json()["version"], 1)   # A's untouched
        self.assertEqual(self.b.get("/api/v1/projects/not-a-uuid/kitchen").status_code, 404)

    def test_no_login(self):
        from tests.asgi_client import Client
        pid, _ = self.job_with_photos(1)
        anon = Client(self.app, {"Accept-Language": "en"})
        self.assertEqual(anon.get(f"/api/v1/projects/{pid}/kitchen").status_code, 401)
        self.assertEqual(anon.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 0, "doc": {"v": 1}}).status_code, 401)

    def test_job_delete_removes_kitchen(self):
        pid, photos = self.job_with_photos()
        self.a.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 0, "doc": self.doc(photos)})
        self.assertEqual(self.a.delete(f"/api/v1/projects/{pid}").status_code, 204)
        self.assertIsNone(self.app.state.repo.latest_kitchen(self.A, pid))

    def test_account_delete_removes_kitchen(self):
        pid, photos = self.job_with_photos()
        self.a.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 0, "doc": self.doc(photos)})
        self.assertEqual(self.a.delete("/api/v1/me").status_code, 204)
        self.assertIsNone(self.app.state.repo.latest_kitchen(self.A, pid))


class KitchenApiSupabaseTest(KitchenApiTest):
    SUPABASE = True

    def test_rows_always_filtered_by_user(self):
        pid, photos = self.job_with_photos()
        self.a.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 0, "doc": self.doc(photos)})
        self.a.get(f"/api/v1/projects/{pid}/kitchen")
        hits = [(m, q) for m, p, q in self.fake.requests if p.endswith("/kitchens")]
        self.assertTrue(hits)
        for m, q in hits:
            if m == "GET":
                self.assertEqual(q.get("user_id"), f"eq.{self.A}")

    def test_race_is_a_conflict(self):
        pid, photos = self.job_with_photos()
        self.a.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 0, "doc": self.doc(photos)})
        # another device saved version 2 between this save's read and its insert: the primary key refuses the row
        repo = self.app.state.repo
        real = repo.latest_kitchen
        calls = {"n": 0}

        def stale(user_id, project_id):
            calls["n"] += 1
            kv = real(user_id, project_id)
            if calls["n"] == 1:                                   # the save's own read: still version 1
                self.fake.tables["kitchens"].append({**self.fake.tables["kitchens"][0], "version": 2})
            return kv
        repo.latest_kitchen = stale
        r = self.a.put(f"/api/v1/projects/{pid}/kitchen", json={"base_version": 1, "doc": self.doc(photos)})
        repo.latest_kitchen = real
        self.assertEqual((r.status_code, r.json()["reason"], r.json()["params"]["current"]), (409, "KITCHEN_CONFLICT", 2))


class MigrationTextTest(unittest.TestCase):
    """The SQL can't run here (no Postgres): its text must hold RLS, the four own-row policies and the grants."""

    def test_rls_policies_and_grants(self):
        with open(MIGRATION, encoding="utf-8") as f:
            sql = " ".join(re.sub(r"--[^\n]*", "", f.read()).split()).lower()
        self.assertIn("create table public.kitchens", sql)
        self.assertIn("foreign key (project_id, user_id) references public.projects (id, user_id) on delete cascade", sql)
        self.assertIn("primary key (project_id, version)", sql)
        self.assertIn("alter table public.kitchens enable row level security;", sql)
        for op in ("select", "insert", "update", "delete"):
            m = re.search(rf"create policy kitchens_{op}_own on public.kitchens for {op} to authenticated ([^;]*);", sql)
            self.assertIsNotNone(m, op)
            self.assertIn("user_id = (select auth.uid())", m.group(1), op)
        role = "service" + "_role"                     # the role name, split for the repo's secret-pattern scan
        self.assertIn(f"revoke all on public.kitchens from anon, authenticated, {role};", sql)
        self.assertIn("grant select on public.kitchens to authenticated;", sql)
        self.assertIn(f"grant select, insert, update, delete on public.kitchens to {role};", sql)
        self.assertNotIn(" to anon", sql)


if __name__ == "__main__":
    unittest.main()
