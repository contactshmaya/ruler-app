"""T-154 (rulebook a2) on the engine: put_map keeps a carried-over check mark only on the map it was set on.

A mark (`owner_checked` D-77, `carpenter_checked` D-177) that the last saved version already carried, with the same
value, is removed when the map sent differs from that version in anything but the two marks. A newly set mark (a value
the last version did not carry) is a fresh check of the map sent and is saved. All $0, synthetic photos only.

Run from server/:  .venv/Scripts/python -m unittest tests.test_put_map_marks_t154 -v
"""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_cloud_api import ApiCase  # noqa: E402

OWNER = "2026-12-06T19:42:00.000Z"
CARP = "2026-12-06T19:45:00.000Z"


class TestPutMapMarks(ApiCase):
    def _map(self):
        self.make()
        ph, _ = self.mapped_photo()
        url = f"/api/v1/photos/{ph['photo_id']}/map"
        return url, self.a.get(url).json()["map"]

    def _put(self, url, doc):
        r = self.a.put(url, json={"map": doc})
        self.assertEqual(r.status_code, 200, r.json())
        return self.a.get(url).json()["map"]

    def test_owner_check_on_an_unchanged_map_saves_the_mark(self):
        url, doc = self._map()
        saved = self._put(url, {**copy.deepcopy(doc), "owner_checked": OWNER, "carpenter_checked": CARP})
        self.assertEqual((saved.get("owner_checked"), saved.get("carpenter_checked")), (OWNER, CARP))
        again = self._put(url, copy.deepcopy(saved))                 # the same checked map sent again: kept
        self.assertEqual((again.get("owner_checked"), again.get("carpenter_checked")), (OWNER, CARP))

    def test_a_carried_mark_on_moved_geometry_is_removed(self):
        url, doc = self._map()
        checked = self._put(url, {**copy.deepcopy(doc), "owner_checked": OWNER, "carpenter_checked": CARP})
        moved = copy.deepcopy(checked)
        name = sorted(moved["lines"])[0]
        moved["lines"][name] = [[x, y + 4] for x, y in moved["lines"][name]]   # a drag the old editor kept the marks on
        saved = self._put(url, moved)
        self.assertEqual(saved["lines"][name], moved["lines"][name])           # the edit itself is saved
        self.assertNotIn("owner_checked", saved)
        self.assertNotIn("carpenter_checked", saved)

    def test_a_carried_mark_on_any_other_change_is_removed(self):
        url, doc = self._map()
        checked = self._put(url, {**copy.deepcopy(doc), "owner_checked": OWNER})
        changed = copy.deepcopy(checked)
        changed["fronts"][0]["kind"] = "drawer" if changed["fronts"][0].get("kind") != "drawer" else "door"
        saved = self._put(url, changed)
        self.assertNotIn("owner_checked", saved)

    def test_a_new_mark_with_the_change_is_a_fresh_check_and_is_saved(self):
        url, doc = self._map()
        checked = self._put(url, {**copy.deepcopy(doc), "owner_checked": OWNER})
        moved = copy.deepcopy(checked)
        name = sorted(moved["lines"])[0]
        moved["lines"][name] = [[x, y + 4] for x, y in moved["lines"][name]]
        moved["owner_checked"] = "2026-12-07T10:00:00.000Z"                 # checked again (the check commit's own fix-ups)
        saved = self._put(url, moved)
        self.assertEqual(saved.get("owner_checked"), "2026-12-07T10:00:00.000Z")

    # ---- r4 (Vera): a mark is fresh only if its value was never saved before; else only on the map it was set on ----
    def _moved(self, m, dy):
        m = copy.deepcopy(m)
        name = sorted(m["lines"])[0]
        m["lines"][name] = [[x, y + dy] for x, y in m["lines"][name]]
        return m

    def test_r4_dropped_mark_resent_on_the_next_save_is_refused(self):
        url, doc = self._map()
        checked = self._put(url, {**copy.deepcopy(doc), "owner_checked": OWNER})
        first = self._put(url, self._moved(checked, 4))                 # dropped here (r1 already)
        self.assertNotIn("owner_checked", first)
        again = self._put(url, {**self._moved(checked, 8), "owner_checked": OWNER})   # the stale tab sends it again
        self.assertNotIn("owner_checked", again)

    def test_r4_dropped_mark_resent_after_a_markless_version_is_refused(self):
        url, doc = self._map()
        checked = self._put(url, {**copy.deepcopy(doc), "owner_checked": OWNER})
        plain = copy.deepcopy(checked)
        plain.pop("owner_checked")
        self._put(url, self._moved(plain, 4))                            # an edit saved without the mark
        again = self._put(url, {**self._moved(plain, 6), "owner_checked": OWNER})
        self.assertNotIn("owner_checked", again)

    def test_r4_new_owner_check_after_an_edit_is_saved(self):
        url, doc = self._map()
        checked = self._put(url, {**copy.deepcopy(doc), "owner_checked": OWNER})
        self._put(url, self._moved(checked, 4))
        saved = self._put(url, {**self._moved(checked, 4), "owner_checked": "2026-12-08T09:00:00.000Z"})
        self.assertEqual(saved.get("owner_checked"), "2026-12-08T09:00:00.000Z")

    def test_r4_unchanged_map_keeps_the_mark_also_after_an_unmark_and_redo(self):
        url, doc = self._map()
        checked = self._put(url, {**copy.deepcopy(doc), "owner_checked": OWNER})
        plain = copy.deepcopy(checked)
        plain.pop("owner_checked")
        self._put(url, plain)                                            # undo of the check
        saved = self._put(url, checked)                                  # redo: the same map, the same mark
        self.assertEqual(saved.get("owner_checked"), OWNER)



class SupabasePutMapMarks(TestPutMapMarks):
    """r4: the same tests through the Supabase repo (first_map_marked = one filtered read) + tests/fake_supabase.py."""
    SUPABASE = True

if __name__ == "__main__":
    unittest.main()
