"""Blur personal data before a photo goes to the AI provider (T-039, D-184, D-209). OpenCV only, local, no downloads.

`blur_for_provider(rgb)` returns a blurred COPY of the work image, the same size (so the provider's map coordinates
still match the work image), and a `BlurReport` with counts per category and the time in ms – never image bytes.
The stored photo and the editor image are never touched. `cloud/ai_provider.py` sends only this copy, and sends
nothing when this module raises (fail closed, job reason BLUR_FAILED, $0).

What is found (each box is pixelated and then heavily blurred, `blur_region`, the T-026 bench method):
- people: (T-039c) the YOLOX-S object detector (`cv2.dnn`, model `server/models/object_detection_yolox_2022nov.onnx` from the official opencv_zoo,
  Apache-2.0, source and hash in `server/models/SOURCES.md`), COCO class "person" only, score ≥ YOLOX_SCORE, own NMS.
  It finds whole bodies with no visible face (a person seen from behind). Like YuNet it ALWAYS runs and fails closed:
  read once (lazily), SHA-256 must equal YOLOX_SHA256, the net is built from those verified bytes; missing / changed /
  unloadable → PersonModelError → BLUR_FAILED, nothing sent, $0. Its boxes are padded by PAD_FRAC. (T-140, owner D-299:
  OpenCV's HOG people detector is gone. On the 26-photo bench it found no real person and 5 objects – a coffee
  machine, a chair, a window, counter items, a chandelier – whose head discs blurred appliance tops; YOLOX finds the
  whole bodies, a person seen from behind included);
- faces (T-039b): the YuNet face detector (`cv2.FaceDetectorYN`, model `server/models/face_detection_yunet_2023mar.onnx`
  from the official opencv_zoo, MIT, source and hash in `server/models/SOURCES.md`). It ALWAYS runs: the model file is
  read once (lazily), its SHA-256 must equal YUNET_SHA256, and the detector is built from those verified bytes (no
  second read of the path). A missing file, a different hash or a load error raises FaceModelError, so the provider
  sends nothing (BLUR_FAILED, $0) – in every environment; only a test that injects a fake detector skips the model.
  It runs in YUNET_SIDES passes: the work image at up to 2016 px (faces from about 10 px) and a small copy (faces
  that fill a large part of a close-up photo). Each face box is grown by FACE_PAD_FRAC (hair, ears, chin) and then,
  like every box, by PAD_FRAC. Plus the Haar cascades (frontal + profile) in `cv2.data.haarcascades` ONLY IF the
  installed wheel has them; the pinned opencv-contrib-python-headless 5.0.0.93 ships none (its `cv2/data/` holds
  only `__init__.py`);
- (T-140 C, owner D-304) a colour check on each YuNet face (FACE_COLOUR_CHECK, see below);
- rectangle candidates for framed or printed photos, papers / bills and screens (see the heuristics below);
- (removed, T-117 / owner D-270) busy patches: a grid step that blurred every cell full of fine detail. It covered
  93-100 % of most base fronts' top edges (T-114) and large parts of counters and windows (T-075). No replacement:
  what the rectangle step misses stays visible; the carpenter's photo step asks the homeowner to put away identifying
  items instead.

Rectangle heuristics (kitchens are full of rectangles: cabinet fronts, tiles, appliance doors). A candidate is a
closed edge outline whose bounding box it fills well (RECT_MIN_FILL), and it is kept only when ALL hold:
1. SMALL: its area is between RECT_MIN_AREA_FRAC and RECT_MAX_AREA_FRAC of the image (a cabinet front is larger than
   the maximum in a normal kitchen photo; a stray speck is below the minimum), and its sides are not too thin
   (RECT_MAX_ASPECT);
2. BUSY INSIDE: the inner part (RECT_INNER_MARGIN cut off each side, so the frame itself is not counted) has a grey
   level spread ≥ RECT_MIN_INNER_STD and an edge density ≥ RECT_MIN_INNER_EDGES (photos, print, handwriting, a lit
   screen) – a front, a tile or a plain appliance door is uniform inside;
3. PLAINER AROUND: the edge density inside is ≥ RECT_INNER_VS_RING times the density of a ring around the box
   (RECT_RING_FRAC of its size), so a patch of busy texture (a tiled wall, a dish rack) is not taken as a photo.
Boxes are grown by PAD_FRAC before blurring (a photo's edge or a person's arm is not left sharp).

Face colour check (T-140 C, owner D-304; switch FACE_COLOUR_CHECK, a non-secret setting in code, ON). YuNet also
finds drawn faces (chef figures on tiles: scores 0.66-0.87, as high as real faces 0.60-0.90, so no score separates
them) and objects (a pot). A YuNet face whose raw box lies at least FACE_HELD_SHARE inside a found frame (rectangle
step) or a found person (YOLOX) is kept unchecked. Any other face is checked on its core (the raw box less FACE_CORE
on each side): it is dropped as art / an object when its share of skin-coloured pixels (YCrCb box FACE_SKIN_CR x
FACE_SKIN_CB) is below FACE_SKIN_MIN OR its mean HSV saturation is below FACE_SAT_MIN. Bench (26 photos, T-140): no
real face lost, all 8 drawn chef figures and the pot dropped. KNOWN RISK (owner informed, tests in
tests/test_blur_objects_t140.py): a black-and-white photo of a person whose frame the rectangle step misses, and a
dim, colour-poor real face whose body YOLOX misses, lose their blur (a sepia photo and a dim warm-lit face keep it). FACE_COLOUR_CHECK = False gives the blur as it
was before T-140 C, exactly. The YuNet score threshold is unchanged.

Faces and people: soft, fitted face / head blur only (T-072, owner decision D-234: "blur the faces, not whole
people"). The detectors are unchanged and `detect()` still returns the whole person boxes (every check that uses
person detection keeps it). Only what `blur_for_provider` blurs for them changed:
- each face box (YuNet / Haar, grown by FACE_PAD_FRAC only, T-117 r3; a box cut by the photo's edge is extended past
  it, `beyond_edges`) → the ellipse inscribed in it, radii × FACE_ELLIPSE_GROW; the detector's raw box lies wholly
  inside (its corners at 0.94 of the radius);
- each person box (YOLOX, grown by PAD_FRAC) → its head (`head_region`): a disc at the top of an upright box,
  generous on purpose (when unsure, more of the head, never the whole body); a box wider than tall (crouching, lying,
  cut by the photo's edge) has no known head position, so the ellipse around the whole box is blurred;
- the ellipse is blurred at full strength (the same irreversible `blur_region`), and a soft edge (SOFT_FEATHER_FRAC)
  fades the blur out OUTSIDE it, so the fitted area itself is never only partly blurred.
- T-072 r2 (CTO): a person whose own face is found gets the face blur only; the head disc is the fallback for a
  person with no face found (top ~25 % of the box, HEAD_MIN_H_FRAC). r3 (Vera F1): "his own face" = a face centred in
  his head square (r4: ≥ FACE_AT_HEAD_OVERLAP of the face box inside it, its centre in the inner part), of a head's size,
  each face for one person only; any other face in his box or beside his head (a child held in front, a second
  person's face next to his, a print, a false hit) leaves his head blur on. When in doubt, the head is blurred;
- T-072 r2 (owner's eye): framed / printed photos, papers, screens (rectangles) are blurred softly over the WHOLE
  padded box (`blur_soft_boxes`: full strength inside, soft fade outside), so a printed face no model finds is covered
  when its frame is found.
- T-117 (owner D-270): only faces (head discs for a person with no face found), framed / printed pictures and papers
  (the rectangle step, which also takes screens) are blurred; the busy-patch step is gone. Size caps
  (CAP_ONE_FRAC, CAP_TOTAL_FRAC) apply to picture / paper boxes only, against their own area: boxes past them are
  dropped. A face or head is always blurred, whatever its size, and never counts toward the caps. Never a wide blur.
"""
import hashlib
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

