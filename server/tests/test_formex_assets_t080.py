"""T-080 (owner approval D-240): the Formex logo and the shown swatches are committed for the live demo. All $0.

The committed set is read from git (`git ls-files`); in a copy without git (a `git archive` export) the files on disk
ARE the committed set. Checks:
- every committed Formex file is the logo or the picture of a shown (not hidden) colour in formex.json, and all of
  them are there; no hidden colour (AC07, AC11) has a committed picture;
- each committed file is a real raster of its type and its SHA-256 is the one logged in SOURCES.md (D-240);
- no Formex file is committed anywhere else (by name or by identical bytes), never under web/; the only images under
  server/sim are these;
- the files are served only through `/api/v1/sim/formex/assets/{name}` behind the demo code: 404 SIM_OFF with no code
  set, 403 SIM_CODE with a wrong code, the exact bytes with the right code, and a hidden colour never.

Run from server/:  .venv/Scripts/python -m unittest tests.test_formex_assets_t080 -v
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_sim_t073 import SimCase  # noqa: E402

SERVER = Path(__file__).resolve().parent.parent
REPO = SERVER.parent
FOLDER = "server/sim/makers/formex/"
IMAGE = re.compile(r"\.(png|jpe?g|webp|gif|bmp|tiff?|heic|avif|svg)$", re.I)
MAGIC = {".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff"}


def committed() -> list[str]:
    """Repo-relative paths (forward slashes) of every committed file."""
    try:
        out = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z"], capture_output=True, check=True, timeout=60)
        top = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                             check=True, timeout=60).stdout.strip()
        if Path(top).resolve() == REPO.resolve():
            return [p for p in out.stdout.decode("utf-8").split("\0") if p]
    except (OSError, subprocess.SubprocessError):
        pass
    skip = {".git", "node_modules", ".venv", "dist"}
    return [p.relative_to(REPO).as_posix() for p in REPO.rglob("*")
            if p.is_file() and not skip.intersection(p.relative_to(REPO).parts)]


def manifest() -> dict:
    return json.loads((SERVER / "sim" / "makers" / "formex.json").read_text(encoding="utf-8"))


def logged_hashes() -> dict[str, str]:
    text = (SERVER / "sim" / "makers" / "formex" / "SOURCES.md").read_text(encoding="utf-8")
    part = text.split("## D-240", 1)[1]
    return dict(re.findall(r"^\| ([A-Za-z0-9._-]+) \| ([0-9a-f]{64}) \|$", part, re.M))


class FormexCommittedFilesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = committed()
        m = manifest()
        cls.shown = {c["image"] for c in m["colours"] if not c.get("hidden") and c.get("image")}
        cls.hidden = {c["image"] for c in m["colours"] if c.get("hidden") and c.get("image")}
        cls.allowed = cls.shown | {m["logo"]}
        cls.formex = [p[len(FOLDER):] for p in cls.files if p.startswith(FOLDER)]

    def test_committed_files_are_exactly_the_logo_and_the_shown_colours(self):
        self.assertEqual(len(self.shown), 10)
        self.assertEqual(set(self.formex) - {"SOURCES.md"}, self.allowed)

    def test_no_hidden_colour_has_a_committed_picture(self):
        self.assertEqual(self.hidden, {"ac07.jpg", "ac11.jpg"})
        self.assertFalse(self.hidden & set(self.formex))

    def test_each_file_is_a_raster_with_the_logged_hash(self):
        logged = logged_hashes()
        self.assertEqual(set(logged), self.allowed)
        for name in sorted(self.allowed):
            with self.subTest(name):
                data = (REPO / FOLDER / name).read_bytes()
                self.assertTrue(data.startswith(MAGIC[Path(name).suffix.lower()]))
                self.assertEqual(hashlib.sha256(data).hexdigest(), logged[name])

    def test_no_formex_file_outside_its_folder(self):
        named = [p for p in self.files if "formex" in p.lower()
                 and not p.startswith(FOLDER) and p != "server/sim/makers/formex.json"]
        self.assertEqual([p for p in named if IMAGE.search(p) or p.startswith("web/public/")], [])
        digests = {hashlib.sha256((REPO / FOLDER / n).read_bytes()).hexdigest() for n in self.allowed}
        copies = [p for p in self.files if IMAGE.search(p) and not p.startswith(FOLDER) and (REPO / p).is_file()
                  and hashlib.sha256((REPO / p).read_bytes()).hexdigest() in digests]
        self.assertEqual(copies, [])

    def test_the_only_images_under_server_sim_are_these(self):
        images = {p for p in self.files if p.startswith("server/sim/") and IMAGE.search(p)}
        self.assertEqual(images, {FOLDER + n for n in self.allowed})


class FormexServedBehindTheCodeTest(SimCase):
    def test_right_code_serves_the_exact_bytes(self):
        m = manifest()
        # T-141: a shown colour may have no picture (AC15 / AC17 / AC18: the app draws the chip from the hex)
        for name in sorted({m["logo"]} | {c["image"] for c in m["colours"] if not c.get("hidden") and c.get("image")}):
            with self.subTest(name):
                r = self.v.get(f"/api/v1/sim/formex/assets/{name}")
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.content, (REPO / FOLDER / name).read_bytes())
                self.assertIn("noindex", r.headers.get("x-robots-tag", ""))

    def test_wrong_code_is_refused(self):
        for c in (self.client(self.visitor, None), self.client(self.visitor, self.code + "x")):
            r = c.get("/api/v1/sim/formex/assets/logo.png")
            self.assertEqual((r.status_code, r.json()["reason"]), (403, "SIM_CODE"))
            self.assertNotIn(b"PNG", r.content)

    def test_hidden_colours_are_never_served(self):
        for name in ("ac07.jpg", "ac11.jpg"):
            r = self.v.get(f"/api/v1/sim/formex/assets/{name}")
            self.assertEqual(r.status_code, 404, name)


class FormexOffWithoutTheCodeTest(SimCase):
    CODE_ON = False

    def test_no_code_set_is_off(self):
        for c in (self.client(self.visitor, None), self.client(self.visitor, "anything-at-all")):
            r = c.get("/api/v1/sim/formex/assets/logo.png")
            self.assertEqual((r.status_code, r.json()["reason"]), (404, "SIM_OFF"))
            self.assertNotIn(b"PNG", r.content)


if __name__ == "__main__":
    unittest.main()
