"""T-042 P1b (D-211, CTO): once a job has a kitchen, the drawing, its PDFs and their routes name each front by its
kitchen-wide number with the photo's own code small beside it ("7 · B2"); a job without one stays exactly as before.

Synthetic kitchen only, $0 (fake login, fake map provider, no outside call).
Run from server/:  .venv/Scripts/python -m unittest tests.test_kitchen_numbers_t042b -v
"""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cloud import kitchen  # noqa: E402
from cloud.elevation import analyse_map, elevation_json  # noqa: E402
from cloud.elevation_pdf import TXT, visual  # noqa: E402
from tests.test_cloud_api import ApiCase, jpeg, rid, synthetic_kitchen  # noqa: E402
from tests.test_elevation_pdf import (EXPECTED_LABELS, FONT, TestLayout, kitchen_map, opened_map,  # noqa: E402
                                      pdf_strings, tx)

# the photo's codes of the synthetic kitchen: F1..F4 the wall row W1..W4, F5..F8 the base row (two drawers stacked)
NUMBERS = {"F1": 7, "F2": 8, "F3": 9, "F4": 3, "F5": 10, "F6": 11, "F7": 12, "F8": 13}


def codes_of(m, w, h):
    return {f["id"]: f["label"] for wall in elevation_json(m, w, h)["walls"] for f in wall["fronts"]}


class TestPhotoNumbers(unittest.TestCase):
    def doc(self, order):
        return {"v": 1, "order": order,
                "fronts": [{"gid": 1, "sightings": [{"photo": "p1", "front": "F1"}]},
                           {"gid": 2, "sightings": [{"photo": "p1", "front": "F2"}, {"photo": "p2", "front": "F1"}]},
                           {"gid": 3, "sightings": [{"photo": "p2", "front": "F2"}]}],
                "pairs": []}

    def test_numbers_of_one_photo(self):
        d = self.doc(["p1", "p2"])
        self.assertEqual(kitchen.photo_numbers(d, "p1"), {"F1": 1, "F2": 2})
        self.assertEqual(kitchen.photo_numbers(d, "p2"), {"F1": 2, "F2": 3})   # a linked front: one number in both

    def test_no_kitchen_no_numbers(self):
        self.assertIsNone(kitchen.photo_numbers(None, "p1"))
        self.assertIsNone(kitchen.photo_numbers(self.doc(["p1"]), "p1"))        # one photo: not a kitchen
        self.assertIsNone(kitchen.photo_numbers(self.doc(["p1", "p2"]), "p9"))  # a photo with no front in it
        self.assertEqual(kitchen.MIN_KITCHEN_PHOTOS, 2)


