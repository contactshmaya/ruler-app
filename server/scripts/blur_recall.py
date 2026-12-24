"""Recall of the provider blur (cloud/privacy_blur.py) against the human-reviewed bench boxes (T-039, T-026 boxes.json).

Local only: the photos are read READ-ONLY (bytes, never re-saved), nothing is uploaded, nothing is drawn or saved.
Prints numbers and photo file names only (never boxes as pictures, never pixels).

    .venv/Scripts/python scripts/blur_recall.py --images <photo dir> --boxes <boxes.json>

A human box counts as COVERED when one detector box (after the same padding the blur uses) overlaps it with
IoU ≥ COVER_IOU, or when the blurred area covers ≥ COVER_AREA of it. A detector box with no overlap with any human
box counts as FALSE (blurred for nothing: often a cabinet front, a tile or an appliance; it can hide map detail).
A human box marked `"not_identifying": true` (D-215, owner 2026-12-22: a fragment nobody can be identified from, e.g. a
strip of clothing cut by the photo's edge) counts as COVERED whatever the detectors do; those boxes are listed
separately ("not identifying: n").
T-072 (D-234: faces only): the person score above is kept unchanged (it still treats a whole padded person box as
blurred). Next to it, a FACE/HEAD score measures what the blur now really covers: a human "face" box, or the head of a
human "person" box (privacy_blur.head_region of that box), counts as covered when ≥ COVER_AREA of it lies in the
fully blurred area of `blur_for_provider` (face / head ellipses at full weight, rectangle boxes, busy patches).
Same D-215 rule (not_identifying = covered). Other categories are not in this score.
Exit 0 = done · 2 = refused.
"""
import argparse
import io
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cloud import privacy_blur as PB  # noqa: E402

COVER_IOU = 0.3
COVER_AREA = 0.5
DETECTOR_CATS = ("person", "face", "rect", "patch")
PHOTO_EXT = {".jpg", ".jpeg"}


def read_rgb(path: Path) -> np.ndarray:
    """Decode from bytes (the file is only read); EXIF orientation applied, as in bench_blur.py."""
    from PIL import Image, ImageOps
    im = Image.open(io.BytesIO(Path(path).read_bytes()))
    return np.asarray(ImageOps.exif_transpose(im).convert("RGB")).copy()


def covered_share(box, blurred, W: int, H: int, mask=None) -> float:
    """Share of `box` blurred by the padded boxes `blurred` and the busy-patch `mask` (bool, image size)."""
    x, y, w, h = PB.clip_box(box, W, H)
    if w <= 0 or h <= 0:
        return 0.0
    m = np.zeros((h, w), bool) if mask is None else mask[y:y + h, x:x + w].copy()
    for bx, by, bw, bh in blurred:
        x0, y0 = max(x, bx) - x, max(y, by) - y
        x1, y1 = min(x + w, bx + bw) - x, min(y + h, by + bh) - y
        if x1 > x0 and y1 > y0:
            m[y0:y1, x0:x1] = True
    return float(m.mean())


def score_photo(size, human: list, found: dict) -> dict:
    """human = [{"category", "box"}]; found = privacy_blur.detect() output → per-category covered / total, false."""
    W, H = size
    det = [(k, PB.pad_box(b, W, H)) for k in DETECTOR_CATS if k != "patch" for b in found.get(k, [])]
    blurred = [b for _, b in det]
    mask = found.get("patch_mask")
    det += [("patch", tuple(b)) for b in found.get("patch", [])]           # patch parts: blurred as masks, not boxes
    per, not_ident = {}, 0
    for hb in human:
        c = per.setdefault(hb["category"], [0, 0])
        c[1] += 1
        if hb.get("not_identifying") is True:                          # D-215: covered by the owner's decision
            not_ident += 1
            c[0] += 1
            continue
        hit = any(PB.iou(hb["box"], b) >= COVER_IOU for b in blurred) or \
            covered_share(hb["box"], blurred, W, H, mask) >= COVER_AREA
        c[0] += int(hit)
    false = {k: 0 for k in DETECTOR_CATS}
    for k, b in det:
        if not any(PB.iou(b, hb["box"]) > 0 for hb in human):
            false[k] += 1
    return {"covered": per, "false": false, "detections": {k: len(found.get(k, [])) for k in DETECTOR_CATS},
            "not_identifying": not_ident}


def full_blur_mask(size, found: dict) -> np.ndarray:
    """T-072: the area `blur_for_provider` blurs at full strength for this `detect()` result (bool, image size)."""
    W, H = size
    m = np.zeros((H, W), bool) if found.get("patch_mask") is None else found["patch_mask"].copy()
    for b in found.get("rect", []):
        x, y, w, h = PB.pad_box(b, W, H)
        m[y:y + h, x:x + w] = True
    return m | (PB.soft_alpha((H, W), PB.soft_ellipses(found, W, H)) >= 1.0)


def face_head_region(hb, W: int, H: int) -> np.ndarray | None:
    """Bool mask of a human face box, or of the head disc of a human person box; None for other categories."""
    m = np.zeros((H, W), bool)
    if hb["category"] == "face":
        x, y, w, h = PB.clip_box(hb["box"], W, H)
        m[y:y + h, x:x + w] = True
    elif hb["category"] == "person":
        e = PB.head_region(tuple(hb["box"]))
        if e is None:
            return m
        x0, y0, x1, y1 = PB.ellipse_bounds(e, W, H)
        if x1 > x0 and y1 > y0:
            cx, cy, rx, ry = e
            xs = (np.arange(x0, x1) + 0.5 - cx) / rx
            ys = (np.arange(y0, y1) + 0.5 - cy) / ry
            m[y0:y1, x0:x1] = xs[None, :] ** 2 + ys[:, None] ** 2 <= 1.0
    else:
        return None
    return m


