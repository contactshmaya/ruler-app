"""Blur personal data in the bench photos before any upload (T-026, D-184; D-182, D-164).

Reads the originals READ-ONLY (bytes only, never re-saved, moved or renamed) and the reviewed box file, then writes into
a NEW local output folder (must be git-ignored, must not exist yet or be empty):

    blurred/<photo>.jpg          blurred copy: every box pixelated + heavy Gaussian (irreversible), re-encoded JPEG,
                                 no EXIF / GPS / ICC / comments
    sheets/<photo>_sheet.jpg     review sheet: original with the boxes drawn and labelled | blurred copy
    REVIEW.md                    per photo: boxes, categories, empty "OK / missed / too much" column
    blur_report.json             sha256 of each original before / after the run (must be equal), of each blurred copy
                                 and of the box file's boxes (`boxes_sha256`, see boxes_digest; bench_upload.py refuses
                                 when the current boxes.json no longer matches)
    boxes.json                   copy of the box file used, when --boxes points elsewhere

The box file (JSON) is written by a person looking at each photo (local detectors only suggest; no outside service ever
sees the photos). Its `review.status` starts as "pending"; only the reviewer sets "passed" – bench_upload.py refuses
anything else. Box = [x, y, w, h] in original pixels.

    .venv/Scripts/python scripts/bench_blur.py --images <dir> --boxes <boxes.json> --out <new dir>
                                               [--previous <older run dir> --round r2] [--suggest]

`--previous` carries the reviewers' last column and notes from an older run's REVIEW.md into the new one (the older
folder is only read). Rows whose box is new or changed are marked with `--round` and need a new look.

`--suggest` only lists OpenCV's built-in HOG people detections per photo (no downloads) for the person drawing boxes.
Prints counts and file names only. Exit 0 = done · 2 = refused.
"""
import argparse
import hashlib
import io
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

CATEGORIES = {
    "person": "person / face",
    "photo": "framed or printed photo",
    "papers": "papers / bills / notes",
    "screen": "screen (TV, phone, tablet, monitor, panel display)",
    "plate": "licence plate",
    "other": "other personal data",
}
COLOURS = {"person": (255, 40, 40), "photo": (255, 160, 0), "papers": (40, 120, 255), "screen": (170, 60, 255),
           "plate": (0, 200, 200), "other": (40, 200, 40)}
PHOTO_EXT = {".jpg", ".jpeg"}
SHEET_SIDE = 1100          # long side of each half of the review sheet


