"""T-042 P1 (D-211, D-212): one kitchen structure per job, built from all of its photos. Manual phase: no matching.

Routes (added to the app by `add_routes`, so api.py only gains one line):
  GET /api/v1/projects/{project_id}/kitchen   the latest saved kitchen (version 0 and doc null until the first save)
  PUT /api/v1/projects/{project_id}/kitchen   save a new version (base_version = the version the edit started from;
                                              another version now → 409 KITCHEN_CONFLICT)
Rows: table kitchens (migration 20261223000001, RLS own rows, versioned like map_versions). $0, no outside call.

The document (`KitchenDoc`, version 1):
  order   photo ids left to right (the carpenter's order; numbering starts at the first photo, on the left – D-212)
  fronts  one per kitchen front: its global number `gid` (1..n), its sightings (photo id + the map's front id) and
          `quote_from`, the carpenter's "size from this photo" pick (null = the best photo, worked out by the app)
  pairs   the links between two sightings of one front: `proposed` (not checked yet: counted once, with a warning –
          D-212 answer 4) or `confirmed`. A split removes the pair. `source` is "carpenter" in P1 (P2: "auto").
The numbering rules and the "best photo" live in the app's core (web/src/core/kitchen.ts); the engine checks the
document's shape and that every photo in it belongs to this job (another user's or job's photo → KITCHEN_INVALID),
so a stored kitchen can never point outside its own job. Logs: ids and counts only.
"""
import json
import logging
from typing import Literal

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from .errors import ApiError
from .repo import KitchenConflict, Profile

log = logging.getLogger("ruler.kitchen")

MAX_PHOTOS = 32            # far above the per-job photo cap (8); the doc never needs more
MAX_FRONTS = 600
MAX_SIGHTINGS = 16
# T-042 follow-up (review finding 4): the whole document, as compact JSON text, stays far under the table's 256 KB
# `pg_column_size(doc)` check, so a document that passes the shape limits but is too big gets KITCHEN_TOO_LARGE (422),
# never a database error (500). A real kitchen (8 photos × ~40 fronts) is ~30 KB.
MAX_DOC_BYTES = 128 * 1024
ID = r"^[A-Za-z0-9_.:-]{1,64}$"


class Sighting(BaseModel):
    model_config = ConfigDict(extra="forbid")
    photo: str = Field(description="photo id (a photo of this job)", pattern=ID)
    front: str = Field(description="the front's id in that photo's map (e.g. F3, N7)", pattern=ID)


class KitchenFront(BaseModel):
    model_config = ConfigDict(extra="forbid")
    gid: int = Field(ge=1, le=9999, description="the kitchen-wide number (D-212: from the first photo, on the left; "
                                                 "fronts added later get the next free number)")
    sightings: list[Sighting] = Field(min_length=1, max_length=MAX_SIGHTINGS)
    quote_from: Sighting | None = Field(None, description="the carpenter's pick of the photo the size comes from; "
                                                          "null = the best photo (D-212 answer 2)")


class KitchenPair(BaseModel):
    model_config = ConfigDict(extra="forbid")
    a: Sighting
    b: Sighting
    status: Literal["proposed", "confirmed"]
    source: Literal["carpenter", "auto"] = "carpenter"


class KitchenDoc(BaseModel):
    model_config = ConfigDict(extra="forbid")
    v: Literal[1] = 1
    order: list[str] = Field(default=[], max_length=MAX_PHOTOS, description="photo ids, left to right")
    fronts: list[KitchenFront] = Field(default=[], max_length=MAX_FRONTS)
    pairs: list[KitchenPair] = Field(default=[], max_length=MAX_FRONTS)


class KitchenIn(BaseModel):
    base_version: int = Field(ge=0, description="the version this edit started from (0 = none saved yet); another "
                                                "version now → 409 KITCHEN_CONFLICT")
    doc: KitchenDoc


class KitchenOut(BaseModel):
    project_id: str
    version: int = Field(description="0 = no kitchen saved yet (doc null)")
    saved_at: str | None
    doc: KitchenDoc | None


