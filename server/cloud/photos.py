"""Photo cleaning on the server (architecture §2 step 3, app-CLAUDE §3, D-37).

The upload is decoded, turned upright, re-encoded as a new JPEG (all EXIF / GPS / other metadata dropped – nothing
from the original file is copied) and scaled to a long side ≤ 2016 px. The raw upload is never stored or logged.
Long side < 1600 px → refused (PHOTO_TOO_SMALL) unless the carpenter chose "use it anyway" (logged on the photo).
HEIC / HEIF (iPhone) is read through pillow-heif (D-95) and stored as JPEG like everything else.

T-030 item 5 (decompression bomb, billing review 4): the size is read from the file header (Image.open is lazy) and
an image over MAX_PIXELS (default 25 million, MAX_PHOTO_MP) is refused with PHOTO_PIXELS before any pixel is decoded
– a 242 KB PNG of 7745 x 7745 used to decode to ~460 MB. Pillow's own bomb check (MAX_IMAGE_PIXELS) gives the same
reason. At most DECODE_AT_ONCE photos are decoded at the same time in this process (the others wait their turn).
"""
import io
import threading
import warnings

import pillow_heif
from PIL import Image, ImageOps

pillow_heif.register_heif_opener()

from .errors import ApiError

WORK_LONG_SIDE = 2016
MIN_LONG_SIDE = 1600
MAX_PIXELS = 25_000_000
DECODE_AT_ONCE = 2
FORMATS = ("JPEG", "PNG", "HEIF")
_decoding = threading.BoundedSemaphore(DECODE_AT_ONCE)


def clean_photo(data: bytes, allow_small: bool, max_mb: float,
                max_pixels: int = MAX_PIXELS) -> tuple[bytes, int, int, bool]:
    """→ (work JPEG bytes, width, height, small_override)."""
    if len(data) > max_mb * 1024 * 1024:
        raise ApiError("PHOTO_TOO_LARGE", max_mb=int(max_mb))
    if not data:
        raise ApiError("PHOTO_TYPE")
    too_many = ApiError("PHOTO_PIXELS", max=max(1, int(max_pixels // 1_000_000)))
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            im = Image.open(io.BytesIO(data))           # header only: no pixel is decoded here
            if im.format not in FORMATS:
                raise ApiError("PHOTO_TYPE")
            if im.width * im.height > max_pixels:
                raise too_many
    except ApiError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise too_many
    except (OSError, ValueError, SyntaxError):
        raise ApiError("PHOTO_TYPE")
    with _decoding:                                   # the full-size pixels exist only inside this block
        return _work_jpeg(im, allow_small)


def _work_jpeg(im, allow_small: bool) -> tuple[bytes, int, int, bool]:
    try:
        im.load()
        im = ImageOps.exif_transpose(im)
        im = im.convert("RGB")
    except (OSError, ValueError, SyntaxError):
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