class Refused(Exception):
    pass


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def boxes_digest(doc: dict) -> str:
    """sha256 of the box file WITHOUT its `review` block (canonical JSON): setting the review to passed keeps the
    digest, any change to a box, note or photo entry changes it. bench_upload.py computes the same."""
    body = {k: v for k, v in doc.items() if k != "review"}
    return sha256_bytes(json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


# ---------------------------------------------------------------- box file
def load_boxes(path: Path) -> dict:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_boxes(doc)
    return doc


def validate_boxes(doc: dict) -> None:
    if not isinstance(doc, dict) or not isinstance(doc.get("photos"), dict):
        raise Refused("box file: 'photos' object missing")
    review = doc.get("review")
    if not isinstance(review, dict) or review.get("status") not in ("pending", "passed", "failed"):
        raise Refused("box file: review.status must be pending / passed / failed")
    for name, entry in doc["photos"].items():
        if Path(name).name != name or Path(name).suffix.lower() not in PHOTO_EXT:
            raise Refused(f"box file: bad photo name {name!r}")
        size = entry.get("size")
        if not (isinstance(size, list) and len(size) == 2 and all(isinstance(v, int) and v > 0 for v in size)):
            raise Refused(f"box file: {name}: size must be [w, h]")
        ids = set()
        for b in entry.get("boxes", []):
            if b.get("category") not in CATEGORIES:
                raise Refused(f"box file: {name}: unknown category {b.get('category')!r}")
            box = b.get("box")
            if not (isinstance(box, list) and len(box) == 4 and all(isinstance(v, int) for v in box)):
                raise Refused(f"box file: {name}: box must be 4 integers [x, y, w, h]")
            x, y, w, h = box
            if w <= 0 or h <= 0 or x < 0 or y < 0 or x + w > size[0] or y + h > size[1]:
                raise Refused(f"box file: {name}: box {b.get('id')} {box} is outside the photo {size}")
            if not b.get("id") or b["id"] in ids:
                raise Refused(f"box file: {name}: every box needs a unique id")
            ids.add(b["id"])


# ---------------------------------------------------------------- blur
def blur_region(img: np.ndarray, box) -> None:
    """Irreversible: average into coarse blocks (the detail is gone), then a heavy Gaussian over the blocks.

    Works in place on `img` (a COPY of the original). Block = max(12 px, short side / 6) so even a large face keeps no
    more than ~6 × 6 colour cells; the blur hides the block edges."""
    x, y, w, h = box
    roi = img[y:y + h, x:x + w]
    if roi.size == 0:
        return
    block = max(12, min(w, h) // 6)
    sw, sh = max(1, w // block), max(1, h // block)
    small = cv2.resize(roi, (sw, sh), interpolation=cv2.INTER_AREA)
    pix = cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)
    sigma = max(6.0, block / 2.0)
    img[y:y + h, x:x + w] = cv2.GaussianBlur(pix, (0, 0), sigmaX=sigma, sigmaY=sigma, borderType=cv2.BORDER_REPLICATE)


def blur_image(img: np.ndarray, boxes) -> np.ndarray:
    out = img.copy()
    for b in boxes:
        blur_region(out, b["box"])
    return out


def encode_clean_jpeg(rgb: np.ndarray, quality: int = 92) -> bytes:
    """Re-encode from pixels: no EXIF, GPS, ICC profile, XMP or comment is carried over."""
    buf = io.BytesIO()
    Image.fromarray(rgb, "RGB").save(buf, "JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def has_metadata(jpeg: bytes) -> bool:
    im = Image.open(io.BytesIO(jpeg))
    return bool(im.getexif()) or bool(im.info.get("exif")) or bool(im.info.get("icc_profile")) \
        or bool(im.info.get("comment")) or bool(im.info.get("xmp"))


def read_rgb(path: Path) -> np.ndarray:
    """Decode from bytes (the file is only read); EXIF orientation applied so boxes match what a viewer shows."""
    from PIL import ImageOps
    im = Image.open(io.BytesIO(Path(path).read_bytes()))
    im = ImageOps.exif_transpose(im).convert("RGB")
    return np.asarray(im).copy()


# ---------------------------------------------------------------- detectors (local, built in, suggestions only)
def suggest_people(rgb: np.ndarray) -> list[dict]:
    hog = cv2.HOGDescriptor()
    hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())
    h, w = rgb.shape[:2]
    scale = min(1.0, 1000.0 / max(h, w))
    small = cv2.resize(rgb, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA) if scale < 1 else rgb
    rects, weights = hog.detectMultiScale(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY), winStride=(8, 8),
                                          padding=(8, 8), scale=1.05)
    out = []
    for (x, y, rw, rh), wt in zip(rects, np.ravel(weights) if len(rects) else []):
        out.append({"box": [int(x / scale), int(y / scale), int(rw / scale), int(rh / scale)],
                    "weight": round(float(wt), 2), "detector": "opencv_hog_people"})
    return out


# ---------------------------------------------------------------- review sheet
def _font(size: int):
    for name in ("arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def make_sheet(orig: np.ndarray, blurred: np.ndarray, boxes, title: str) -> Image.Image:
    h, w = orig.shape[:2]
    s = SHEET_SIDE / max(h, w)
    tw, th = max(1, round(w * s)), max(1, round(h * s))
    left = Image.fromarray(orig).resize((tw, th), Image.LANCZOS)
    right = Image.fromarray(blurred).resize((tw, th), Image.LANCZOS)
    d = ImageDraw.Draw(left)
    f = _font(max(14, tw // 60))
    for b in boxes:
        x, y, bw, bh = b["box"]
        c = COLOURS[b["category"]]
        r = [x * s, y * s, (x + bw) * s, (y + bh) * s]
        d.rectangle(r, outline=c, width=3)
        label = f"{b['id']} {b['category']}"
        tx, ty = r[0] + 2, max(0, r[1] - f.size - 4) if r[1] > f.size + 4 else r[1] + 2
        tb = d.textbbox((tx, ty), label, font=f)
        d.rectangle([tb[0] - 2, tb[1] - 1, tb[2] + 2, tb[3] + 1], fill=(0, 0, 0))
        d.text((tx, ty), label, fill=c, font=f)
    head = 40
    sheet = Image.new("RGB", (tw * 2 + 20, th + head), (255, 255, 255))
    sheet.paste(left, (0, head))
    sheet.paste(right, (tw + 20, head))
    dh = ImageDraw.Draw(sheet)
    fh = _font(22)
    dh.text((6, 8), f"{title} – original with boxes ({len(boxes)})", fill=(0, 0, 0), font=fh)
    dh.text((tw + 26, 8), "blurred copy (what would be uploaded)", fill=(0, 0, 0), font=fh)
    return sheet


def read_previous(prev_dir: Path) -> dict:
    """Reviewer cells of an older run: {(photo, box id): verdict}, boxes {(photo, id): (category, box)},
    the (missed?) cell per photo and the bold note lines of the header. Read only."""
    prev_dir = Path(prev_dir)
    old_doc = json.loads((prev_dir / "boxes.json").read_text(encoding="utf-8"))
    old_boxes = {(n, b["id"]): (b["category"], b["box"]) for n, e in old_doc["photos"].items()
                 for b in e.get("boxes", [])}
    verdicts, missed, notes, photo = {}, {}, [], None
    for line in (prev_dir / "REVIEW.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            photo = line[3:].strip()
        elif photo is None and line.startswith("**"):
            notes.append(line)
        elif photo and line.startswith("| ") and not line.startswith("| Box ") and not line.startswith("|---"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 5:
                if cells[0] == "(missed?)":
                    missed[photo] = cells[4]
                elif cells[0] not in ("–", ""):
                    verdicts[(photo, cells[0])] = cells[4]
                else:
                    verdicts[(photo, "–")] = cells[4]
    return {"verdicts": verdicts, "missed": missed, "notes": notes, "boxes": old_boxes}


def _cell(prev, rnd, photo, b) -> str:
    if not prev:
        return ""
    key = (photo, b["id"])
    old = prev["boxes"].get(key)
    earlier = prev["verdicts"].get(key, "")
    if old is None:
        return f"{rnd}: new box – to check"
    if old != (b["category"], b["box"]):
        was = f"was {old[0]} {old[1]}" if old[0] != b["category"] else f"was {old[1]}"
        return f"{rnd}: changed ({was}) – to check; earlier: {earlier}"
    return earlier


def review_md(doc: dict, sheets_rel: str, report: dict, prev: dict | None = None, rnd: str = "r2") -> str:
    lines = [
        "# T-026 blur review – bench photos (D-184)",
        "",
        f"Made {report['date']} by scripts/bench_blur.py. Local only: never in git, never shared outside this PC.",
        "Each sheet: left = original with the blur boxes drawn and labelled, right = the blurred copy that would be",
        "uploaded (EXIF / GPS removed). Please fill the last column per box (OK / missed / too much) and add a row for",
        "anything missed. Upload stays refused until `review.status` in the box file is set to `passed`.",
        "",
        "Categories: " + "; ".join(f"`{k}` = {v}" for k, v in CATEGORIES.items()),
        "",
        f"Originals unchanged (sha256 before = after): {report['originals_unchanged']}/{len(report['photos'])}",
        "",
    ]
    if prev:
        lines += [f"Round {rnd}: reviewers' column and notes carried over from the earlier run; rows marked "
                  f"\"{rnd}\" are new or changed and need a new look.", ""]
        lines += [*prev["notes"], ""] if prev["notes"] else []
    for name, entry in doc["photos"].items():
        boxes = entry.get("boxes", [])
        lines += [f"## {name}", "",
                  f"Sheet: [{sheets_rel}/{Path(name).stem}_sheet.jpg]({sheets_rel}/{Path(name).stem}_sheet.jpg) · "
                  f"boxes: {len(boxes)}"]
        if entry.get("unsure"):
            lines.append(f"Unsure: {entry['unsure']}")
        if entry.get("not_boxed"):
            lines.append(f"Seen, not boxed: {entry['not_boxed']}")
        if entry.get("score_note"):
            lines.append(f"Scoring note: {entry['score_note']}")
        if entry.get("changes"):
            lines.append(f"Changes: {entry['changes']}")
        lines.append("")
        lines += ["| Box | Category | [x, y, w, h] | What | OK / missed / too much |", "|---|---|---|---|---|"]
        for b in boxes:
            lines.append(f"| {b['id']} | {b['category']} | {b['box']} | {b.get('note', '')} | "
                         f"{_cell(prev, rnd, name, b)} |")
        if not boxes:
            lines.append(f"| – | – | – | no personal data seen | {(prev or {}).get('verdicts', {}).get((name, '–'), '')} |")
        if prev:
            removed = [i for (n, i) in prev["boxes"] if n == name and i not in {b["id"] for b in boxes}]
            for i in removed:
                lines.append(f"| {i} | – | – | removed in {rnd} | {rnd}: removed – to check |")
        lines += [f"| (missed?) | | | | {(prev or {}).get('missed', {}).get(name, '')} |", ""]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- run
def check_out_dir(out: Path, images: Path) -> None:
    """New / empty folder (only the box file and the reviewer's grid views may be there already), not the photo
    folder or inside it, and git-ignored when it sits inside a git work tree."""
    out, images = out.resolve(), images.resolve()
    if out == images or images in out.parents:
        raise Refused("the output folder must not be the photo folder or inside it")
    if out.exists():
        extra = [p.name for p in out.iterdir() if p.name not in ("boxes.json", "work_grid")]
        if extra:
            raise Refused(f"the output folder is not new / empty ({len(extra)} entries) – a run never writes into an "
                          "older run's folder")
    anchor = out
    while not anchor.exists():
        anchor = anchor.parent
    inside = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=str(anchor),
                            capture_output=True, text=True)
    if inside.returncode == 0 and inside.stdout.strip() == "true":
        probe = out / "REVIEW.md"                    # not a .jpg: *.jpg alone is ignored everywhere
        ignored = subprocess.run(["git", "check-ignore", "-q", str(probe)], cwd=str(anchor), capture_output=True)
        if ignored.returncode != 0:
            raise Refused("the output folder is inside a git work tree and not git-ignored – refused "
                          "(photos never in git)")


def run(images: Path, boxes_path: Path, out: Path, *, out_fn=print, previous: Path | None = None,
        rnd: str = "r2") -> int:
    images, out = Path(images), Path(out)
    try:
        doc = load_boxes(boxes_path)
        check_out_dir(out, images)
        if previous is not None:
            if Path(previous).resolve() == out.resolve():
                raise Refused("--previous must be an older run's folder, not the new one")
            prev = read_previous(Path(previous))
        else:
            prev = None
    except (OSError, ValueError, KeyError) as e:
        out_fn(f"bench blur not run: the older run could not be read ({type(e).__name__})")
        return 2
    except Refused as e:
        out_fn(f"bench blur not run: {e}")
        return 2
    names = sorted(p.name for p in images.iterdir() if p.suffix.lower() in PHOTO_EXT)
    missing = [n for n in names if n not in doc["photos"]]
    extra = [n for n in doc["photos"] if n not in names]
    if missing or extra:
        out_fn(f"bench blur not run: box file and photo folder differ (no entry for {missing}, no photo for {extra})")
        return 2
    before = {n: sha256_file(images / n) for n in names}
    (out / "blurred").mkdir(parents=True, exist_ok=True)
    (out / "sheets").mkdir(parents=True, exist_ok=True)
    report = {"date": date.today().isoformat(), "boxes_sha256": boxes_digest(doc),
              "boxes_sha256_note": "sha256 of boxes.json without its review block (canonical JSON)", "photos": {}}
    for n in names:
        entry = doc["photos"][n]
        rgb = read_rgb(images / n)
        if [rgb.shape[1], rgb.shape[0]] != entry["size"]:
            out_fn(f"bench blur not run: {n} is {rgb.shape[1]}x{rgb.shape[0]}, box file says {entry['size']}")
            return 2
        blurred = blur_image(rgb, entry.get("boxes", []))
        jpeg = encode_clean_jpeg(blurred)
        if has_metadata(jpeg):
            out_fn(f"bench blur not run: {n}: metadata survived the re-encode")
            return 2
        (out / "blurred" / f"{Path(n).stem}.jpg").write_bytes(jpeg)
        make_sheet(rgb, blurred, entry.get("boxes", []), n).save(out / "sheets" / f"{Path(n).stem}_sheet.jpg",
                                                                 quality=88)
        report["photos"][n] = {"boxes": len(entry.get("boxes", [])), "original_sha256_before": before[n],
                               "blurred_file": f"blurred/{Path(n).stem}.jpg", "blurred_sha256": sha256_bytes(jpeg)}
    unchanged = 0
    for n in names:
        after = sha256_file(images / n)
        report["photos"][n]["original_sha256_after"] = after
        unchanged += after == before[n]
    report["originals_unchanged"] = unchanged
    (out / "blur_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    if Path(boxes_path).resolve() != (out / "boxes.json").resolve():
        (out / "boxes.json").write_bytes(Path(boxes_path).read_bytes())
    (out / "REVIEW.md").write_text(review_md(doc, "sheets", report, prev, rnd), encoding="utf-8")
    total = sum(v["boxes"] for v in report["photos"].values())
    out_fn(f"bench blur: {len(names)} photos, {total} boxes, {len(names)} blurred copies + sheets written; "
           f"originals unchanged {unchanged}/{len(names)}")
    return 0 if unchanged == len(names) else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--images", required=True)
    ap.add_argument("--boxes")
    ap.add_argument("--out")
    ap.add_argument("--previous")
    ap.add_argument("--round", default="r2")
    ap.add_argument("--suggest", action="store_true")
    a = ap.parse_args(argv)
    if a.suggest:
        for p in sorted(Path(a.images).iterdir()):
            if p.suffix.lower() in PHOTO_EXT:
                s = suggest_people(read_rgb(p))
                print(f"{p.name}: {len(s)} HOG people suggestions " + json.dumps([x['box'] + [x['weight']] for x in s]))
        return 0
    if not a.boxes or not a.out:
        print("bench blur not run: --boxes and --out are needed")
        return 2
    return run(Path(a.images), Path(a.boxes), Path(a.out), previous=Path(a.previous) if a.previous else None,
               rnd=a.round)


if __name__ == "__main__":
    sys.exit(main())