# -- people (YOLOX-S, T-039c; always runs, fail closed)
YOLOX_PATH = Path(__file__).resolve().parent.parent / "models" / "object_detection_yolox_2022nov.onnx"
YOLOX_SHA256 = "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"   # opencv_zoo, 35,858,002 bytes
YOLOX_SIDE = 640               # the model's fixed square input (letterboxed, pad value YOLOX_PAD)
YOLOX_PAD = 114
YOLOX_STRIDES = (8, 16, 32)
YOLOX_PERSON = 0               # COCO class index of "person"
YOLOX_SCORE = 0.3              # objectness × person score; bench (T-039 options, 2026-12-22): real people 0.79–0.94,
                               # 0 false person boxes on 16 photos even at 0.25
YOLOX_NMS = 0.45               # duplicate suppression (IoU) among the person boxes

# -- faces (YuNet, T-039b; always runs, fail closed)
YUNET_PATH = Path(__file__).resolve().parent.parent / "models" / "face_detection_yunet_2023mar.onnx"
YUNET_SHA256 = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"   # opencv_zoo, 232,589 bytes
YUNET_SIDES = (2016, 640)      # long side of each pass: the full work image (small faces) + a small copy (close faces)
YUNET_SCORE = 0.6              # lower than the zoo demo's 0.9: a missed face costs privacy, a false one only some blur
YUNET_NMS = 0.3                # YuNet's own duplicate suppression (IoU)
YUNET_TOP_K = 5000
FACE_PAD_FRAC = 0.25           # a face box covers eyes to chin; grow it by this share on every side (hair, ears)

# -- face colour check (T-140 C, owner D-304). Switch: True = on (owner's yes 2026-12-27), False = the blur as before.
FACE_COLOUR_CHECK = True
FACE_HELD_SHARE = 0.5          # a face with >= this share of its raw box inside a found frame / person is not checked
FACE_CORE = 0.2                # the checked core: the raw face box less this share on each side (eyes, nose, cheeks)
FACE_SKIN_CR = (135, 180)      # skin colour box in YCrCb (OpenCV 8-bit), Cr range ...
FACE_SKIN_CB = (85, 135)       # ... and Cb range
FACE_SKIN_MIN = 0.5            # skin share of the core below this = not a face (bench: real >= 0.97, art 0-0.75)
FACE_SAT_MIN = 40.0            # mean HSV saturation (0-255) of the core below this = not a face (bench: real >= 54)

# -- faces (Haar, only if the wheel ships the files)
FACE_CASCADES = ("haarcascade_frontalface_default.xml", "haarcascade_profileface.xml")
FACE_WORK_SIDE = 1200
FACE_MIN_NEIGHBORS = 5
FACE_MIN_SIZE_FRAC = 0.02      # smallest face side, share of the work image's long side

# -- rectangles (framed / printed photos, papers, screens)
RECT_WORK_SIDE = 1200          # long side the rectangle step runs at
RECT_CANNY = (50, 150)         # edge thresholds
RECT_MIN_AREA_FRAC = 0.0006    # ≥ 0.06 % of the image (a fridge magnet photo, a phone)
RECT_MAX_AREA_FRAC = 0.03      # ≤ 3 % of the image (a cabinet front is larger)
RECT_MAX_ASPECT = 6.0          # long side / short side
RECT_MIN_FILL = 0.80           # outline's hull area / its bounding box area (rectangle-like)
RECT_INNER_MARGIN = 0.12       # cut off each side before measuring the inside (the frame)
RECT_MIN_INNER_STD = 22.0      # grey-level standard deviation inside (0–255)
RECT_MIN_INNER_EDGES = 0.05    # share of edge pixels inside
RECT_RING_FRAC = 0.30          # ring width around the box, share of the box's short side
RECT_INNER_VS_RING = 1.6       # inside edge density ≥ this × the ring's
RECT_MAX_KEPT = 60             # more than this = a busy wall pattern, keep the busiest ones only

