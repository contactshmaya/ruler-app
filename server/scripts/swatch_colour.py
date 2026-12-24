"""T-073 (D-236): a maker's swatch colour from a photo of a gloss panel, taken from the matte / shadow side.

The panel is split into a 4x4 grid; the brighter half of the cells (highlights, reflections) is dropped; the colour is the
median of the pixels between the 5th and 30th luminance percentile of the darker cells. A small photo can only give what
it holds: a washed-out thumbnail of a black panel still reads dark grey.

    python -I scripts/swatch_colour.py <image> [<image> …]   ->  prints "<file> #RRGGBB" per image (reads only)
"""
import sys
from pathlib import Path

import cv2
import numpy as np

_LUMA = np.array([0.114, 0.587, 0.299])     # BGR


def matte_hex(img_bgr: np.ndarray) -> str:
    h, w = img_bgr.shape[:2]
    p = img_bgr[h // 20:19 * h // 20, w // 20:19 * w // 20]
    ch, cw = p.shape[0] // 4, p.shape[1] // 4
    if ch < 1 or cw < 1:
        raise ValueError("image too small for a swatch")
    cells = [p[i * ch:(i + 1) * ch, j * cw:(j + 1) * cw].reshape(-1, 3).astype(float) for i in range(4) for j in range(4)]
    cells.sort(key=lambda c: float((c @ _LUMA).mean()))
    px = np.vstack(cells[:8])
    lum = px @ _LUMA
    lo, hi = np.percentile(lum, 5), np.percentile(lum, 30)
    b, g, r = np.median(px[(lum >= lo) & (lum <= hi)], axis=0)
    return "#%02X%02X%02X" % (int(round(r)), int(round(g)), int(round(b)))


def main(paths: list[str]) -> int:
    for p in paths:
        img = cv2.imdecode(np.frombuffer(Path(p).read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            print(f"{Path(p).name} unreadable")
            return 1
        print(Path(p).name, matte_hex(img))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
