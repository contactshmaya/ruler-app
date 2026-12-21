"""Sets (D-84): one editor opens any folder; empty maps for photos without one; edits next to the source.
Temp folders and generated images only, no customer data."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import cv2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# never open the folder used last on this PC (it may be the owner's own data): an empty app-data folder, no RULER_SET
os.environ.pop("RULER_SET", None)
os.environ["RULER_APP_DATA"] = tempfile.mkdtemp(prefix="ruler-app-test-")

import app  # noqa: E402


def photo(p: Path):
    p.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(p.suffix, np.full((40, 60, 3), 128, np.uint8))
    buf.tofile(str(p))


class TestSets(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.old = (app._set, app.DATA_DIR)
        app.DATA_DIR = self.root / "appdata"

    def tearDown(self):
        app._set, app.DATA_DIR = self.old
        self.tmp.cleanup()

    def test_plain_folder_gets_empty_maps_and_edits_beside_it(self):
        f = self.root / "מטבח שלי"                       # Hebrew folder name, photos in the folder itself
        photo(f / "a.jpg")
        photo(f / "b.png")
        r = app.open_set(app.SetBody(path=str(f)))
        self.assertEqual(r["made_maps"], 2)
        self.assertEqual(r["kitchens"], 2)
        self.assertEqual(json.loads((f / "maps" / "a.json").read_text(encoding="utf-8")), {"lines": {}, "fronts": []})
        self.assertEqual([k["id"] for k in app.list_kitchens()["kitchens"]], ["a", "b"])
        app.save_map("b", "hand", app.SaveBody(map={"lines": {}, "fronts": [], "x": 1}))
        self.assertTrue((f / "edits" / "b" / "hand.json").is_file())
        self.assertEqual(app._image("b").shape[:2], (40, 60))
        self.assertEqual(app.open_set(app.SetBody(path=str(f)))["made_maps"], 0)      # second open: nothing new
        self.assertEqual(app.get_set()["recent"][0], str(f.resolve()))

    def test_images_and_bench_d42_layout(self):
        f = self.root / "own"
        photo(f / "images" / "k.jpg")
        (f / "bench_d42").mkdir()
        app.open_set(app.SetBody(path=str(f)))
        self.assertTrue((f / "bench_d42" / "k.json").is_file())

    def test_set_json_reads_in_place_and_never_writes_maps(self):
        src = self.root / "repo"
        photo(src / "pics" / "k1.jpg")
        photo(src / "pics" / "k2.jpg")                    # photo without a hand map: not listed, no map made
        (src / "bench_d42").mkdir()
        (src / "bench_d42" / "k1.json").write_text("{}", encoding="utf-8")
        (src / "best").mkdir()
        (src / "best" / "k1_best.json").write_text("{}", encoding="utf-8")
        b = self.root / "bench"
        b.mkdir()
        (b / "set.json").write_text(json.dumps({"images": "../repo/pics", "edits": "../edits",
            "maps": {"hand": "../repo/bench_d42/{k}.json", "best": "../repo/best/{k}_best.json"}}), encoding="utf-8")
        r = app.open_set(app.SetBody(path=str(b)))
        self.assertEqual((r["made_maps"], r["kitchens"]), (0, 1))
        self.assertEqual(app.list_kitchens()["kitchens"][0]["maps"], ["hand", "best"])
        self.assertFalse((src / "bench_d42" / "k2.json").exists())
        app.save_map("k1", "best", app.SaveBody(map={"lines": {}, "fronts": []}))
        self.assertTrue((self.root / "edits" / "k1" / "best.json").is_file())

    def test_browse_lists_folders_with_counts(self):
        photo(self.root / "kit" / "images" / "a.jpg")
        r = app.browse(str(self.root))
        kit = [d for d in r["dirs"] if d["name"] == "kit"][0]
        self.assertEqual(kit["photos"], 1)

    def test_missing_folder(self):
        with self.assertRaises(app.HTTPException):
            app.open_set(app.SetBody(path=str(self.root / "nope")))


if __name__ == "__main__":
    unittest.main()