# -- size caps (T-117, owner D-270: "don't cover any large portions"). Area = the FULLY blurred pixels (the soft fade
#    outside is not counted), as a share of the photo.
CAP_ONE_FRAC = 0.04            # any one picture / paper box ≤ 4 % of the photo
CAP_TOTAL_FRAC = 0.08          # picture / paper boxes together ≤ 8 % of the photo (their own budget)
# Faces and heads are ALWAYS blurred, whatever their size, and do NOT count toward these caps (CTO, T-117 r3: false
# faces used up the budget and a real framed collage went unblurred). Boxes over CAP_ONE_FRAC are dropped; past
# CAP_TOTAL_FRAC the remaining boxes are dropped, smallest kept first (papers, photos and bills are small). Never a wide
# blur instead.

# -- soft face / head blur (T-072, D-234)
FACE_ELLIPSE_GROW = 1.0        # face ellipse radii / the face box's half sides. T-117 r3 (CTO): the face box (YuNet's
                               # box + FACE_PAD_FRAC) and no more, so a false face (a clock, a tile) costs little; the raw
                               # detector box still lies wholly inside (its corners at 0.94 of the radius). Was 1.15 + PAD_FRAC.
FACE_EDGE_GROW = 1.15          # a face cut by the photo's edge keeps the old fit (PAD_FRAC + this grow): there the
                               # extended box no longer holds the raw box in its middle, and the tight fit left 3 % of a
                               # corner face uncovered (T-072 test)
                               # stay covered (web148 review: the inscribed ellipse left 4 % of a face box's corners)
HEAD_MIN_W_FRAC = 0.5         # head estimate side ≥ this share of the person box width (shoulders ≈ 2 head widths)
HEAD_MIN_H_FRAC = 0.25         # ... and ≥ this share of its height: the top ~25 % of the box (CTO, T-072 r2)
HEAD_RADIUS = 0.75             # head disc radius / estimate side: the disc covers the estimate square's corners
HEAD_WIDE_RATIO = 1.0          # a person box wider than this × its height: the whole box is covered (no known head)
FACE_AT_HEAD_OVERLAP = 0.5     # a face stands in for a head blur only with ≥ this share of its box in his head square
FACE_AT_HEAD_INNER = 0.6       # ... its centre in the middle INNER × INNER part of that square (r4, Vera F2)
FACE_AT_HEAD_MIN = 0.2         # ... and its longer side within [MIN, MAX] × the head estimate side (plausibly his)
FACE_AT_HEAD_MAX = 1.5         # (T-072 r3, Vera F1: any other face in the box no longer cancels his head blur)
SOFT_FEATHER_FRAC = 0.35       # soft edge outside the fully blurred ellipse, share of its smaller radius
SOFT_FEATHER_MIN_PX = 4

PAD_FRAC = 0.06                # grow each box by this share of its size on every side before blurring
NMS_IOU = 0.5                  # duplicate boxes (same object found twice) merge above this overlap


@dataclass(frozen=True)
class BlurReport:
    """Counts and time only (safe to log): never pixels, boxes or bytes."""
    people: int
    faces: int
    rects: int
    patches: int               # always 0 since T-117 (the busy-patch step is gone); kept for the log format
    blurred: int               # boxes blurred after merging duplicates
    ms: int
    faces_checked: bool        # True when the face detector ran (YuNet always runs; without it the blur raises)
    dropped: int = 0           # T-117: picture / paper boxes left out by the size caps
    blurred_ppm: int = 0       # T-117: fully blurred share of the photo, parts per million (an int: safe to log)
    art_faces: int = 0         # T-140 C: YuNet faces dropped by the colour check (0 when FACE_COLOUR_CHECK is off)

    def as_log(self) -> str:
        return (f"people={self.people} faces={self.faces} rects={self.rects} patches={self.patches} blurred={self.blurred} "
                f"faces_checked={int(self.faces_checked)} ms={self.ms} dropped={self.dropped} ppm={self.blurred_ppm} "
                f"art_faces={self.art_faces}")


# ---------------------------------------------------------------- blur (moved here from scripts/bench_blur.py)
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


def blur_boxes(rgb: np.ndarray, boxes) -> np.ndarray:
    """A blurred copy; `boxes` = [x, y, w, h] in image pixels (clipped to the image)."""
    out = rgb.copy()
    H, W = out.shape[:2]
    for b in boxes:
        x, y, w, h = clip_box(b, W, H)
        if w > 0 and h > 0:
            blur_region(out, (x, y, w, h))
    return out


# ---------------------------------------------------------------- box helpers
def clip_box(b, W: int, H: int) -> tuple[int, int, int, int]:
    x0, y0 = max(0, int(round(b[0]))), max(0, int(round(b[1])))
    x1, y1 = min(W, int(round(b[0] + b[2]))), min(H, int(round(b[1] + b[3])))
    return x0, y0, max(0, x1 - x0), max(0, y1 - y0)


def pad_box(b, W: int, H: int, frac: float = PAD_FRAC) -> tuple[int, int, int, int]:
    x, y, w, h = b
    dx, dy = w * frac, h * frac
    return clip_box((x - dx, y - dy, w + 2 * dx, h + 2 * dy), W, H)


def iou(a, b) -> float:
    ax1, ay1, bx1, by1 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw, ih = max(0, min(ax1, bx1) - max(a[0], b[0])), max(0, min(ay1, by1) - max(a[1], b[1]))
    inter = iw * ih
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0.0


def merge_duplicates(boxes, thr: float = NMS_IOU) -> list:
    """Largest first; a box overlapping an already kept one above `thr` (IoU) is dropped."""
    kept = []
    for b in sorted(boxes, key=lambda b: b[2] * b[3], reverse=True):
        if all(iou(b, k) <= thr for k in kept):
            kept.append(b)
    return kept


def _scaled(gray: np.ndarray, side: int) -> tuple[np.ndarray, float]:
    h, w = gray.shape[:2]
    s = min(1.0, side / max(h, w))
    if s < 1.0:
        gray = cv2.resize(gray, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_AREA)
    return gray, s


