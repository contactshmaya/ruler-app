"""T-111 r1: the owner's map review (D-230 / D-70). A review set lists draft maps; each answer (right / wrong / fix) goes
into the kitchen's edit log with the hash of the exact draft seen; resume = the first map without an answer for its
current draft; the draft is never overwritten and nothing is written into maps/ (hand maps) by the review.
Also the Folder-button guard: a drafts folder (images/ + engine/, like data/web-kitchens) opened as a plain folder
gets no empty hand maps. Temp folders and generated images only, no customer data; the real web-kitchens photos are on
hold (D-269) and never opened here."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# never open the folder used last on this PC (it may be the owner's own data): an empty app-data folder, no RULER_SET
os.environ.pop("RULER_SET", None)
os.environ["RULER_APP_DATA"] = tempfile.mkdtemp(prefix="ruler-app-test-")

import app  # noqa: E402

DRAFT = {"lines": {"T": [[0, 5], [60, 5]], "B": [[0, 35], [60, 35]], "L": [[5, 0], [5, 40]], "R": [[55, 0], [55, 40]]},
         "fronts": [{"id": "F1", "kind": "door", "sides": ["T", "R", "B", "L"]}]}


def photo(p: Path):
    p.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(p.suffix, np.full((40, 60, 3), 128, np.uint8))
    buf.tofile(str(p))


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def files(d: Path) -> dict[str, str]:
    """Every file under d with its hash (to prove nothing was written or changed)."""
    return {str(p.relative_to(d)): sha(p) for p in sorted(d.rglob("*")) if p.is_file()} if d.is_dir() else {}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old = (app._set, app.DATA_DIR)
        app.DATA_DIR = self.root / "appdata"

    def tearDown(self):
        app._set, app.DATA_DIR = self.old
        self.tmp.cleanup()

    def drafts_folder(self, name="drafts", n=4) -> Path:
        """The data/web-kitchens layout (synthetic): photos in images/, engine drafts in engine/, a few (empty) hand maps in maps/."""
        f = self.root / name
        for i in range(1, n + 1):
            photo(f / "images" / f"web{i:03}.jpg")
        (f / "engine").mkdir(parents=True)
        for i in range(1, n):                                   # the last photo has no draft
            (f / "engine" / f"web{i:03}.json").write_text(json.dumps(DRAFT), encoding="utf-8")
        (f / "maps").mkdir()
        (f / "maps" / "web001.json").write_text(json.dumps(app.EMPTY_MAP), encoding="utf-8")
        return f


class TestFolderGuard(Base):
    def test_drafts_folder_gets_no_empty_hand_maps(self):
        f = self.drafts_folder()
        before = files(f)
        r = app.open_set(app.SetBody(path=str(f)))
        self.assertEqual(r["made_maps"], 0)
        self.assertEqual(files(f), before)                      # nothing written anywhere in the folder
        self.assertFalse((f / "maps" / "web002.json").exists())

    def test_drafts_folder_lists_the_drafts_as_agent_maps(self):
        f = self.drafts_folder()
        app.open_set(app.SetBody(path=str(f)))
        ks = {k["id"]: k["maps"] for k in app.list_kitchens()["kitchens"]}
        self.assertEqual(sorted(ks), ["web001", "web002", "web003"])
        self.assertEqual(ks["web001"], ["hand", "agent"])
        self.assertEqual(ks["web002"], ["agent"])
        self.assertEqual(app.get_map("web002", "agent"), DRAFT)

    def test_plain_folder_without_drafts_still_gets_empty_maps(self):
        f = self.root / "own"
        photo(f / "images" / "a.jpg")
        self.assertEqual(app.open_set(app.SetBody(path=str(f)))["made_maps"], 1)


class TestReview(Base):
    IDS = ["web003", "web001", "web002"]                         # the set's own order, not sorted

    def setUp(self):
        super().setUp()
        self.src = self.drafts_folder()
        self.rs = self.root / "review-batch-1"
        self.rs.mkdir()
        (self.rs / "set.json").write_text(json.dumps({
            "images": "../drafts/images", "maps": {"agent": "../drafts/engine/{k}.json"},
            "edits": "edits", "writable_maps": False, "review": "agent", "kitchens": self.IDS}), encoding="utf-8")
        self.src_before = files(self.src)
        app.open_set(app.SetBody(path=str(self.rs)))

    def draft(self, k) -> Path:
        return self.src / "engine" / f"{k}.json"

    def log(self, k) -> list[dict]:
        p = self.rs / "edits" / k / "agent.log.jsonl"
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.is_file() else []

    def test_set_lists_its_kitchens_in_order(self):
        self.assertEqual([k["id"] for k in app.list_kitchens()["kitchens"]], self.IDS)
        r = app.get_review()
        self.assertEqual(r["base"], "agent")
        self.assertEqual([i["id"] for i in r["items"]], self.IDS)
        self.assertEqual(r["items"][0]["hash"], sha(self.draft("web003")))
        self.assertTrue(all(i["answer"] is None for i in r["items"]))

    def test_kitchen_outside_the_list_is_unknown(self):
        (self.src / "engine" / "web004.json").write_text(json.dumps(DRAFT), encoding="utf-8")
        with self.assertRaises(app.HTTPException) as e:
            app.get_map("web004", "agent")
        self.assertEqual(e.exception.detail, "UNKNOWN_KITCHEN")

    def test_answer_goes_into_the_edit_log_with_the_draft_hash(self):
        h = sha(self.draft("web003"))
        app.post_answer("web003", app.AnswerBody(answer="wrong", hash=h, where=[12.5, 30], t="2026-12-26T10:00:00Z"))
        ev = self.log("web003")[-1]
        self.assertEqual((ev["op"], ev["answer"], ev["map_sha256"], ev["where"], ev["base"], ev["k"]),
                         ("review", "wrong", h, [12.5, 30], "agent", "web003"))
        self.assertIn("server_t", ev)
        app.post_answer("web001", app.AnswerBody(answer="right", hash=sha(self.draft("web001"))))
        self.assertIsNone(self.log("web001")[-1]["where"])

    def test_answer_for_another_draft_is_refused(self):
        with self.assertRaises(app.HTTPException) as e:
            app.post_answer("web003", app.AnswerBody(answer="right", hash="0" * 64))
        self.assertEqual((e.exception.status_code, e.exception.detail), (409, "DRAFT_CHANGED"))
        self.assertEqual(self.log("web003"), [])

    def test_bad_answer_or_spot_is_refused(self):
        h = sha(self.draft("web003"))
        with self.assertRaises(Exception):
            app.AnswerBody(answer="maybe", hash=h)
        with self.assertRaises(Exception):
            app.AnswerBody(answer="wrong", hash=h, where=[1, 2, 3])
        with self.assertRaises(app.HTTPException) as e:          # a spot only goes with "wrong"
            app.post_answer("web003", app.AnswerBody(answer="right", hash=h, where=[1, 2]))
        self.assertEqual(e.exception.detail, "WHERE_ONLY_WRONG")

    def test_resume_starts_at_the_first_map_without_an_answer(self):
        app.post_answer("web003", app.AnswerBody(answer="right", hash=sha(self.draft("web003"))))
        r = app.get_review()
        self.assertEqual(r["next"], 1)
        self.assertEqual([i["answer"] for i in r["items"]], ["right", None, None])
        app._set = None                                          # the server restarts: the answers come from the log
        app.open_set(app.SetBody(path=str(self.rs)))
        self.assertEqual(app.get_review()["next"], 1)
        app.post_answer("web002", app.AnswerBody(answer="wrong", hash=sha(self.draft("web002"))))
        self.assertEqual(app.get_review()["next"], 1)            # web001 still open, before web002
        app.post_answer("web001", app.AnswerBody(answer="wrong", hash=sha(self.draft("web001")), where=[3, 4]))
        r = app.get_review()
        self.assertEqual(r["next"], 3)                           # all answered
        self.assertEqual(r["items"][1]["where"], [3, 4])

    def test_latest_answer_wins(self):
        h = sha(self.draft("web003"))
        app.post_answer("web003", app.AnswerBody(answer="wrong", hash=h, where=[1, 1]))
        app.post_answer("web003", app.AnswerBody(answer="right", hash=h))
        it = app.get_review()["items"][0]
        self.assertEqual((it["answer"], it["where"]), ("right", None))

    def test_an_answer_is_tied_to_the_draft_it_was_given_for(self):
        app.post_answer("web003", app.AnswerBody(answer="right", hash=sha(self.draft("web003"))))
        changed = dict(DRAFT, fronts=[])
        self.draft("web003").write_text(json.dumps(changed), encoding="utf-8")   # the engine remapped it
        r = app.get_review()
        self.assertIsNone(r["items"][0]["answer"])               # the old answer was for another draft
        self.assertTrue(r["items"][0]["changed"])                # ... and the owner is told (Vera r1)
        self.assertFalse(r["items"][1]["changed"])               # never answered: not "changed"
        self.assertEqual(r["next"], 0)
        self.assertEqual(r["items"][0]["hash"], sha(self.draft("web003")))

    def test_fix_is_a_new_file_and_the_draft_is_never_overwritten(self):
        h = sha(self.draft("web002"))
        with self.assertRaises(app.HTTPException) as e:          # "fix" needs a saved fix first
            app.post_answer("web002", app.AnswerBody(answer="fix", hash=h))
        self.assertEqual(e.exception.detail, "FIX_NOT_SAVED")
        fixed = dict(DRAFT, fronts=DRAFT["fronts"] + [{"id": "F2", "kind": "drawer", "sides": ["T", "R", "B", "L"]}])
        app.save_map("web002", "agent", app.SaveBody(map=fixed))
        app.post_answer("web002", app.AnswerBody(answer="fix", hash=h))
        ev = self.log("web002")[-1]
        fix_file = self.rs / "edits" / "web002" / "agent.json"
        self.assertEqual(ev["fix_sha256"], sha(fix_file))
        self.assertEqual(json.loads(fix_file.read_text(encoding="utf-8")), fixed)
        self.assertEqual(sha(self.draft("web002")), h)            # the draft is unchanged
        self.assertEqual(app.get_map("web002", "agent"), DRAFT)
        self.assertEqual(app.get_review()["items"][2]["answer"], "fix")

    def test_review_writes_nothing_next_to_the_drafts(self):
        for k in self.IDS:
            app.post_answer(k, app.AnswerBody(answer="right", hash=sha(self.draft(k))))
        app.save_map("web001", "agent", app.SaveBody(map=DRAFT))
        app.open_set(app.SetBody(path=str(self.rs)))
        self.assertEqual(files(self.src), self.src_before)       # no hand map, no draft change, no edit in the drafts folder
        self.assertFalse((self.rs / "maps").exists())
        written = sorted(files(self.rs))
        self.assertTrue(all(p == "set.json" or p.startswith("edits") for p in written), written)

    def test_answers_only_in_a_review_set(self):
        app.open_set(app.SetBody(path=str(self.src)))
        self.assertEqual(app.get_review()["items"], [])
        with self.assertRaises(app.HTTPException) as e:
            app.post_answer("web002", app.AnswerBody(answer="right", hash=sha(self.draft("web002"))))
        self.assertEqual(e.exception.detail, "NOT_A_REVIEW_SET")

    def test_review_kitchen_without_a_draft_is_left_out(self):
        (self.rs / "set.json").write_text(json.dumps({
            "images": "../drafts/images", "maps": {"agent": "../drafts/engine/{k}.json"},
            "review": "agent", "kitchens": ["web004", "web001"]}), encoding="utf-8")
        app.open_set(app.SetBody(path=str(self.rs)))
        self.assertEqual([i["id"] for i in app.get_review()["items"]], ["web001"])


class TestMakeReviewSet(Base):
    def test_script_writes_the_set_and_refuses_missing_drafts(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
        import make_review_set as m
        src = self.drafts_folder()
        drafts = str(src / "engine" / "{k}.json")
        out = self.root / "review-batch-1"
        p = m.make(src / "images", drafts, out, ["web002", "web001"])
        c = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual((c["kitchens"], c["review"], c["writable_maps"]), (["web002", "web001"], "agent", False))
        app.open_set(app.SetBody(path=str(out)))
        self.assertEqual([i["id"] for i in app.get_review()["items"]], ["web002", "web001"])
        all_ = m.make(src / "images", drafts, self.root / "all")      # no list: every photo with a draft, sorted
        self.assertEqual(json.loads(all_.read_text(encoding="utf-8"))["kitchens"], ["web001", "web002", "web003"])
        with self.assertRaises(SystemExit):
            m.make(src / "images", drafts, self.root / "other", ["web004"])   # photo but no draft
        self.assertFalse((self.root / "other").exists())
        with self.assertRaises(SystemExit):
            m.make(src / "images", str(src / "engine" / "x.json"), self.root / "other")   # no {k}

    def test_presets_are_the_owners_own_kitchens_only(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
        import make_review_set as m
        self.assertEqual(sorted(m.PRESETS), ["own-kitchen", "own-kitchen-2"])   # D-269: never web-kitchens
        for images, drafts in m.PRESETS.values():
            self.assertNotIn("web-kitchens", str(images) + str(drafts))
            self.assertIn("own-kitchen", str(images))


if __name__ == "__main__":
    unittest.main()
