"""Photo cleaning on the server (architecture §2 step 3, app-CLAUDE §3, D-37).

The upload is decoded, turned upright, re-encoded as a new JPEG (all EXIF / GPS / other metadata dropped – nothing
from the original file is copied) and scaled to a long side ≤ 2016 px. The raw upload is never stored or logged.
Long side < 1600 px → refused (PHOTO_TOO_SMALL) unless the carpenter chose "use it anyway" (logged on the photo).
HEIC / HEIF (iPhone) is read through pillow-heif (D-95) and stored as JPEG like everything else.
"""
import io
import warnings

import pillow_heif
from PIL import Image, ImageOps

pillow_heif.register_heif_opener()

from .errors import ApiError

WORK_LONG_SIDE = 2016
MIN_LONG_SIDE = 1600
MAX_PIXELS = 60_000_000
FORMATS = ("JPEG", "PNG", "HEIF")


def clean_photo(data: bytes, allow_small: bool, max_mb: float) -> tuple[bytes, int, int, bool]:
    """→ (work JPEG bytes, width, height, small_override)."""
    if len(data) > max_mb * 1024 * 1024:
        raise ApiError("PHOTO_TOO_LARGE", max_mb=int(max_mb))
    if not data:
        raise ApiError("PHOTO_TYPE")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            im = Image.open(io.BytesIO(data))
            if im.format not in FORMATS:
                raise ApiError("PHOTO_TYPE")
            if im.width * im.height > MAX_PIXELS:
                raise ApiError("PHOTO_TOO_LARGE", max_mb=int(max_mb))
            im.load()
            im = ImageOps.exif_transpose(im)
            im = im.convert("RGB")
    except ApiError:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ApiError("PHOTO_TYPE")
    long_side = max(im.size)
    small = long_side < MIN_LONG_SIDE
    if small and not allow_small:
        raise ApiError("PHOTO_TOO_SMALL", long_side=long_side, min_side=MIN_LONG_SIDE)
    if long_side > WORK_LONG_SIDE:
        s = WORK_LONG_SIDE / long_side
        im = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
    clean = Image.new("RGB", im.size)
    clean.paste(im)                                   # a fresh image: no info / exif / icc carried over
    out = io.BytesIO()
    clean.save(out, "JPEG", quality=90, optimize=True)
    return out.getvalue(), clean.width, clean.height, small
