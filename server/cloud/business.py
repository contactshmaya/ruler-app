"""T-040 item 4: the carpenter's business details + logo (shown on the customer's estimate).

Routes (added to the app by `add_routes`, so api.py only gains one line):
  GET  /api/v1/me/business        my details (empty strings until saved) and whether a logo is stored
  PUT  /api/v1/me/business        set the text fields (each optional; a field left out keeps its value)
  PUT  /api/v1/me/business/logo   the logo image as the request body (PNG / JPEG / HEIC); re-encoded here
  GET  /api/v1/me/business/logo   the stored (clean) logo
  DELETE /api/v1/me/business/logo
Rows: table business_profiles (migration 20261222000002, RLS own row). The logo: private `photos` bucket at
`<user_id>/business/logo-<token>.png|jpg` – the path is built here from the caller's id and a new random token, never
taken from a request. Account delete removes both (profile cascade + delete_owner: every file of the account).

T-040c (Vera): logo_path always names a stored file, also with two uploads or an upload and a delete at the same time.
Each upload writes its own new file, then swaps logo_path by compare-and-set on the value it read (repo
`swap_business_logo`; Supabase: one conditional PATCH). Only after a won swap is the file it replaced deleted – that
name is never set again (tokens are unique), so it can't be the one logo_path names. A lost swap reads again and
retries; after SWAP_TRIES lost swaps the other request's result stands and this upload's own file is deleted.

Logo cleaning (as photos, app-CLAUDE §3): the header is read first (format, pixel count) before any pixel is decoded;
then turned upright, scaled to a long side ≤ 1024 px and written as a NEW image – nothing of the original file (EXIF,
GPS, ICC, text chunks) is copied. Transparency kept → PNG, else JPEG. The stored file is ≤ 1 MB (smaller steps until it
fits). Logs: ids and sizes only.
"""
import io
import logging
import secrets
import threading
import warnings

from fastapi import Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from .errors import ApiError
from .photos import MAX_PIXELS
from .repo import BusinessProfile, Profile

log = logging.getLogger("ruler.business")

LOGO_LONG_SIDE = 1024
LOGO_MAX_BYTES = 1024 * 1024            # the stored file
LOGO_MAX_UPLOAD_MB = 3                  # the upload (the API's body limit is 3 MB too: MAX_BODY_KB)
LOGO_FORMATS = ("JPEG", "PNG", "HEIF")
_decoding = threading.BoundedSemaphore(2)

FIELDS = ("name", "phone", "email", "address", "tax_id")
SWAP_TRIES = 3                          # T-040c: compare-and-set tries per request (each loss = another request won)


def logo_key(fmt: str) -> str:
    """T-040c: a new object name per upload (16 hex characters of randomness), so a stored name is never reused."""
    return f"business/logo-{secrets.token_hex(8)}.{'png' if fmt == 'PNG' else 'jpg'}"


class BusinessIn(BaseModel):
    """Each field optional: left out = unchanged; "" clears it. Lengths as the table's checks."""
    name: str | None = Field(None, max_length=120)
    phone: str | None = Field(None, max_length=40)
    email: str | None = Field(None, max_length=254)
    address: str | None = Field(None, max_length=240)
    tax_id: str | None = Field(None, max_length=40, description="ח.פ. / עוסק מורשה (Israel), EIN / tax id elsewhere")


class BusinessOut(BaseModel):
    name: str
    phone: str
    email: str
    address: str
    tax_id: str
    has_logo: bool
    logo_type: str | None = Field(None, description="image/png or image/jpeg when a logo is stored")
    updated_at: str | None


def clean_logo(data: bytes, max_pixels: int = MAX_PIXELS) -> tuple[bytes, str, int, int]:
    """→ (clean image bytes, "PNG" | "JPEG", width, height). Raises LOGO_TYPE / LOGO_TOO_LARGE."""
    if len(data) > LOGO_MAX_UPLOAD_MB * 1024 * 1024:
        raise ApiError("LOGO_TOO_LARGE", max_mb=LOGO_MAX_UPLOAD_MB)
    if not data:
        raise ApiError("LOGO_TYPE")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            im = Image.open(io.BytesIO(data))               # header only
            if im.format not in LOGO_FORMATS or im.width * im.height > max_pixels:
                raise ApiError("LOGO_TYPE")
    except ApiError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning, OSError, ValueError, SyntaxError):
        raise ApiError("LOGO_TYPE")
    with _decoding:
        try:
            im.load()
            im = ImageOps.exif_transpose(im)
            alpha = im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)
            im = im.convert("RGBA" if alpha else "RGB")
        except (OSError, ValueError, SyntaxError):
            raise ApiError("LOGO_TYPE")
        side = LOGO_LONG_SIDE
        while True:
            cur = im
            if max(cur.size) > side:
                s = side / max(cur.size)
                cur = cur.resize((max(1, round(cur.width * s)), max(1, round(cur.height * s))), Image.LANCZOS)
            clean = Image.new(cur.mode, cur.size)
            clean.paste(cur)                                 # a fresh image: no info / exif / icc carried over
            out = io.BytesIO()
            if alpha:
                clean.save(out, "PNG", optimize=True)
            else:
                clean.save(out, "JPEG", quality=88, optimize=True)
            if out.tell() <= LOGO_MAX_BYTES or side <= 64:
                break
            side = int(side * 0.75)                          # still over 1 MB: a smaller copy
        if out.tell() > LOGO_MAX_BYTES:
            raise ApiError("LOGO_TOO_LARGE", max_mb=LOGO_MAX_UPLOAD_MB)
        return out.getvalue(), "PNG" if alpha else "JPEG", clean.width, clean.height


