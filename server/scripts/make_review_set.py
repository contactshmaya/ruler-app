"""T-111: write a review set (set.json) that opens engine draft maps in the editor's review mode, read in place.

Usage (from server/):
  .venv/Scripts/python scripts/make_review_set.py                         -> ../data/review-batch-1 (preset own-kitchen)
  .venv/Scripts/python scripts/make_review_set.py --preset own-kitchen-2 --out ../data/review-batch-2
  .venv/Scripts/python scripts/make_review_set.py --images <dir> --drafts <dir>/{k}.json --out <dir> [--kitchens a,b]

Only photos held with permission (D-269, 2026-12-26: the web-kitchens photos are on hold; D-164: the owner's own
kitchen photos are free to use). The presets are the owner's own kitchen shoots. The set reads the photos and drafts
where they are; nothing is copied and nothing is written there. Answers and fixes go to <out>/edits/ only. Without
--kitchens, every photo that has a draft is listed (sorted); a listed kitchen without a photo or draft stops the script
with nothing written. An existing set.json is replaced (the answers in edits/ stay).
"""
import argparse
import json
import os
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent.parent
RULER_DIR = Path(os.environ.get("RULER_DIR", APP_DIR.parent / "Ruler"))
PHOTO_EXT = (".jpg", ".jpeg", ".png")

# The owner's own kitchen (D-164) and the engine's T7 draft maps of it (Ruler/output, never written).
PRESETS = {
    "own-kitchen": (APP_DIR / "data" / "own-kitchen" / "images", RULER_DIR / "output" / "T7_own_kitchen_agent" / "{k}.json"),
    "own-kitchen-2": (APP_DIR / "data" / "own-kitchen-2" / "images", RULER_DIR / "output" / "T7_own2_agent" / "{k}.json"),
}


def _photo(images: Path, k: str) -> bool:
    return any((images / f"{k}{e}").is_file() for ext in PHOTO_EXT for e in (ext, ext.upper()))


def make(images: Path, drafts: str, out: Path, kitchens: list[str] | None = None) -> Path:
    """drafts = a path pattern with {k}, e.g. .../T7_own_kitchen_agent/{k}.json."""
    images, out = images.resolve(), out.resolve()
    if "{k}" not in drafts:
        raise SystemExit("make_review_set: --drafts needs {k} in it (the photo name)")
    draft = lambda k: Path(drafts.replace("{k}", k))
    if kitchens is None:
        kitchens = sorted(p.stem for p in images.iterdir() if p.suffix.lower() in PHOTO_EXT and draft(p.stem).is_file()) \
            if images.is_dir() else []
    missing = [k for k in kitchens if not _photo(images, k) or not draft(k).is_file()]
    if missing or not kitchens:
        raise SystemExit(f"make_review_set: no photo or no draft for {', '.join(missing) or 'any photo'} - nothing written")
    rel = lambda p: Path(os.path.relpath(p, out)).as_posix()
    cfg = {
        "about": "T-111 review set: the owner's verdict on each engine draft (right / wrong / fix). Photos and drafts "
                 "are read in place and never written; answers and fixes go to edits/ only.",
        "images": rel(images),
        "maps": {"agent": rel(Path(drafts.replace("{k}", "KKK"))).replace("KKK", "{k}")},
        "edits": "edits",
        "writable_maps": False,
        "review": "agent",
        "kitchens": kitchens,
    }
    out.mkdir(parents=True, exist_ok=True)
    p = out / "set.json"
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preset", choices=sorted(PRESETS), default="own-kitchen")
    ap.add_argument("--images", help="photo folder (instead of the preset's)")
    ap.add_argument("--drafts", help="draft path pattern with {k} (instead of the preset's)")
    ap.add_argument("--out", default=str(APP_DIR / "data" / "review-batch-1"))
    ap.add_argument("--kitchens", default="", help="comma list (default: every photo with a draft)")
    a = ap.parse_args(argv)
    images, drafts = PRESETS[a.preset]
    images = Path(a.images) if a.images else images
    drafts = a.drafts or str(drafts)
    ks = [k.strip() for k in a.kitchens.split(",") if k.strip()] or None
    p = make(images, drafts, Path(a.out), ks)
    print(f"review set: {p} ({len(json.loads(p.read_text(encoding='utf-8'))['kitchens'])} maps)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
