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


if __name__ == "__main__":
    unittest.main()
