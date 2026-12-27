"""T-042 P1b (D-211, CTO): once a job has a kitchen, the drawing, its PDFs and their routes name each front by its
kitchen-wide number; a job without one stays exactly as before.
T-137 (CTO go 12-27, Yuval: "one front, different names"): the number is the front's ONE name – no W/B code beside it
any more – and a kitchen counts from one photo up.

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
        self.assertIsNone(kitchen.photo_numbers(self.doc([]), "p1"))            # no photo in it: no kitchen
        self.assertIsNone(kitchen.photo_numbers(self.doc(["p1", "p2"]), "p9"))  # a photo with no front in it
        self.assertEqual(kitchen.MIN_KITCHEN_PHOTOS, 1)

    def test_one_photo_is_a_kitchen(self):
        """T-137: from one photo up (before: two) – a one-photo job's fronts carry their numbers too."""
        d = {"v": 1, "order": ["p1"], "pairs": [],
             "fronts": [{"gid": 1, "sightings": [{"photo": "p1", "front": "F2"}]},
                        {"gid": 2, "sightings": [{"photo": "p1", "front": "F1"}]}]}
        self.assertEqual(kitchen.photo_numbers(d, "p1"), {"F2": 1, "F1": 2})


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

    def test_each_front_by_its_number_alone(self):
        """T-137: the number is the name – no code beside it, no front named by its code, no code key in the legend."""
        names = dict(TXT["en"]["codes"])
        for lang in ("en", "he"):
            for scale in (None, {"front_id": "F1", "width_mm": 600}):
                texts, lay = self.render_k(lang, scale=scale)
                self.check(lay, (lang, bool(scale)))
                drawing = [b[2] for b in lay["boxes"] if b[0] == "drawing"]
                for fid, n in NUMBERS.items():
                    self.assertIn(str(n), drawing, (lang, fid))
                self.assertFalse([t for t in drawing if t.startswith("·")], lang)          # no "· B2" beside a number
                self.assertFalse([t for t in texts if re.search(r"(?<![A-Za-z])[BWTPG]\d+\b", t)], (lang, texts))
                if lang == "en":
                    self.assertFalse([t for t in texts if t in (names["W"], names["B"])], texts)   # no code key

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
            # the measured front by its number alone (T-137: no code beside it)
            # (the Hebrew texts are kept in visual order: "600 :7")
            self.assertTrue([t for t in texts if "7 = 600" in t or "600 :7" in t], (lang, texts))
            self.assertFalse([t for t in texts if codes["F1"] in t], (lang, texts))
            # the guessed fronts listed in kitchen-number order: 3 (F4), 7 (F1), 10 (F5)
            want = ", ".join(str(NUMBERS[k]) for k in ("F4", "F1", "F5"))
            self.assertTrue([t for t in texts if (want if lang == "en" else "10 ,7 ,3") in t], (lang, want, texts))   # he: visual order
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

    def test_one_photo_kitchen_names_fronts_by_number(self):
        """T-137 (before: a one-photo kitchen kept the codes): one photo is a kitchen; the PDF names its fronts by number."""
        p1, _ = self.photos
        doc = {"v": 1, "order": [p1], "fronts": [{"gid": i, "sightings": [{"photo": p1, "front": f"F{i}"}]} for i in range(1, 9)],
               "pairs": []}
        self.assertEqual(self.a.put(f"/api/v1/projects/{self.pid}/kitchen", json={"base_version": 0, "doc": doc}).status_code, 200)
        shown = self.labels(p1)
        self.assertFalse([t for t in shown if re.fullmatch(r"[BWTPG]\d+", t)], shown)
        for i in range(1, 9):
            self.assertIn(str(i), shown)
        e = self.a.post(f"/api/v1/photos/{p1}/elevation", json={}).json()
        self.assertEqual({f["id"]: f["gid"] for w in e["walls"] for f in w["fronts"]}, {f"F{i}": i for i in range(1, 9)})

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
                self.assertIn(str(n), shown, (photo, fid))
            self.assertFalse([t for t in shown if re.fullmatch(r".?\s?[BWTPG]\d+", t)], (photo, shown))   # no code anywhere
        # the ordering sheet (mm) too, and its measured front by number
        r = self.a.post(f"/api/v1/photos/{p2}/elevation/pdf-mm",
                        json={"lang": "en", "final_quote_signed": True, "scale": {"front_id": "F1", "width_mm": 600}})
        self.assertEqual(r.status_code, 200, r.content)
        shown = pdf_strings(r.content)
        self.assertIn("8", shown)
        self.assertTrue([t for t in shown if re.search(r"\b8 = 600\b", t)], shown)               # measured front: 8
        self.assertFalse([t for t in shown if codes["F1"] in t], shown)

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

    def test_pdf_numbers_follow_the_saved_kitchen_after_a_later_edit(self):
        """T-137: the PDF names each front by the number the app saved; a later edit (a front gone, one drawn: the app
        keeps every other front's number, web core/kitchen.ts syncKitchen) is a new version, and the PDF follows it –
        the untouched fronts keep their numbers, the new front has the next free one."""
        p1, p2 = self.photos
        v1 = {"v": 1, "order": [p1], "pairs": [],
              "fronts": [{"gid": i, "sightings": [{"photo": p1, "front": f"F{i}"}]} for i in range(1, 9)]}
        r = self.a.put(f"/api/v1/projects/{self.pid}/kitchen", json={"base_version": 0, "doc": v1})
        self.assertEqual(r.status_code, 200, r.content)
        before = {f["id"]: f["gid"] for w in self.a.post(f"/api/v1/photos/{p1}/elevation", json={}).json()["walls"] for f in w["fronts"]}
        self.assertEqual(before, {f"F{i}": i for i in range(1, 9)})
        # the carpenter deletes F3 and draws F9 in the editor; the app saves the kitchen it numbered (9 for F9)
        m2 = {**self.m, "fronts": [f for f in self.m["fronts"] if f["id"] != "F3"]}
        f9 = {**[f for f in self.m["fronts"] if f["id"] == "F3"][0], "id": "F9"}
        m2["fronts"].append(f9)
        self.assertEqual(self.a.put(f"/api/v1/photos/{p1}/map", json={"map": m2}).status_code, 200)
        v2 = {**v1, "fronts": [f for f in v1["fronts"] if f["gid"] != 3] + [{"gid": 9, "sightings": [{"photo": p1, "front": "F9"}]}]}
        r = self.a.put(f"/api/v1/projects/{self.pid}/kitchen", json={"base_version": 1, "doc": v2})
        self.assertEqual(r.status_code, 200, r.content)
        after = {f["id"]: f["gid"] for w in self.a.post(f"/api/v1/photos/{p1}/elevation", json={}).json()["walls"] for f in w["fronts"]}
        self.assertEqual(after, {**{k: v for k, v in before.items() if k != "F3"}, "F9": 9})
        shown = self.labels(p1)
        for n in (1, 2, 4, 5, 6, 7, 8, 9):
            self.assertIn(str(n), shown)

    def test_plinth_has_no_code_and_its_number(self):
        """T-137: a plinth takes no W/B code (the base doors keep B1.. as without it) and keeps its kitchen number."""
        p1, _ = self.photos
        m = {**self.m, "lines": dict(self.m["lines"]), "fronts": list(self.m["fronts"])}
        base = [f for f in m["fronts"] if f["id"] == "F5"][0]
        m["fronts"].append({**base, "id": "P1", "type": "plinth", "kind": "plinth"})
        self.assertEqual(self.a.put(f"/api/v1/photos/{p1}/map", json={"map": m}).status_code, 200)
        e = self.a.post(f"/api/v1/photos/{p1}/elevation", json={}).json()
        lab = {f["id"]: f["label"] for w in e["walls"] for f in w["fronts"]}
        self.assertFalse(lab.get("P1"))
        self.assertEqual(sorted(v for k, v in lab.items() if v), sorted(EXPECTED_LABELS))   # nobody pushed by it
        doc = {"v": 1, "order": [p1], "pairs": [],
               "fronts": [{"gid": i, "sightings": [{"photo": p1, "front": f"F{i}"}]} for i in range(1, 9)]
               + [{"gid": 9, "sightings": [{"photo": p1, "front": "P1"}]}]}
        self.assertEqual(self.a.put(f"/api/v1/projects/{self.pid}/kitchen", json={"base_version": 0, "doc": doc}).status_code, 200)
        e = self.a.post(f"/api/v1/photos/{p1}/elevation", json={}).json()
        self.assertEqual({f["id"]: f["gid"] for w in e["walls"] for f in w["fronts"]}["P1"], 9)
        for lang in ("en", "he"):
            r = self.a.post(f"/api/v1/photos/{p1}/elevation/pdf", json={"lang": lang})
            self.assertEqual(r.status_code, 200, r.content)
            if lang == "en":
                self.assertIn("9", pdf_strings(r.content))

    def test_plinth_counted_as_plinth_not_door(self):
        """T-137 owner's eye: the counts table read "Doors 7, total 9" for 6 doors + 2 drawers + 1 toe kick. The toe kick
        has its own column (he + en); a page without one keeps the table as before."""
        from cloud.elevation_pdf import render_pdf
        m = {**self.m, "lines": dict(self.m["lines"]), "fronts": list(self.m["fronts"])}
        y = max(p[1] for ln in m["lines"].values() for p in ln)
        xs = [p[0] for ln in m["lines"].values() for p in ln]
        m["lines"].update({"PLt": [[min(xs), y], [max(xs), y]], "PLb": [[min(xs), y + 40], [max(xs), y + 40]],
                           "PLl": [[min(xs), y], [min(xs), y + 40]], "PLr": [[max(xs), y], [max(xs), y + 40]]})
        m["fronts"].append({"id": "PL1", "type": "plinth", "kind": "plinth", "sides": ["PLt", "PLr", "PLb", "PLl"]})
        ct = elevation_json(m, 1800, 1300)["walls"][0]["counts"]
        ct0 = elevation_json(self.m, 1800, 1200)["walls"][0]["counts"]
        self.assertNotIn("plinth", ct0)                                            # none: as before
        # the doors stay the doors of the map without the toe kick; the toe kick is counted once, in the total too
        self.assertEqual((ct["door"], ct["drawer"], ct.get("plinth"), ct["total"]), (ct0["door"], ct0["drawer"], 1, ct0["total"] + 1))
        for lang in ("en", "he"):
            lay = {}
            render_pdf(analyse_map(m, 1800, 1300), m["fronts"], lang, title="t", date_text="d",
                       font_path=FONT if lang == "he" else None, layout=lay)
            table = [b[2] for b in lay["boxes"] if b[0] == "table"]
            self.assertIn(tx(lang, TXT[lang]["qty_plinth"]), table, (lang, table))
            i = table.index(tx(lang, TXT[lang]["qty_plinth"]))
            self.assertIn(str(ct0["door"]), table, (lang, table))
            self.assertNotIn(str(ct0["door"] + 1), table[i:] if lang == "en" else table, (lang, table))   # never doors + 1
            lay0 = {}
            render_pdf(analyse_map(self.m, 1800, 1200), self.m["fronts"], lang, title="t", date_text="d",
                       font_path=FONT if lang == "he" else None, layout=lay0)
            self.assertNotIn(tx(lang, TXT[lang]["qty_plinth"]), [b[2] for b in lay0["boxes"] if b[0] == "table"])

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