def add_routes(app, *, repo, storage, current_user, errors: dict) -> None:
    def out(b: BusinessProfile | None) -> BusinessOut:
        b = b or BusinessProfile("")
        lt = None
        if b.logo_path:
            lt = "image/png" if b.logo_path.endswith(".png") else "image/jpeg"
        return BusinessOut(name=b.name, phone=b.phone, email=b.email, address=b.address, tax_id=b.tax_id,
                           has_logo=bool(b.logo_path), logo_type=lt,
                           updated_at=b.updated_at.isoformat() if b.updated_at else None)

    def swap_logo(user_id: str, new: str | None) -> tuple[BusinessProfile | None, str | None]:
        """T-040c: read logo_path, then set it to `new` only if it is still what was read. → (the row after a won swap
        or None after SWAP_TRIES lost ones, the path it replaced). Nothing to do (no logo, `new` None) counts as won."""
        for _ in range(SWAP_TRIES):
            cur = repo.get_business(user_id)
            old = cur.logo_path if cur else None
            if old is None and new is None:
                return cur or BusinessProfile(user_id), None
            saved = repo.swap_business_logo(user_id, old, new)
            if saved is not None:
                return saved, old
        return None, None

    def drop_replaced(user_id: str, old: str | None) -> None:
        """Delete the file a won swap replaced: no longer named, and never named again (unique name). Own folder only."""
        if old and old.startswith(f"{user_id}/business/"):
            storage.delete("photos", user_id, old.split("/", 1)[1])

    def mine(p: Profile) -> BusinessProfile:
        return repo.get_business(p.user_id) or BusinessProfile(p.user_id)

    @app.get("/api/v1/me/business", response_model=BusinessOut, responses=errors, tags=["account"],
             summary="My business details for the customer's estimate (T-040); empty until saved")
    def get_business(p: Profile = Depends(current_user)):
        return out(repo.get_business(p.user_id))

    @app.put("/api/v1/me/business", response_model=BusinessOut, responses=errors, tags=["account"],
             summary="Set my business name, phone, email, address and business / VAT number (fields left out keep "
                     "their value)")
    def put_business(body: BusinessIn, p: Profile = Depends(current_user)):
        # T-040b: only the fields sent, never logo_path – no read-modify-write of the row, so a logo upload running at
        # the same time keeps its new logo
        fields = {k: getattr(body, k).strip() for k in FIELDS if getattr(body, k) is not None}
        saved = repo.put_business_details(p.user_id, fields) if fields else mine(p)
        log.info("business details saved user=%s", p.user_id)       # ids only, never the texts
        return out(saved)

    @app.put("/api/v1/me/business/logo", response_model=BusinessOut, responses=errors, tags=["account"],
             summary="Upload my logo (body = the image file: PNG, JPEG or HEIC, ≤ 3 MB). Stored re-encoded: PNG "
                     "(transparency) or JPEG, ≤ 1024 px, ≤ 1 MB, no EXIF / metadata")
    async def put_logo(request: Request, p: Profile = Depends(current_user)):
        data = await request.body()
        clean, fmt, w, h = await run_in_threadpool(clean_logo, data)
        key = logo_key(fmt)
        await run_in_threadpool(storage.put, "photos", p.user_id, key, clean)     # the file first, then the row
        # T-040b: only logo_path is written (the details stay as they are). T-040c: by compare-and-set
        try:
            saved, old = await run_in_threadpool(swap_logo, p.user_id, f"{p.user_id}/{key}")
        except Exception:
            # the row write failed – or only its answer was lost (timeout): our file goes only if the row, read again,
            # doesn't name it; if that read fails too it stays (named or an orphan until account delete, never a 404)
            try:
                now = await run_in_threadpool(repo.get_business, p.user_id)
                if now is None or now.logo_path != f"{p.user_id}/{key}":
                    await run_in_threadpool(storage.delete, "photos", p.user_id, key)
            except Exception:
                pass
            raise
        if saved is None:                                    # other requests won every try: theirs stands, ours goes
            await run_in_threadpool(storage.delete, "photos", p.user_id, key)
            log.info("business logo upload superseded user=%s", p.user_id)
            return out(repo.get_business(p.user_id))
        await run_in_threadpool(drop_replaced, p.user_id, old)
        log.info("business logo stored user=%s %dx%d %s bytes=%d", p.user_id, w, h, fmt, len(clean))
        return out(saved)

    @app.get("/api/v1/me/business/logo", responses={**errors, 200: {"content": {"image/png": {}, "image/jpeg": {}}}},
             response_class=Response, tags=["account"], summary="My stored (clean) logo")
    def get_logo(p: Profile = Depends(current_user)):
        b = repo.get_business(p.user_id)
        if b is None or not b.logo_path:
            raise ApiError("NOT_FOUND")
        data = storage.get("photos", p.user_id, b.logo_path.split("/", 1)[1])
        if data is None:
            raise ApiError("NOT_FOUND")
        return Response(data, media_type="image/png" if b.logo_path.endswith(".png") else "image/jpeg",
                        headers={"Cache-Control": "private, no-store"})

    @app.delete("/api/v1/me/business/logo", response_model=BusinessOut, responses=errors, tags=["account"],
                summary="Remove my logo")
    def delete_logo(p: Profile = Depends(current_user)):
        saved, old = swap_logo(p.user_id, None)              # T-040c: compare-and-set, as the upload
        if saved is None:                                    # an upload won every try: its logo stands
            return out(repo.get_business(p.user_id))
        if old:
            drop_replaced(p.user_id, old)
            log.info("business logo removed user=%s", p.user_id)
        return out(saved)