def check_doc(doc: KitchenDoc, photo_ids: set[str]) -> None:
    """The rules a stored kitchen keeps (raises KITCHEN_INVALID with a short detail): photos of this job only, each
    photo once in the order, numbers unique, each sighting in one front only and once, a quote_from that is one of its
    front's sightings, pairs between two sightings of the same front in two different photos, each pair once."""
    def bad(detail: str):
        raise ApiError("KITCHEN_INVALID", detail=detail)

    if len(set(doc.order)) != len(doc.order):
        bad("order: a photo twice")
    if any(p not in photo_ids for p in doc.order):
        bad("order: not a photo of this job")
    seen_gid: set[int] = set()
    front_of: dict[tuple[str, str], int] = {}
    for i, f in enumerate(doc.fronts):
        if f.gid in seen_gid:
            bad(f"fronts[{i}]: number used twice")
        seen_gid.add(f.gid)
        photos_here: set[str] = set()
        for s in f.sightings:
            if s.photo not in photo_ids:
                bad(f"fronts[{i}]: not a photo of this job")
            k = (s.photo, s.front)
            if k in front_of:
                bad(f"fronts[{i}]: a sighting in two fronts")
            if s.photo in photos_here:
                bad(f"fronts[{i}]: two sightings in one photo")
            photos_here.add(s.photo)
            front_of[k] = i
        if f.quote_from is not None and (f.quote_from.photo, f.quote_from.front) not in {(s.photo, s.front) for s in f.sightings}:
            bad(f"fronts[{i}]: quote_from is not one of its sightings")
    pair_keys: set[frozenset] = set()
    for i, p in enumerate(doc.pairs):
        a, b = (p.a.photo, p.a.front), (p.b.photo, p.b.front)
        if a not in front_of or b not in front_of or front_of[a] != front_of[b] or a[0] == b[0]:
            bad(f"pairs[{i}]: not two photos of one front")
        k = frozenset((a, b))
        if k in pair_keys:
            bad(f"pairs[{i}]: twice")
        pair_keys.add(k)


# T-042 P1b (D-211, CTO: "one numbering, so no confusion between photos of the same kitchen"); T-137 (CTO go 12-27,
# Yuval: one front, different names): a job has a kitchen once one is saved, from ONE photo up; the drawing, its PDFs
# and every app screen then name each front by its kitchen-wide number alone (no W/B code beside it). Same rule as
# web/src/core/kitchen.ts `hasKitchen`. No kitchen saved (the app saves one when a job opens): the codes, as before.
MIN_KITCHEN_PHOTOS = 1


def photo_numbers(doc: dict | None, photo_id: str) -> dict[str, int] | None:
    """The kitchen numbers of one photo's fronts (map front id → number) from a stored kitchen document, or None when
    the job has no kitchen (none saved, or no photo in it) or the photo has no numbered front in it.
    A front drawn after the last save has no number here (the app saves the kitchen before it asks for a PDF)."""
    if not isinstance(doc, dict) or len(doc.get("order") or []) < MIN_KITCHEN_PHOTOS:
        return None
    out = {s["front"]: int(f["gid"]) for f in doc.get("fronts") or [] for s in f.get("sightings") or []
           if s.get("photo") == photo_id}
    return out or None


def add_routes(app, *, repo, current_user, errors, own_id):
    """`own_id`: the API's path-id check (not a UUID → 404)."""

    def own_project(p: Profile, project_id: str):
        pr = repo.get_project(p.user_id, own_id(project_id))
        if pr is None:
            raise ApiError("NOT_FOUND")
        return pr

    def out(project_id: str, kv) -> KitchenOut:
        if kv is None:
            return KitchenOut(project_id=project_id, version=0, saved_at=None, doc=None)
        return KitchenOut(project_id=project_id, version=kv.version,
                          saved_at=kv.saved_at.isoformat() if kv.saved_at else None, doc=KitchenDoc.model_validate(kv.doc))

    @app.get("/api/v1/projects/{project_id}/kitchen", response_model=KitchenOut, responses=errors, tags=["kitchen"],
             summary="T-042: the job's kitchen – photo order, kitchen-wide front numbers, linked fronts (own jobs only)")
    def get_kitchen(project_id: str, p: Profile = Depends(current_user)):
        pr = own_project(p, project_id)
        return out(pr.id, repo.latest_kitchen(p.user_id, pr.id))

    @app.put("/api/v1/projects/{project_id}/kitchen", response_model=KitchenOut, responses=errors, tags=["kitchen"],
             summary="T-042: save the job's kitchen as a new version (photos of this job only)")
    def put_kitchen(project_id: str, body: KitchenIn, p: Profile = Depends(current_user)):
        pr = own_project(p, project_id)
        check_doc(body.doc, {ph.id for ph in repo.list_photos(p.user_id, pr.id)})
        size = len(json.dumps(body.doc.model_dump(mode="json"), separators=(",", ":")).encode("utf-8"))
        if size > MAX_DOC_BYTES:
            raise ApiError("KITCHEN_TOO_LARGE", detail=f"{size} bytes")
        try:
            kv = repo.save_kitchen(p.user_id, pr.id, body.doc.model_dump(mode="json"), body.base_version)
        except KitchenConflict as e:
            raise ApiError("KITCHEN_CONFLICT", current=e.current)
        except KeyError:
            raise ApiError("NOT_FOUND")
        log.info("kitchen saved project=%s v%d fronts=%d pairs=%d", pr.id, kv.version, len(body.doc.fronts),
                 len(body.doc.pairs))
        return out(pr.id, kv)