def _unscale(b, s: float) -> tuple[int, int, int, int]:
    return tuple(int(round(v / s)) for v in b)


# ---------------------------------------------------------------- detectors
def face_cascades() -> list:
    """The cascades the installed wheel ships (an empty list in opencv-contrib-python-headless 5.0.0.93)."""
    base = getattr(getattr(cv2, "data", None), "haarcascades", "") or ""
    found = []
    for name in FACE_CASCADES:
        p = os.path.join(base, name)
        if base and os.path.isfile(p):
            c = cv2.CascadeClassifier(p)
            if not c.empty():
                found.append(c)
    return found


_FACES = None


def find_faces(gray: np.ndarray) -> tuple[list, bool]:
    global _FACES
    if _FACES is None:
        _FACES = face_cascades()
    if not _FACES:
        return [], False
    small, s = _scaled(gray, FACE_WORK_SIDE)
    m = max(12, int(FACE_MIN_SIZE_FRAC * max(small.shape[:2])))
    out = []
    for c in _FACES:
        for r in c.detectMultiScale(small, scaleFactor=1.1, minNeighbors=FACE_MIN_NEIGHBORS, minSize=(m, m)):
            out.append(_unscale(r, s))
    H, W = gray.shape[:2]                     # T-117 r3: grown like YuNet's boxes (the face blur adds no more padding)
    return merge_duplicates([pad_box(b, W, H, FACE_PAD_FRAC) for b in out]), True


class FaceModelError(RuntimeError):
    """The YuNet model is missing, has a different SHA-256 or does not load: the blur fails closed (BLUR_FAILED)."""


_YUNET = None                  # the detector, built once from the verified model bytes
_YUNET_LOCK = threading.Lock()  # one detector object: setInputSize + detect must not interleave between threads


def load_yunet(path=None, sha256: str = YUNET_SHA256):
    """The YuNet detector, from the model file only if its SHA-256 matches `sha256`. Cached after the first good load
    (of the default path); raises FaceModelError otherwise (nothing cached, so a fixed file works on the next call)."""
    global _YUNET
    if path is None and _YUNET is not None:
        return _YUNET
    if not hasattr(cv2, "FaceDetectorYN"):
        raise FaceModelError("this OpenCV has no FaceDetectorYN")
    p = Path(path or YUNET_PATH)
    try:
        data = p.read_bytes()
    except OSError:
        raise FaceModelError("face model file missing") from None
    if hashlib.sha256(data).hexdigest() != sha256:
        raise FaceModelError("face model SHA-256 does not match the pinned value")
    try:
        det = cv2.FaceDetectorYN.create("onnx", np.frombuffer(data, np.uint8), np.zeros(0, np.uint8), (320, 320),
                                        YUNET_SCORE, YUNET_NMS, YUNET_TOP_K)
    except cv2.error:
        raise FaceModelError("face model does not load") from None
    if path is None:
        _YUNET = det
    return det


def yunet_boxes(det, bgr: np.ndarray) -> list:
    """Raw YuNet face boxes [x, y, w, h] (image pixels) over the YUNET_SIDES passes, duplicates merged."""
    H, W = bgr.shape[:2]
    out, done = [], set()
    for side in YUNET_SIDES:
        s = min(1.0, side / max(H, W))
        w, h = max(1, int(round(W * s))), max(1, int(round(H * s)))
        if (w, h) in done or min(w, h) < 32:
            continue
        done.add((w, h))
        img = bgr if s == 1.0 else cv2.resize(bgr, (w, h), interpolation=cv2.INTER_AREA)
        with _YUNET_LOCK:
            det.setInputSize((w, h))
            _n, faces = det.detect(img)
        for f in faces if faces is not None else []:
            out.append(tuple(int(round(v)) for v in (f[0] / s, f[1] / s, f[2] / s, f[3] / s)))
    return merge_duplicates([b for b in out if b[2] > 0 and b[3] > 0])


def find_faces_yunet(rgb: np.ndarray) -> list:
    """Face boxes, each grown by FACE_PAD_FRAC (clipped to the image). Raises FaceModelError without the verified
    model. Tests may replace this function with a fake; nothing else skips it."""
    det = load_yunet()
    H, W = rgb.shape[:2]
    return [pad_box(b, W, H, FACE_PAD_FRAC) for b in yunet_boxes(det, cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))]


# ---------------------------------------------------------------- face colour check (T-140 C, owner D-304)
def raw_face_box(b) -> tuple[float, float, float, float]:
    """The detector's raw box inside a face box grown by FACE_PAD_FRAC (same centre)."""
    x, y, w, h = b
    k = 1.0 + 2.0 * FACE_PAD_FRAC
    rw, rh = w / k, h / k
    return (x + (w - rw) / 2.0, y + (h - rh) / 2.0, rw, rh)


def share_inside(a, b) -> float:
    """The share of box a's area that lies inside box b."""
    ix = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    return ix * iy / a[2] / a[3] if a[2] > 0 and a[3] > 0 else 0.0


def face_colour(rgb: np.ndarray, raw) -> tuple[float, float]:
    """(skin share, mean HSV saturation) of the core of a raw face box (FACE_CORE cut off each side)."""
    x, y, w, h = raw
    H, W = rgb.shape[:2]
    x0, y0 = max(0, int(x + FACE_CORE * w)), max(0, int(y + FACE_CORE * h))
    x1, y1 = min(W, int(x + (1.0 - FACE_CORE) * w)), min(H, int(y + (1.0 - FACE_CORE) * h))
    roi = np.ascontiguousarray(rgb[y0:max(y0, y1), x0:max(x0, x1)])
    if roi.size == 0:
        return 1.0, 255.0                                   # nothing to measure: keep the face (fail safe)
    ycc = cv2.cvtColor(roi, cv2.COLOR_RGB2YCrCb)
    cr, cb = ycc[..., 1], ycc[..., 2]
    skin = ((cr >= FACE_SKIN_CR[0]) & (cr <= FACE_SKIN_CR[1]) & (cb >= FACE_SKIN_CB[0]) & (cb <= FACE_SKIN_CB[1]))
    return float(skin.mean()), float(cv2.cvtColor(roi, cv2.COLOR_RGB2HSV)[..., 1].mean())