class TestKitchenNumbersPdf(TestLayout):
    """Inside the layout rules of the drawing (zones apart, every text in its zone), he and en, both sheets."""

    def render_k(self, lang, numbers=NUMBERS, scale=None, m=None):
        m = m or self.m
        A = analyse_map(m, self.w, self.h)
        lay = {}
        from cloud.elevation_pdf import render_pdf
        _, texts = render_pdf(A, m["fronts"], lang, title="Synthetic", date_text="18.12.2026",
                              font_path=FONT if lang == "he" else None, scale=scale, layout=lay, numbers=numbers)
        return texts, lay

    def test_each_front_by_its_number_with_its_code_beside(self):
        codes = codes_of(self.m, self.w, self.h)
        for lang in ("en", "he"):
            for scale in (None, {"front_id": "F1", "width_mm": 600}):
                texts, lay = self.render_k(lang, scale=scale)
                self.check(lay, (lang, bool(scale)))
                drawing = [b[2] for b in lay["boxes"] if b[0] == "drawing"]
                for fid, n in NUMBERS.items():
                    i = drawing.index(str(n))
                    self.assertEqual(drawing[i + 1], f"· {codes[fid]}", (lang, fid))   # the code small, right after
                # no front is named by its code alone any more
                self.assertFalse([t for t in drawing if re.fullmatch(r"[BWTPG]\d+", t)], lang)

    def test_code_is_smaller_than_the_number(self):
        _, lay = self.render_k("en")
        boxes = [b for b in lay["boxes"] if b[0] == "drawing"]
        for i, (_, box, s) in enumerate(boxes):
            if s == "7":
                small = boxes[i + 1][1]
                self.assertLess(small[3] - small[1], box[3] - box[1])
                self.assertGreater(small[0], box[0])                    # beside it, after the number (left to right)
                break
        else:
            self.fail("number 7 not drawn")

    def test_measured_front_and_warnings_by_number(self):
        m, w, h = opened_map()
        self.w, self.h = w, h
        codes = codes_of(m, w, h)
        for f in m["fronts"]:
            if f["id"] in ("F1", "F5"):
                f["opening_src"] = "guess"                              # with F4: three still guessed
        for lang in ("en", "he"):
            texts, lay = self.render_k(lang, scale={"front_id": "F1", "width_mm": 600}, m=m)
            self.check(lay, lang)
            # the measured front by its number; in Hebrew "7 · W1" stays one left-to-right run (never "W1 · 7")
            name = f"7 · {codes['F1']}"
            self.assertTrue([t for t in texts if f"{name}: 600" in t or f"{name} = " in t or f"{name}:" in t], (lang, texts))
            # the guessed fronts listed in kitchen-number order: 3 (F4), 7 (F1), 10 (F5), as one run in Hebrew too
            want = ", ".join(f"{NUMBERS[k]} · {codes[k]}" for k in ("F4", "F1", "F5"))
            self.assertTrue([t for t in texts if want in t], (lang, want, texts))
            self.assertFalse([t for t in texts if "\u200e" in t], lang)       # the mark is never drawn

    def test_no_numbers_is_exactly_as_before(self):
        """Vera (P1b): pinned to the code BEFORE P1b, not to itself. tests/fixtures/pdf_no_kitchen_0a80b1f.json was made
        by tests/pdf_snapshot.py run on api-v1 0a80b1f: the PDF's drawing operators (font, size and place of every
        text, every line), every text drawn with its zone and box, the zones and the elevation JSON – synthetic kitchen
        and openings maps, he + en, customer copy + ordering sheet. (A font-size change in the no-kitchen path fails it.)
        T-044 (Vera): + 7 cases where the label's width term, height term and 5.5 pt minimum set the size (420×297 pt
        pages), US Letter and inch ordering sheets – a change to any of those terms fails it too.
        A job without a kitchen must draw exactly that. The only addition allowed is the JSON's `gid: null`."""
        import json
        from tests import pdf_snapshot
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "pdf_no_kitchen_0a80b1f.json")
        with open(path, encoding="utf-8") as f:
            before = json.load(f)
        now = pdf_snapshot.snapshot(numbers=None, photo_no=None)
        self.assertEqual(sorted(now), sorted(before))
        self.assertEqual(len(before), 15)
        for name in before:
            for wall in now[name]["elevation"]["walls"]:
                for fr in wall["fronts"]:
                    self.assertIsNone(fr.pop("gid"), name)                   # the one additive field, null without a kitchen
            for part in ("pdf", "texts", "boxes", "zones", "elevation"):
                self.assertEqual(now[name][part], before[name][part], (name, part))
        labels = [t for t in now["kitchen-en-customer"]["texts"] if re.fullmatch(r"[BWTPG]\d+", t)]
        self.assertEqual(sorted(labels), sorted(EXPECTED_LABELS))