def face_head_score(size, human: list, found: dict) -> tuple[int, int]:
    """T-072: (covered, total) over the human face boxes and person heads; see the module doc."""
    W, H = size
    full = full_blur_mask(size, found)
    cov = tot = 0
    for hb in human:
        r = face_head_region(hb, W, H)
        if r is None:
            continue
        tot += 1
        if hb.get("not_identifying") is True:
            cov += 1
            continue
        n = int(r.sum())
        cov += int(n > 0 and (full & r).sum() / n >= COVER_AREA)
    return cov, tot


def blurred_share(size, human: list, found: dict) -> tuple[float, float]:
    """(share of the image blurred, share blurred outside every human box)."""
    W, H = size
    m = np.zeros((H, W), bool) if found.get("patch_mask") is None else found["patch_mask"].copy()
    for k in DETECTOR_CATS:
        if k != "patch":
            for b in found.get(k, []):
                x, y, w, h = PB.pad_box(b, W, H)
                m[y:y + h, x:x + w] = True
    hm = np.zeros((H, W), bool)
    for hb in human:
        x, y, w, h = PB.clip_box(hb["box"], W, H)
        hm[y:y + h, x:x + w] = True
    return float(m.mean()), float((m & ~hm).mean())


def run(images: Path, boxes_path: Path, out_fn=print, detect=PB.detect) -> int:
    doc = json.loads(Path(boxes_path).read_text(encoding="utf-8"))
    photos = doc.get("photos") if isinstance(doc, dict) else None
    if not isinstance(photos, dict):
        out_fn("blur recall not run: 'photos' missing in the box file")
        return 2
    total_cov, total_false, total_det, ms = {}, {k: 0 for k in DETECTOR_CATS}, {k: 0 for k in DETECTOR_CATS}, 0
    faces_checked = None
    not_ident = 0
    frac, outside = [], []
    fh_c = fh_t = 0
    for name in sorted(photos):
        p = Path(images) / name
        if Path(name).name != name or Path(name).suffix.lower() not in PHOTO_EXT or not p.is_file():
            out_fn(f"blur recall not run: no photo {name}")
            return 2
        rgb = read_rgb(p)
        size = [rgb.shape[1], rgb.shape[0]]
        if size != photos[name].get("size"):
            out_fn(f"blur recall not run: {name} size differs from the box file")
            return 2
        t0 = time.perf_counter()
        found = detect(rgb)
        ms += int(1000 * (time.perf_counter() - t0))
        faces_checked = found.get("faces_checked")
        r = score_photo(size, photos[name].get("boxes", []), found)
        f, o = blurred_share(size, photos[name].get("boxes", []), found)
        fc, ft = face_head_score(size, photos[name].get("boxes", []), found)
        fh_c, fh_t = fh_c + fc, fh_t + ft
        frac.append(f)
        outside.append(o)
        for cat, (c, t) in r["covered"].items():
            a = total_cov.setdefault(cat, [0, 0])
            a[0] += c
            a[1] += t
        not_ident += r["not_identifying"]
        for k in DETECTOR_CATS:
            total_false[k] += r["false"][k]
            total_det[k] += r["detections"][k]
        cov = " ".join(f"{cat} {c}/{t}" for cat, (c, t) in sorted(r["covered"].items())) or "no human boxes"
        ni = f"; not identifying {r['not_identifying']}" if r["not_identifying"] else ""
        out_fn(f"{name}: covered {cov}; detector boxes {sum(r['detections'].values())} "
               f"(false {sum(r['false'].values())}){ni}")
        if ft:
            out_fn(f"{name}: face/head covered {fc}/{ft}")
    out_fn("")
    out_fn("category | human boxes covered / total")
    for cat, (c, t) in sorted(total_cov.items()):
        out_fn(f"{cat} | {c}/{t}")
    allc, allt = sum(v[0] for v in total_cov.values()), sum(v[1] for v in total_cov.values())
    out_fn(f"all | {allc}/{allt}")
    out_fn(f"not identifying: {not_ident} (counted as covered, D-215)")
    out_fn(f"face/head (T-072, what the blur covers now) | {fh_c}/{fh_t}")
    out_fn("detector | boxes | false (no overlap with any human box)")
    for k in DETECTOR_CATS:
        out_fn(f"{k} | {total_det[k]} | {total_false[k]}")
    out_fn(f"blurred share of the image: mean {100 * sum(frac) / max(1, len(frac)):.1f} %, max {100 * max(frac or [0]):.1f} %; "
           f"outside every human box: mean {100 * sum(outside) / max(1, len(outside)):.1f} %")
    out_fn(f"photos {len(photos)}, detector time {ms} ms total, faces_checked={faces_checked}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--images", required=True)
    ap.add_argument("--boxes", required=True)
    a = ap.parse_args(argv)
    return run(Path(a.images), Path(a.boxes))


if __name__ == "__main__":
    sys.exit(main())