def face_is_art(rgb: np.ndarray, face, rects, people) -> bool:
    """True = drop this YuNet face (a padded box): not held by a found frame / person, and its core has too little
    skin colour (< FACE_SKIN_MIN) or too little colour at all (saturation < FACE_SAT_MIN)."""
    raw = raw_face_box(face)
    if raw[2] <= 0 or raw[3] <= 0:
        return False
    if any(share_inside(raw, q) >= FACE_HELD_SHARE for q in list(rects) + list(people)):
        return False
    skin, sat = face_colour(rgb, raw)
    return skin < FACE_SKIN_MIN or sat < FACE_SAT_MIN


class PersonModelError(RuntimeError):
    """The YOLOX model is missing, has a different SHA-256 or does not load: the blur fails closed (BLUR_FAILED)."""


_YOLOX = None                  # the net, built once from the verified model bytes
_YOLOX_LOCK = threading.Lock()  # one net object: setInput + forward must not interleave between threads
_YOLOX_GRID = None             # (grid cell xy, stride) per output row, built once


def load_yolox(path=None, sha256: str = YOLOX_SHA256):
    """The YOLOX-S net, from the model file only if its SHA-256 matches `sha256`. Cached after the first good load
    (of the default path); raises PersonModelError otherwise (nothing cached, so a fixed file works on the next call)."""
    global _YOLOX
    if path is None and _YOLOX is not None:
        return _YOLOX
    p = Path(path or YOLOX_PATH)
    try:
        data = p.read_bytes()
    except OSError:
        raise PersonModelError("person model file missing") from None
    if hashlib.sha256(data).hexdigest() != sha256:
        raise PersonModelError("person model SHA-256 does not match the pinned value")
    try:
        net = cv2.dnn.readNetFromONNX(np.frombuffer(data, np.uint8))
        if net is None or net.empty():
            raise PersonModelError("person model does not load")
    except cv2.error:
        raise PersonModelError("person model does not load") from None
    if path is None:
        _YOLOX = net
    return net


def _yolox_grid() -> tuple[np.ndarray, np.ndarray]:
    global _YOLOX_GRID
    if _YOLOX_GRID is None:
        g, st = [], []
        for s in YOLOX_STRIDES:
            n = YOLOX_SIDE // s
            xv, yv = np.meshgrid(np.arange(n), np.arange(n))
            g.append(np.stack((xv, yv), 2).reshape(-1, 2))
            st.append(np.full((n * n, 1), s))
        _YOLOX_GRID = (np.concatenate(g).astype(np.float32), np.concatenate(st).astype(np.float32))
    return _YOLOX_GRID


def yolox_boxes(net, rgb: np.ndarray, score: float = YOLOX_SCORE) -> list:
    """Person boxes [x, y, w, h] (image pixels), score ≥ `score`, after NMS. One 640 px letterboxed pass in BGR order
    (as the zoo model expects; RGB measured worse on the bench)."""
    H, W = rgb.shape[:2]
    r = min(YOLOX_SIDE / H, YOLOX_SIDE / W)
    w, h = max(1, int(W * r)), max(1, int(H * r))
    inp = np.full((YOLOX_SIDE, YOLOX_SIDE, 3), YOLOX_PAD, np.uint8)
    inp[:h, :w] = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), (w, h), interpolation=cv2.INTER_LINEAR)
    blob = np.ascontiguousarray(np.transpose(inp, (2, 0, 1))[None].astype(np.float32))
    with _YOLOX_LOCK:
        net.setInput(blob)
        out = net.forward(net.getUnconnectedOutLayersNames())[0][0]
    grid, strides = _yolox_grid()
    sc = out[:, 4] * out[:, 5 + YOLOX_PERSON]                             # objectness × person
    keep = sc >= score
    if not keep.any():
        return []
    o, s, g, st = out[keep], sc[keep], grid[keep], strides[keep]
    xy = (o[:, :2] + g) * st
    wh = np.exp(o[:, 2:4]) * st
    b = np.concatenate([xy - wh / 2, wh], 1) / r
    idx = cv2.dnn.NMSBoxes(b.tolist(), s.tolist(), score, YOLOX_NMS)
    boxes = [clip_box(tuple(float(v) for v in b[i]), W, H) for i in np.array(idx).flatten()]
    return [bx for bx in boxes if bx[2] > 0 and bx[3] > 0]


def find_people_yolox(rgb: np.ndarray) -> list:
    """Person boxes from YOLOX (padded later with every box). Raises PersonModelError without the verified model.
    Tests may replace this function with a fake; nothing else skips it."""
    return yolox_boxes(load_yolox(), rgb)