class TestKitchenNumbersApi(ApiCase):
    def setUp(self):
        from tests.test_elevation_pdf import FONT as F
        self.make(elevation_font_path=F, elevation_mm_enabled=True)
        self.m, _, _ = kitchen_map()
        self.pid = self.project()
        self.photos = []
        for _ in range(2):
            r = self.a.post(f"/api/v1/projects/{self.pid}/photos", content=jpeg(synthetic_kitchen()),
                            params={"request_id": rid()}, headers={"content-type": "image/jpeg"})
            self.assertEqual(r.status_code, 201, r.content)
            ph = r.json()["photo_id"]
            self.assertEqual(self.a.put(f"/api/v1/photos/{ph}/map", json={"map": self.m}).status_code, 200)
            self.photos.append(ph)

    def save_kitchen(self, order):
        p1, p2 = self.photos
        # photo 1: F1..F8 = 1..8; photo 2 shows photo 1's F8 as its F1 (linked: number 8), then 9.. for the rest
        fronts = [{"gid": i, "sightings": [{"photo": p1, "front": f"F{i}"}]} for i in range(1, 8)]
        fronts.append({"gid": 8, "sightings": [{"photo": p1, "front": "F8"}, {"photo": p2, "front": "F1"}]})
        fronts += [{"gid": 7 + i, "sightings": [{"photo": p2, "front": f"F{i}"}]} for i in range(2, 9)]
        doc = {"v": 1, "order": order, "fronts": fronts,
               "pairs": [{"a": {"photo": p1, "front": "F8"}, "b": {"photo": p2, "front": "F1"}, "status": "confirmed"}]}
        r = self.a.put(f"/api/v1/projects/{self.pid}/kitchen", json={"base_version": 0, "doc": doc})
        self.assertEqual(r.status_code, 200, r.content)

    def labels(self, photo, **body):
        r = self.a.post(f"/api/v1/photos/{photo}/elevation/pdf", json={"lang": "en", **body})
        self.assertEqual(r.status_code, 200, r.content)
        return pdf_strings(r.content)

    def test_no_kitchen_stays_as_before(self):
        shown = self.labels(self.photos[0])
        self.assertEqual(sorted(t for t in shown if re.fullmatch(r"[BWTPG]\d+", t)), sorted(EXPECTED_LABELS))
        self.assertFalse([t for t in shown if t.startswith("· ")])
        e = self.a.post(f"/api/v1/photos/{self.photos[0]}/elevation", json={}).json()
        self.assertEqual({f["gid"] for w in e["walls"] for f in w["fronts"]}, {None})

    def test_one_photo_kitchen_stays_as_before(self):
        p1, _ = self.photos
        doc = {"v": 1, "order": [p1], "fronts": [{"gid": i, "sightings": [{"photo": p1, "front": f"F{i}"}]} for i in range(1, 9)],
               "pairs": []}
        self.assertEqual(self.a.put(f"/api/v1/projects/{self.pid}/kitchen", json={"base_version": 0, "doc": doc}).status_code, 200)
        shown = self.labels(p1)
        self.assertEqual(sorted(t for t in shown if re.fullmatch(r"[BWTPG]\d+", t)), sorted(EXPECTED_LABELS))

    def test_kitchen_numbers_in_the_drawing_and_both_pdfs(self):
        self.save_kitchen(self.photos)
        p1, p2 = self.photos
        codes = codes_of(*kitchen_map())
        e1 = self.a.post(f"/api/v1/photos/{p1}/elevation", json={}).json()
        e2 = self.a.post(f"/api/v1/photos/{p2}/elevation", json={}).json()
        g1 = {f["id"]: f["gid"] for w in e1["walls"] for f in w["fronts"]}
        g2 = {f["id"]: f["gid"] for w in e2["walls"] for f in w["fronts"]}
        self.assertEqual(g1, {f"F{i}": i for i in range(1, 9)})
        self.assertEqual(g2, {"F1": 8, **{f"F{i}": 7 + i for i in range(2, 9)}})   # the linked front: one number
        for photo, g in ((p1, g1), (p2, g2)):
            shown = self.labels(photo)
            for fid, n in g.items():
                # the engine's bundled font writes "·" as a subset code, so only the code after it is compared
                self.assertTrue(any(shown[i] == str(n) and shown[i + 1][1:] == f" {codes[fid]}" for i in range(len(shown) - 1)),
                                (photo, fid, shown))
        # the ordering sheet (mm) too, and its measured front by number
        r = self.a.post(f"/api/v1/photos/{p2}/elevation/pdf-mm",
                        json={"lang": "en", "final_quote_signed": True, "scale": {"front_id": "F1", "width_mm": 600}})
        self.assertEqual(r.status_code, 200, r.content)
        shown = pdf_strings(r.content)
        self.assertIn("8", shown)
        self.assertTrue([t for t in shown if re.search(rf"\b8 . {codes['F1']}\b", t)], shown)

    def test_counts_row_names_the_photo_not_the_kitchen(self):
        """Owner's eye P1b FIX 4: a page of one photo in a job of 2+ photos counts that photo only – its counts row says
        "Photo N" («תמונה N»), never "Kitchen" («כל המטבח», a wrong total for the customer)."""
        self.save_kitchen(self.photos)
        for lang, word, row in (("en", "Kitchen", "Photo {n}"), ("he", "כל המטבח", "תמונה {n}")):
            for n, photo in enumerate(self.photos, 1):
                r = self.a.post(f"/api/v1/photos/{photo}/elevation/pdf", json={"lang": lang})
                self.assertEqual(r.status_code, 200, r.content)
                from cloud.elevation_pdf import render_pdf
                A = analyse_map(self.m, 1800, 1200)
                lay = {}
                render_pdf(A, self.m["fronts"], lang, title="t", date_text="d", font_path=FONT if lang == "he" else None,
                           layout=lay, numbers=NUMBERS, photo_no=n)
                table = [b[2] for b in lay["boxes"] if b[0] == "table"]
                label = visual(row.format(n=n)) if lang == "he" else row.format(n=n)
                self.assertIn(label, table, (lang, table))
                self.assertNotIn(visual(word) if lang == "he" else word, table, lang)
                # the label sits on the row of that photo's own counts (8 fronts here, not the kitchen's 15)
                i = table.index(label)
                self.assertIn("8", table[i - 6:i + 6] if lang == "he" else table[i:i + 6], (lang, table))
            # the English page itself: "Photo 2" drawn, "Kitchen" not in its counts
            if lang == "en":
                shown = pdf_strings(self.a.post(f"/api/v1/photos/{self.photos[1]}/elevation/pdf", json={"lang": "en"}).content)
                self.assertIn("Photo 2", shown)
                self.assertNotIn("Kitchen", shown)

    def test_photo_number_counts_unmapped_photos(self):
        """T-044 (Vera, P1b): one photo number in the app and the PDF – the photo's place in the job's photo list (capture
        order, every photo counted, mapped or not; web core/photoPick.ts photoNumbers). A job whose first photo has no
        map: its second photo is "Photo 2" in the PDF (never "Photo 1", its place among the mapped photos)."""
        pid = self.project()
        ids = []
        for _ in range(3):
            r = self.a.post(f"/api/v1/projects/{pid}/photos", content=jpeg(synthetic_kitchen()),
                            params={"request_id": rid()}, headers={"content-type": "image/jpeg"})
            self.assertEqual(r.status_code, 201, r.content)
            ids.append(r.json()["photo_id"])
        for ph in ids[1:]:                                                # photo 1 stays without a map
            self.assertEqual(self.a.put(f"/api/v1/photos/{ph}/map", json={"map": self.m}).status_code, 200)
        listed = self.a.get(f"/api/v1/projects/{pid}").json()["photos"]
        self.assertEqual([x["photo_id"] for x in sorted(listed, key=lambda x: x["created_at"])], ids)   # the app's list
        self.assertEqual(self.a.get(f"/api/v1/photos/{ids[0]}/map").status_code, 404)
        for n, ph in ((2, ids[1]), (3, ids[2])):
            shown = pdf_strings(self.a.post(f"/api/v1/photos/{ph}/elevation/pdf", json={"lang": "en"}).content)
            self.assertIn(f"Photo {n}", shown)
            self.assertFalse([t for t in shown if t.startswith("Photo ") and t != f"Photo {n}"], shown)

    def test_one_photo_job_keeps_the_kitchen_row(self):
        ph = self.photo()["photo_id"]
        self.assertEqual(self.a.put(f"/api/v1/photos/{ph}/map", json={"map": self.m}).status_code, 200)
        shown = pdf_strings(self.a.post(f"/api/v1/photos/{ph}/elevation/pdf", json={"lang": "en"}).content)
        self.assertIn("Kitchen", shown)
        self.assertFalse([t for t in shown if t.startswith("Photo ")])

    def test_hebrew_pdf_with_kitchen_numbers(self):
        self.save_kitchen(self.photos)
        r = self.a.post(f"/api/v1/photos/{self.photos[1]}/elevation/pdf", json={"lang": "he"})
        self.assertEqual(r.status_code, 200, r.content)

    def test_other_user_never_gets_the_numbers(self):
        self.save_kitchen(self.photos)
        r = self.b.post(f"/api/v1/photos/{self.photos[0]}/elevation", json={})
        self.assertEqual((r.status_code, r.json()["reason"]), (404, "NOT_FOUND"))

    def test_unreadable_kitchen_never_blocks_the_drawing(self):
        self.save_kitchen(self.photos)
        repo = self.app.state.repo
        orig = repo.latest_kitchen
        repo.latest_kitchen = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("table missing"))
        try:
            shown = self.labels(self.photos[0])
        finally:
            repo.latest_kitchen = orig
        self.assertEqual(sorted(t for t in shown if re.fullmatch(r"[BWTPG]\d+", t)), sorted(EXPECTED_LABELS))


if __name__ == "__main__":
    unittest.main()