def _edge_density(edges: np.ndarray, x0, y0, x1, y1) -> float:
    roi = edges[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
    return float(roi.mean()) / 255.0 if roi.size else 0.0


def rect_content_ok(gray: np.ndarray, edges: np.ndarray, box) -> tuple[bool, float]:
    """Rules 2 + 3 of the module doc on one box (work-image pixels) → (keep?, inside edge density)."""
    x, y, w, h = box
    H, W = gray.shape[:2]
    mx, my = int(w * RECT_INNER_MARGIN), int(h * RECT_INNER_MARGIN)
    ix0, iy0, ix1, iy1 = x + mx, y + my, x + w - mx, y + h - my
    if ix1 - ix0 < 3 or iy1 - iy0 < 3:
        return False, 0.0
    inner = gray[iy0:iy1, ix0:ix1]
    if float(inner.std()) < RECT_MIN_INNER_STD:
        return False, 0.0
    d_in = _edge_density(edges, ix0, iy0, ix1, iy1)
    if d_in < RECT_MIN_INNER_EDGES:
        return False, d_in
    r = max(2, int(RECT_RING_FRAC * min(w, h)))
    ox0, oy0, ox1, oy1 = max(0, x - r), max(0, y - r), min(W, x + w + r), min(H, y + h + r)
    outer = edges[oy0:oy1, ox0:ox1].astype(np.float64)
    tot = outer.sum() - edges[y:y + h, x:x + w].astype(np.float64).sum()
    n = outer.size - w * h
    if n <= 0:                                  # the box fills the whole image region: no ring to compare with
        return False, d_in
    d_ring = tot / 255.0 / n
    return d_in >= RECT_INNER_VS_RING * d_ring, d_in


def find_rects(gray: np.ndarray) -> list:
    small, s = _scaled(gray, RECT_WORK_SIDE)
    H, W = small.shape[:2]
    area = float(H * W)
    edges = cv2.Canny(cv2.GaussianBlur(small, (3, 3), 0), *RECT_CANNY)
    closed = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
    contours, _ = cv2.findContours(closed, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    cands = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        a = w * h
        if not (RECT_MIN_AREA_FRAC * area <= a <= RECT_MAX_AREA_FRAC * area):
            continue
        if max(w, h) > RECT_MAX_ASPECT * max(1, min(w, h)):
            continue
        hull = cv2.convexHull(c)
        if cv2.contourArea(hull) < RECT_MIN_FILL * a:
            continue
        ok, d_in = rect_content_ok(small, edges, (x, y, w, h))
        if ok:
            cands.append(((x, y, w, h), d_in))
    cands.sort(key=lambda t: t[1], reverse=True)
    kept = merge_duplicates([b for b, _ in cands[:RECT_MAX_KEPT]])
    return [_unscale(b, s) for b in kept]


# ---------------------------------------------------------------- soft face / head blur (T-072, D-234)
def face_ellipse(b) -> tuple[float, float, float, float] | None:
    """(cx, cy, rx, ry): the ellipse inscribed in a (padded) face box, radii grown by FACE_ELLIPSE_GROW."""
    x, y, w, h = b
    if w <= 0 or h <= 0:
        return None
    return (x + w / 2.0, y + h / 2.0, FACE_ELLIPSE_GROW * w / 2.0, FACE_ELLIPSE_GROW * h / 2.0)


def head_region(b) -> tuple[float, float, float, float] | None:
    """(cx, cy, rx, ry) of the fully blurred ellipse for one (padded) person box: the head disc at the top of an
    upright box (side s = max(HEAD_MIN_W_FRAC × w, HEAD_MIN_H_FRAC × h), at most the box's sides; radius
    HEAD_RADIUS × s, so it reaches a little above the box's top and covers the s × s square's corners), or, for a box
    wider than HEAD_WIDE_RATIO × its height, the ellipse through the box's corners (the whole box)."""
    x, y, w, h = b
    if w <= 0 or h <= 0:
        return None
    if w > HEAD_WIDE_RATIO * h:
        return (x + w / 2.0, y + h / 2.0, w / 2.0 * np.sqrt(2.0), h / 2.0 * np.sqrt(2.0))
    s = min(max(HEAD_MIN_W_FRAC * w, HEAD_MIN_H_FRAC * h), w, h)
    r = HEAD_RADIUS * s
    return (x + w / 2.0, y + s / 2.0, r, r)


def feather_px(e) -> int:
    return max(SOFT_FEATHER_MIN_PX, int(np.ceil(SOFT_FEATHER_FRAC * min(e[2], e[3]))))


def ellipse_alpha(e, x0: int, y0: int, w: int, h: int) -> np.ndarray:
    """Blur weight on the pixel grid [x0, x0 + w) × [y0, y0 + h): exactly 1.0 for every pixel whose centre is inside
    the ellipse, fading linearly to 0 over feather_px(e) outside it (distance measured along the ellipse's normal,
    approximated by the radial scale), float32."""
    cx, cy, rx, ry = e
    xs = (np.arange(x0, x0 + w, dtype=np.float64) + 0.5 - cx) / rx
    ys = (np.arange(y0, y0 + h, dtype=np.float64) + 0.5 - cy) / ry
    d = np.sqrt(xs[None, :] ** 2 + ys[:, None] ** 2)                    # 1.0 on the ellipse
    out_px = (d - 1.0) * min(rx, ry)                                      # ≤ the real distance outside: never thinner
    a = 1.0 - np.clip(out_px / feather_px(e), 0.0, 1.0)
    a[d <= 1.0] = 1.0
    return a.astype(np.float32)


def soft_alpha(shape, ellipses) -> np.ndarray:
    """The combined blur weight (max over the ellipses) for an image of `shape` (tests and the review tool)."""
    H, W = shape[:2]
    A = np.zeros((H, W), np.float32)
    for e in ellipses:
        x0, y0, x1, y1 = ellipse_bounds(e, W, H)
        if x1 > x0 and y1 > y0:
            A[y0:y1, x0:x1] = np.maximum(A[y0:y1, x0:x1], ellipse_alpha(e, x0, y0, x1 - x0, y1 - y0))
    return A


def ellipse_bounds(e, W: int, H: int) -> tuple[int, int, int, int]:
    cx, cy, rx, ry = e
    f = feather_px(e)
    return (max(0, int(np.floor(cx - rx - f))), max(0, int(np.floor(cy - ry - f))),
            min(W, int(np.ceil(cx + rx + f)) + 1), min(H, int(np.ceil(cy + ry + f)) + 1))


def blur_soft(out: np.ndarray, ellipses) -> int:
    """Blur (in place) each ellipse at full strength with a soft outer edge → number blurred. The blurred tile is the
    whole ellipse's box run through `blur_region` (irreversible), then blended by `ellipse_alpha`."""
    H, W = out.shape[:2]
    n = 0
    for e in ellipses:
        x0, y0, x1, y1 = ellipse_bounds(e, W, H)
        if x1 <= x0 or y1 <= y0:
            continue
        tile = out[y0:y1, x0:x1].copy()
        blur_region(tile, (0, 0, x1 - x0, y1 - y0))
        a = ellipse_alpha(e, x0, y0, x1 - x0, y1 - y0)[:, :, None]
        src = out[y0:y1, x0:x1].astype(np.float32)
        mixed = src * (1.0 - a) + tile.astype(np.float32) * a
        out[y0:y1, x0:x1] = np.where(a >= 1.0, tile, np.clip(np.round(mixed), 0, 255).astype(out.dtype))
        n += 1
    return n


def beyond_edges(b, W: int, H: int) -> tuple[int, int, int, int]:
    """A face box clipped by the photo's edge: extend it past that edge by its own size, so the ellipse is fitted to
    the whole (partly hidden) face, not shrunk into the visible part (T-072 test: an edge face was 3 % uncovered)."""
    x, y, w, h = b
    x0, y0, x1, y1 = x, y, x + w, y + h
    if x <= 0:
        x0 = x - w
    if y <= 0:
        y0 = y - h
    if x + w >= W:
        x1 = x + 2 * w
    if y + h >= H:
        y1 = y + 2 * h
    return (x0, y0, x1 - x0, y1 - y0)


def box_feather_px(b) -> int:
    return max(SOFT_FEATHER_MIN_PX, int(np.ceil(SOFT_FEATHER_FRAC * min(b[2], b[3]) / 2.0)))


def box_bounds(b, W: int, H: int) -> tuple[int, int, int, int]:
    x, y, w, h = b
    f = box_feather_px(b)
    return max(0, x - f), max(0, y - f), min(W, x + w + f), min(H, y + h + f)


def box_alpha(b, x0: int, y0: int, w: int, h: int) -> np.ndarray:
    """Blur weight for a rectangle (a framed / printed picture, paper, screen): exactly 1.0 on every pixel of the box,
    fading linearly to 0 over box_feather_px(b) outside it (Euclidean distance to the box), float32."""
    bx, by, bw, bh = b
    xs = np.arange(x0, x0 + w, dtype=np.float64) + 0.5
    ys = np.arange(y0, y0 + h, dtype=np.float64) + 0.5
    dx = np.maximum(np.maximum(bx - xs, xs - (bx + bw)), 0.0)
    dy = np.maximum(np.maximum(by - ys, ys - (by + bh)), 0.0)
    d = np.sqrt(dx[None, :] ** 2 + dy[:, None] ** 2)
    a = 1.0 - np.clip(d / box_feather_px(b), 0.0, 1.0)
    return a.astype(np.float32)


def blur_soft_boxes(out: np.ndarray, boxes) -> int:
    """T-072 r2 (owner's eye): rectangles blurred softly – the whole box (the picture inside a frame, with its frame)
    at full strength by `blur_region`, a soft fade outside it, no hard square edge → number blurred."""
    H, W = out.shape[:2]
    n = 0
    for b in boxes:
        b = clip_box(b, W, H)
        if b[2] <= 0 or b[3] <= 0:
            continue
        x0, y0, x1, y1 = box_bounds(b, W, H)
        tile = out[y0:y1, x0:x1].copy()
        blur_region(tile, (0, 0, x1 - x0, y1 - y0))
        a = box_alpha(b, x0, y0, x1 - x0, y1 - y0)[:, :, None]
        mixed = out[y0:y1, x0:x1].astype(np.float32) * (1.0 - a) + tile.astype(np.float32) * a
        out[y0:y1, x0:x1] = np.where(a >= 1.0, tile, np.clip(np.round(mixed), 0, 255).astype(out.dtype))
        n += 1
    return n


def soft_ellipses(found: dict, W: int, H: int) -> list:
    """The face ellipses + head ellipses of one `detect()` result (image pixels). Faces: the ellipse inscribed in the
    face box as found (already grown by FACE_PAD_FRAC), no further padding (T-117 r3); heads after the usual padding."""
    faces = merge_duplicates([clip_box(b, W, H) for b in found["face"] if b[2] > 0 and b[3] > 0], thr=0.9)
    people = merge_duplicates([b for b in (pad_box(b, W, H) for b in found["person"]) if b[2] > 0 and b[3] > 0],
                              thr=0.9)
    people = heads_without_face(people, found["face"])                    # his face found → face only
    return [e for e in [face_blur_ellipse(b, W, H) for b in faces] + [head_region(b) for b in people] if e is not None]


def face_blur_ellipse(b, W: int, H: int):
    """The blur ellipse of one face box as found (T-117 r3): inscribed in it (radii × FACE_ELLIPSE_GROW); a box cut by
    the photo's edge: padded by PAD_FRAC, extended past the edge (`beyond_edges`) and grown by FACE_EDGE_GROW."""
    x, y, w, h = b
    if x > 0 and y > 0 and x + w < W and y + h < H:
        return face_ellipse(b)
    e = face_ellipse(beyond_edges(pad_box(b, W, H), W, H))
    if e is None:
        return None
    cx, cy, rx, ry = e
    g = FACE_EDGE_GROW / FACE_ELLIPSE_GROW
    return (cx, cy, rx * g, ry * g)


def face_at_head(face, person) -> float | None:
    """T-072 r3/r4 (Vera F1, F2): how well a found face fits as this person's own face, or None when it can't be his.
    His head square is the s × s square at the top centre of the padded box (s = the head estimate side, as in
    head_region). A face stands in for his head blur only when ≥ FACE_AT_HEAD_OVERLAP of its box lies in that square,
    its centre lies in the square's middle FACE_AT_HEAD_INNER × FACE_AT_HEAD_INNER part, and its longer side is
    FACE_AT_HEAD_MIN..FACE_AT_HEAD_MAX × s. A face lower in the box (a child held in front, a T-shirt print), beside
    his head (a second person's face at the same height) or over the square's edge is not his: his head blur stays
    (the face keeps its own oval). A box wider than tall has no known head: never replaced (fail safe).
    Lower = closer to the square's centre."""
    x, y, w, h = person
    if w <= 0 or h <= 0 or w > HEAD_WIDE_RATIO * h or face[2] <= 0 or face[3] <= 0:
        return None
    s = min(max(HEAD_MIN_W_FRAC * w, HEAD_MIN_H_FRAC * h), w, h)
    if not (FACE_AT_HEAD_MIN * s <= max(face[2], face[3]) <= FACE_AT_HEAD_MAX * s):
        return None
    sx0, sy0 = x + w / 2.0 - s / 2.0, y
    ix = max(0.0, min(face[0] + face[2], sx0 + s) - max(face[0], sx0))
    iy = max(0.0, min(face[1] + face[3], sy0 + s) - max(face[1], sy0))
    if ix * iy < FACE_AT_HEAD_OVERLAP * face[2] * face[3]:
        return None
    dx = (face[0] + face[2] / 2.0 - (sx0 + s / 2.0)) / (FACE_AT_HEAD_INNER * s / 2.0)
    dy = (face[1] + face[3] / 2.0 - (sy0 + s / 2.0)) / (FACE_AT_HEAD_INNER * s / 2.0)
    if abs(dx) > 1.0 or abs(dy) > 1.0:
        return None
    return dx * dx + dy * dy


def heads_without_face(people, faces) -> list:
    """The person boxes that keep the head blur: every person except those whose own face was found. Each face
    stands in for at most one person (the one whose head it fits best), so one face can't cancel two heads."""
    taken = set()
    for f in faces:
        fits = [(d, i) for i, b in enumerate(people) if i not in taken
                for d in [face_at_head(f, b)] if d is not None]
        if fits:
            taken.add(min(fits)[1])
    return [b for i, b in enumerate(people) if i not in taken]


# ---------------------------------------------------------------- the one entry point
def detect(rgb: np.ndarray) -> dict:
    """All detections in image pixels: {"person", "face", "rect": [x, y, w, h] lists, "faces_checked": bool}.
    T-117: no busy-patch step; "patch" is always [] and "patch_mask" all False (kept for the recall script)."""
    if not isinstance(rgb, np.ndarray) or rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype != np.uint8:
        raise ValueError("expected an RGB uint8 image")
    yfaces = find_faces_yunet(rgb)            # first: a missing / wrong model fails before any other work
    ypeople = find_people_yolox(rgb)          # same for the person model (T-039c)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    hfaces, _haar = find_faces(gray)
    rects = find_rects(gray)
    people = list(ypeople)                    # T-140: YOLOX only (the HOG people detector is gone)
    art = []
    if FACE_COLOUR_CHECK:                     # T-140 C (owner D-304): drawn faces / objects out, real faces kept
        art = [f for f in yfaces if face_is_art(rgb, f, rects, people)]
        yfaces = [f for f in yfaces if f not in art]
    faces = merge_duplicates(list(yfaces) + list(hfaces))
    return {"person": people, "face": faces, "rect": rects, "patch_mask": np.zeros(gray.shape[:2], bool),
            "patch": [], "faces_checked": True, "art_faces": len(art)}


def ellipse_full_mask(e, W: int, H: int) -> np.ndarray:
    """The pixels an ellipse blurs at full strength (bool, image size)."""
    m = np.zeros((H, W), bool)
    x0, y0, x1, y1 = ellipse_bounds(e, W, H)
    if x1 > x0 and y1 > y0:
        m[y0:y1, x0:x1] = ellipse_alpha(e, x0, y0, x1 - x0, y1 - y0) >= 1.0
    return m


def box_full_mask(b, W: int, H: int) -> np.ndarray:
    m = np.zeros((H, W), bool)
    x, y, w, h = clip_box(b, W, H)
    m[y:y + h, x:x + w] = True
    return m


def capped(ellipses, boxes, W: int, H: int) -> tuple[list, int, float]:
    """T-117 size caps → (the boxes kept, the number dropped, the fully blurred share of everything). The face / head
    ellipses are always kept, whatever their size, and are outside the caps (r3); the caps decide only which picture /
    paper boxes are added, against the boxes' own area."""
    total = float(W * H)
    faces = np.zeros((H, W), bool)
    for e in ellipses:
        faces |= ellipse_full_mask(e, W, H)
    used = np.zeros((H, W), bool)                                  # boxes only
    kept, dropped = [], 0
    for b in sorted(boxes, key=lambda b: (b[2] * b[3], b)):       # smallest first
        m = box_full_mask(b, W, H)
        if m.sum() > CAP_ONE_FRAC * total or (used | m).sum() > CAP_TOTAL_FRAC * total:
            dropped += 1
            continue
        used |= m
        kept.append(b)
    return kept, dropped, float((used | faces).sum()) / total


def blur_for_provider(rgb: np.ndarray) -> tuple[np.ndarray, BlurReport]:
    """The copy that may leave us (T-117, owner D-270): faces and the heads of people with no face found as soft fitted
    ellipses (T-072); framed / printed pictures and papers (rectangles) as soft boxes; nothing else, within the size
    caps (pictures / papers only; faces always). Same size as `rgb`. Raises on any problem (the caller then sends
    nothing)."""
    t0 = time.perf_counter()
    found = detect(rgb)
    H, W = rgb.shape[:2]
    boxes = [pad_box(b, W, H) for b in found["rect"]]
    boxes = merge_duplicates([b for b in boxes if b[2] > 0 and b[3] > 0], thr=0.9)
    ellipses = soft_ellipses(found, W, H)
    boxes, dropped, frac = capped(ellipses, boxes, W, H)
    out = rgb.copy()
    blur_soft_boxes(out, boxes)
    soft = blur_soft(out, ellipses)
    if out.shape != rgb.shape or out.dtype != rgb.dtype:             # never: blur changes pixels, not size
        raise RuntimeError("blur changed the image size")
    return out, BlurReport(people=len(found["person"]), faces=len(found["face"]), rects=len(boxes),
                           patches=0, blurred=len(boxes) + soft,
                           ms=int(round(1000 * (time.perf_counter() - t0))),
                           faces_checked=bool(found["faces_checked"]), dropped=dropped, blurred_ppm=int(round(frac * 1e6)),
                           art_faces=int(found.get("art_faces", 0)))
