"""Local engine server for the map editor (dev mode, this PC only).

Run:  server/.venv/Scripts/python -m uvicorn app:app --host 127.0.0.1 --port 8765   (from server/)
Binds to 127.0.0.1 only. Photos are read in place from the Ruler repo (never copied, never sent anywhere else).
Edited maps and the edit log go to ruler-app/data/edits/ (git-ignored).

API (v1):
  GET  /api/v1/health
  GET  /api/v1/kitchens                         -> bench kitchens + which maps exist
  GET  /api/v1/kitchens/{k}/photo               -> the photo (local only)
  GET  /api/v1/kitchens/{k}/maps/{source}       -> source = hand | agent | best | edit-hand | edit-agent | edit-best
  PUT  /api/v1/kitchens/{k}/maps/edit-{base}    -> save the edited map
  POST /api/v1/kitchens/{k}/log                 -> append edit events (one JSON line each, with timestamps)
  GET  /api/v1/kitchens/{k}/history/{base}      -> earlier saved versions of the edited map (undo after a reload)
  POST /api/v1/feedback                         -> a feedback note, kitchen optional (D-101) -> data/feedback.jsonl
  POST /api/v1/snap                             -> photo snap of the given lines (engine/line_fit.fit_lines)
  GET  /api/v1/set                              -> the open folder (set) and recent ones
  POST /api/v1/set                              -> open another folder (D-84): {path}
  GET  /api/v1/browse?path=                     -> sub-folders of a folder, with photo / map counts (local only)
  GET  /api/v1/review                           -> T-111: the open review set's maps, each with its draft's hash and answer
  POST /api/v1/review/{k}                       -> T-111: the owner's answer on one draft (right / wrong / fix) -> edit log

Sets (D-84, owner 2026-12-11): one editor opens any folder. A set is a folder with maps; photos without a map get an
empty one. Edits are saved in the same place as the source (<folder>/edits/). Layout of a plain folder: photos in
images/ (or the folder itself), hand maps in bench_d42/ (or maps/, created when missing). A folder may instead hold a
set.json naming where its photos, maps (per source) and edits are - the bench set uses that to read photos and maps
in place from the Ruler repo (never written) and keep its edits in data/edits.
A plain folder with an engine/ folder (engine drafts, like data/web-kitchens) is a drafts folder (T-111 guard): its
drafts open as `agent` maps and no empty hand map is ever written there.
Review sets (T-111, D-230): a set.json with `"review": "<base>"` and a `"kitchens"` list (its order is the review
order). The owner answers each draft map as a whole: right / wrong (optional spot) / fix. Each answer goes into the
kitchen's edit log (<edits>/<k>/<base>.log.jsonl, op "review") with the sha256 of the exact draft file it was given for;
"fix" also needs the corrected map saved first (the normal edit copy <edits>/<k>/<base>.json, a new file) and logs its
hash. Nothing is written beside the drafts. Resume = the first map without an answer for its current draft.
Errors are written to data/server-errors.log (time, request, error; never image bytes).
"""
import hashlib
import json
import os
import threading
import time
from collections import OrderedDict
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from typing import Literal

from pydantic import BaseModel, Field

from cloud.mapdoc import CHECK_MARKS, marks_digest, stale_marks   # T-154: one mark rule, local and cloud save
from engine import line_fit, vp_correct

APP_DIR = Path(__file__).resolve().parent.parent
RULER_DIR = Path(os.environ.get("RULER_DIR", APP_DIR.parent / "Ruler"))
DATA_DIR = Path(os.environ.get("RULER_APP_DATA", APP_DIR / "data"))

BASES = ("hand", "agent", "best")
PHOTO_EXT = (".jpg", ".jpeg", ".png")
EMPTY_MAP = {"lines": {}, "fronts": []}


class Set:
    """Where one set's photos, maps (pattern per source, `{k}` = photo name) and edits are."""

    def __init__(self, folder: Path, images: Path, maps: dict[str, str], edits: Path, writable_maps: bool,
                 kitchens: list[str] | None = None, list_from: tuple[str, ...] = ("hand",), review: str | None = None):
        self.folder, self.images, self.maps, self.edits, self.writable_maps = folder, images, maps, edits, writable_maps
        self.kitchens = kitchens            # set.json "kitchens": exactly these, in this order (else from the map files)
        self.list_from = list_from          # which map patterns name the kitchens (hand; a drafts folder: hand + agent)
        self.review = review                # T-111: the base whose drafts are reviewed (None = not a review set)

    def map_path(self, base: str, k: str) -> Path | None:
        pat = self.maps.get(base)
        return Path(pat.replace("{k}", k)) if pat else None

    def photo(self, k: str) -> Path | None:
        for ext in PHOTO_EXT:
            for e in (ext, ext.upper()):
                p = self.images / f"{k}{e}"
                if p.is_file():
                    return p
        return None


def legacy_set() -> Set:
    """The layout from RULER_DIR / RULER_APP_DATA (bench in place, edits in data/edits)."""
    return Set(RULER_DIR, RULER_DIR / "images", {
        "hand": str(RULER_DIR / "bench_d42" / "{k}.json"),
        "agent": str(RULER_DIR / "output" / "T7_agent_maps" / "{k}.json"),
        "best": str(RULER_DIR / "output" / "T7_render_truth" / "maps" / "{k}_best.json"),
    }, DATA_DIR / "edits", writable_maps=False)


def load_set(folder: Path) -> Set:
    folder = folder.resolve()
    if not folder.is_dir():
        raise HTTPException(404, "FOLDER_MISSING")
    cfg = folder / "set.json"
    if cfg.is_file():
        c = json.loads(cfg.read_text(encoding="utf-8"))
        rel = lambda x: (folder / x).resolve()
        maps = {b: str(rel(v)) for b, v in c.get("maps", {}).items() if b in BASES}
        ks = c.get("kitchens")
        ks = [str(k) for k in ks if isinstance(k, str) and k and "/" not in k and "\\" not in k and ".." not in k] \
            if isinstance(ks, list) else None
        review = c.get("review") if c.get("review") in maps else None
        return Set(folder, rel(c["images"]), maps, rel(c.get("edits", "edits")),
                   writable_maps=bool(c.get("writable_maps", False)), kitchens=ks,
                   list_from=("hand",) if "hand" in maps else tuple(maps), review=review)
    images = folder / "images" if (folder / "images").is_dir() else folder
    maps = next((folder / d for d in ("bench_d42", "maps") if (folder / d).is_dir()), folder / "maps")
    if (folder / "engine").is_dir():
        # T-111 guard: a drafts folder (engine/ = engine drafts, e.g. data/web-kitchens). Opening it with the Folder
        # button used to write an empty hand map for every photo (and the editor then showed those, not the drafts).
        return Set(folder, images, {"hand": str(maps / "{k}.json"), "agent": str(folder / "engine" / "{k}.json")},
                   folder / "edits", writable_maps=False, list_from=("hand", "agent"))
    return Set(folder, images, {"hand": str(maps / "{k}.json")}, folder / "edits", writable_maps=True)


_set: Set | None = None          # None = the legacy layout (RULER_DIR / RULER_APP_DATA at call time)


def cur() -> Set:
    return _set or legacy_set()


def ensure_maps(s: Set) -> int:
    """A plain folder: every photo without a hand map gets an empty one (owner 12-11). Returns how many were made."""
    if not s.writable_maps or not s.images.is_dir():
        return 0
    made = 0
    for p in sorted(s.images.iterdir()):
        if p.suffix.lower() not in PHOTO_EXT or not p.is_file():
            continue
        m = s.map_path("hand", p.stem)
        if m and not m.exists():
            m.parent.mkdir(parents=True, exist_ok=True)
            m.write_text(json.dumps(EMPTY_MAP), encoding="utf-8")
            made += 1
    return made
SNAP_DEFAULT_PX = 10.0
SNAP_MAX_PX = 30.0

app = FastAPI(title="Ruler local editor server", version="A0-dev")
_img_cache: dict[str, Any] = {}
HISTORY_LIMIT = 500


def log_error(where: str, e: BaseException) -> None:
    """Server errors to a local file so a failure can be found afterwards (ids and text only, no image data)."""
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with (DATA_DIR / "server-errors.log").open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now(timezone.utc).isoformat()} {where} {type(e).__name__}: {e}\n")
            f.write("".join(traceback.format_exception(e, limit=6)) + "\n")
    except OSError:
        pass


@app.exception_handler(Exception)
async def _unhandled(request: Request, e: Exception):
    log_error(f"{request.method} {request.url.path}", e)
    return JSONResponse(status_code=500, content={"detail": f"SERVER_ERROR:{type(e).__name__}"})


def _names(base: str) -> set[str]:
    """Kitchen names that have a map file of this base."""
    hp = cur().map_path(base, "\0")
    if not hp:
        return set()
    d, pat = hp.parent, hp.name.split("\0")
    if not d.is_dir():
        return set()
    return {p.name[len(pat[0]):len(p.name) - len(pat[1])] for p in d.iterdir()
            if p.is_file() and p.name.startswith(pat[0]) and p.name.endswith(pat[1])}


def kitchens() -> list[str]:
    s = cur()
    if s.kitchens is not None:          # a listed set (T-111): exactly these, in the set's order, each with a map
        return [k for k in dict.fromkeys(s.kitchens)
                if any((lambda m: m is not None and m.is_file())(s.map_path(b, k)) for b in s.maps)]
    out: set[str] = set()
    for b in s.list_from:
        out |= _names(b)
    return sorted(out)


def _check_k(k: str) -> str:
    if k not in kitchens():                      # whitelist: also blocks any path tricks
        raise HTTPException(404, "UNKNOWN_KITCHEN")
    return k


def _edit_paths(k: str, base: str) -> tuple[Path, Path]:
    d = cur().edits / k
    return d / f"{base}.json", d / f"{base}.log.jsonl"


def _owner_checked(p: Path) -> bool:
    """The owner marked this edited map as checked (D-70 / D-77)."""
    try:
        return bool(json.loads(p.read_text(encoding="utf-8")).get("owner_checked"))
    except (OSError, ValueError, AttributeError):
        return False


def _history_path(k: str, base: str) -> Path:
    return cur().edits / k / f"{base}.history.jsonl"


def _marks_index_path(k: str, base: str) -> Path:
    return cur().edits / k / f"{base}.marks.json"


def _marks_index(k: str, base: str, need: dict | None = None) -> dict:
    """T-154 r4: {mark key: {value: marks_digest of the first saved version carrying it}} for this edited map. Kept in
    `<base>.marks.json` and grown by one entry per new mark value, so a save reads one small file instead of the whole
    history; when the file is missing or unreadable (older edit folders) it is rebuilt once from `<base>.history.jsonl`
    (oldest first, first carrier wins). r5 (Vera): it is also rebuilt when the history file is newer than it (a crash
    between the two writes, an old editor saving there) or when a mark value in `need` is not in it, so a lost entry
    can never turn a seen value into a "fresh" one. In normal use the index is written after every history append, so
    neither case costs a full read."""
    p = _marks_index_path(k, base)
    h = _history_path(k, base)
    try:
        idx = json.loads(p.read_text(encoding="utf-8"))
        fresh = not h.is_file() or h.stat().st_mtime <= p.stat().st_mtime
        known = all(str(v) in (idx.get(key) or {}) for key, v in (need or {}).items() if v is not None)
        if isinstance(idx, dict) and fresh and known:
            return idx
    except (OSError, ValueError, AttributeError):
        pass
    idx: dict = {}
    if h.is_file():
        with h.open(encoding="utf-8") as f:
            for line in f:
                try:
                    v = json.loads(line)
                except ValueError:
                    continue
                if isinstance(v, dict):
                    _index_marks(idx, v)
    return idx


def _index_marks(idx: dict, m: dict) -> bool:
    """Adds m's mark values not seen before; True when something was added."""
    added = False
    for key in CHECK_MARKS:
        val = m.get(key)
        if val is not None and str(val) not in idx.setdefault(key, {}):
            idx[key][str(val)] = marks_digest(m)
            added = True
    return added


def _photo_path(k: str) -> Path:
    return cur().photo(k) or cur().images / f"{k}.jpg"


def _image(k: str):
    p = _photo_path(k)
    key = str(p)
    if key not in _img_cache:
        img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR) if p.is_file() else None   # any path
        if img is None:
            raise HTTPException(404, "PHOTO_MISSING")
        _img_cache[key] = img
    return _img_cache[key]


@app.get("/api/v1/health")
def health():
    return {"ok": True, "kitchens": len(kitchens())}


@app.get("/api/v1/kitchens")
def list_kitchens():
    out = []
    for k in kitchens():
        maps = [s for s in BASES if (lambda m: m is not None and m.is_file())(cur().map_path(s, k))]
        edits = [s for s in BASES if _edit_paths(k, s)[0].is_file()]
        checked = [s for s in edits if _owner_checked(_edit_paths(k, s)[0])]
        out.append({"id": k, "maps": maps, "edits": edits, "checked": checked})
    return {"kitchens": out}


@app.get("/api/v1/kitchens/{k}/photo")
def photo(k: str):
    p = _photo_path(_check_k(k))
    if not p.is_file():
        raise HTTPException(404, "PHOTO_MISSING")
    media = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
    return FileResponse(p, media_type=media, headers={"Cache-Control": "no-store"})


@app.get("/api/v1/kitchens/{k}/maps/{source}")
def get_map(k: str, source: str):
    _check_k(k)
    if source in BASES:
        p = cur().map_path(source, k)
        if p is None:
            raise HTTPException(404, "MAP_MISSING")
    elif source.startswith("edit-") and source[5:] in BASES:
        p = _edit_paths(k, source[5:])[0]
    else:
        raise HTTPException(404, "UNKNOWN_SOURCE")
    if not p.is_file():
        raise HTTPException(404, "MAP_MISSING")
    m = json.loads(p.read_text(encoding="utf-8"))
    if HANDLE_WARM and isinstance(m, dict) and m.get("fronts"):
        threading.Thread(target=_warm_handles, args=(k, m), daemon=True).start()     # T-156 r2
    return m


class SaveBody(BaseModel):
    map: dict


@app.put("/api/v1/kitchens/{k}/maps/edit-{base}")
def save_map(k: str, base: str, body: SaveBody):
    _check_k(k)
    if base not in BASES:
        raise HTTPException(404, "UNKNOWN_SOURCE")
    p, _ = _edit_paths(k, base)
    p.parent.mkdir(parents=True, exist_ok=True)
    # T-154 (rulebook a2, r4): a mark value seen before is kept only on the map it was first saved with; a new value is
    # a fresh check (the same rule as the cloud put_map, cloud/mapdoc.stale_marks); seen values in <base>.marks.json
    idx = _marks_index(k, base, {key: body.map.get(key) for key in CHECK_MARKS})
    for key in stale_marks(body.map, lambda key, val: idx.get(key, {}).get(str(val))):
        body.map.pop(key, None)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(body.map, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)
    # every saved version, oldest first: lets undo go back past a reload or a crash
    line = json.dumps(body.map, ensure_ascii=False, separators=(",", ":"))
    h = _history_path(k, base)
    last = None
    if h.is_file():
        with h.open("rb") as f:
            try:
                f.seek(-min(h.stat().st_size, 2_000_000), os.SEEK_END)
            except OSError:
                f.seek(0)
            tail = f.read().decode("utf-8", errors="replace").rstrip("\n").rsplit("\n", 1)
            last = tail[-1] if tail else None
    appended = line != last
    if appended:
        with h.open("a", encoding="utf-8", newline="\n") as f:     # "\n" only, so the repeat check above matches
            f.write(line + "\n")
    # written after every history append (r5: kept newer than the history, so the next save need not rebuild it)
    if _index_marks(idx, body.map) or appended or not _marks_index_path(k, base).is_file():
        _marks_index_path(k, base).write_text(json.dumps(idx, ensure_ascii=False), encoding="utf-8")
    return {"saved": True, "at": datetime.now(timezone.utc).isoformat()}


@app.get("/api/v1/kitchens/{k}/history/{base}")
def get_history(k: str, base: str, limit: int = 200):
    _check_k(k)
    if base not in BASES:
        raise HTTPException(404, "UNKNOWN_SOURCE")
    h = _history_path(k, base)
    if not h.is_file():
        return {"versions": []}
    lines = [x for x in h.read_text(encoding="utf-8").splitlines() if x.strip()]
    return {"versions": [json.loads(x) for x in lines[-max(1, min(limit, HISTORY_LIMIT)):]]}


class LogBody(BaseModel):
    base: str
    events: list[dict] = Field(max_length=500)


@app.post("/api/v1/kitchens/{k}/log")
def append_log(k: str, body: LogBody):
    _check_k(k)
    if body.base not in BASES:
        raise HTTPException(404, "UNKNOWN_SOURCE")
    _, p = _edit_paths(k, body.base)
    p.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat()
    with p.open("a", encoding="utf-8") as f:
        for e in body.events:
            f.write(json.dumps({"server_t": now, **e}, ensure_ascii=False) + "\n")
    return {"logged": len(body.events)}


class FeedbackBody(BaseModel):
    screen: str = Field(min_length=1, max_length=40)
    text: str = Field(min_length=1, max_length=5000)
    kitchen: str | None = Field(default=None, max_length=200)
    base: str | None = Field(default=None, max_length=20)
    t: str | None = Field(default=None, max_length=40)     # client time (ISO); every free-text field is capped


@app.post("/api/v1/feedback")
def feedback(body: FeedbackBody):
    """D-101: feedback in every mode and screen. A kitchen is attached when there is one, never required. With a
    kitchen it also goes into that kitchen's edit log (as before, where the backlog notes are read from)."""
    if body.kitchen is not None:
        _check_k(body.kitchen)
        if body.base not in BASES:
            raise HTTPException(404, "UNKNOWN_SOURCE")
    now = datetime.now(timezone.utc).isoformat()
    ev = {"t": body.t or now, "op": "feedback", "screen": body.screen, "text": body.text}
    if body.kitchen is not None:
        ev.update(k=body.kitchen, base=body.base)
        append_log(body.kitchen, LogBody(base=body.base, events=[ev]))
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with (DATA_DIR / "feedback.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"server_t": now, **ev}, ensure_ascii=False) + "\n")
    return {"logged": 1}


class SnapBody(BaseModel):
    kitchen: str
    map: dict
    names: list[str] = Field(min_length=1, max_length=60)
    search_px: float = SNAP_DEFAULT_PX


def snap_lines(spec: dict, img, names: list[str], search_px: float) -> dict:
    """Photo snap (line_fit F2: each line may shift / tilt up to search_px, the closest strong edge wins).
    Only fronts that use one of `names` are passed in, and only `names` are returned."""
    want = set(names)
    lines = spec.get("lines", {})
    fronts = [f for f in spec.get("fronts", [])
              if len(f.get("sides", [])) == 4 and all(s in lines for s in f["sides"]) and want & set(f["sides"])]
    sub = {"lines": lines, "fronts": fronts, "fixed_lines": spec.get("fixed_lines", [])}
    new, rep = line_fit.fit_lines(sub, img, {"search_px": float(search_px)})
    by = {e["name"]: e for e in rep["lines"]}
    out = {}
    for n in names:
        e = by.get(n, {"name": n, "action": "not_used_by_a_front"})
        out[n] = {"line": new["lines"].get(n, lines.get(n)), "action": e.get("action"),
                  "shift_px": e.get("shift_px"), "resp_now": e.get("resp_now"), "resp_new": e.get("resp_new")}
    return out


class StraightenBody(BaseModel):
    kitchen: str
    map: dict


# I18 (owner D-69: "yes, unless the picture is clearly different"): every line is turned to its vanishing point
# (vp_correct, T7) unless the photo clearly shows the old line is right (flag_photo_disagrees), a handle would be
# crossed (flag_handle), the line is far off (flag_too_far: likely another surface) or belongs to no wall.
APPLY_STRAIGHTEN = {"fixed", "fixed_angle_only", "suggest_unconfirmed"}
# T-156 (D-27 hard rule, rulebook a4): the photo's handles as the renderer finds them (build_mask, kitchens pack). Found
# even when the pack paints them over (D-185 / D-287 remove them only in the finished picture), so the rule always acts.
STRAIGHTEN_HANDLE_PACK = {"handles": {"enabled": True, "paint_over": False}}


def _detect_handles(spec: dict, img):
    """The detection itself, no cache: `build_mask(...)["_aux"]["handles"]` (as Ruler's T7 bench)."""
    from engine.masks import build_mask
    from engine.renderer import to_lab
    from engine.rulepack import load_pack
    _, _, info = build_mask(img, to_lab(img), spec, load_pack("kitchens", STRAIGHTEN_HANDLE_PACK))
    return info["_aux"]["handles"]


# T-156 r2: the detection costs seconds (median 6.6 s on the bench), so it runs once per photo and is kept in memory
# (never on disk). Key: the photo's pixels (SHA-256) + HANDLE_DETECTOR_VERSION (hash of the detector's code, the pack
# and the settings below), so a changed photo or detector never reuses a mask. The same map again gets the stored mask
# (byte for byte the fresh one). After an edit only the fronts that are new, changed in any field, or moved more than
# HANDLE_REUSE_PX at a corner since they were detected are detected again (alone); the others keep their handles
# (a handle is a thing in the photo: a front's edge moving a few px does not move it). A changed map-wide field
# (occluders, cavities, ...) detects everything again.
HANDLE_REUSE_PX = 12.0          # = vp_correct max_fix_px: the most a straighten moves a line it applies
HANDLE_CACHE_PHOTOS = 8
HANDLE_CACHE_MAPS = 4           # exact-map masks kept per photo
HANDLE_WARM = True              # detect in the background when the editor opens a photo's map
_HANDLE_FILES = ("engine/masks.py", "engine/renderer.py", "engine/harness.py", "engine/quads.py", "engine/rulepack.py",
                 "vendor/yuval/agent/geom.py", "packs/kitchens/rules.json")


def _handle_detector_version() -> str:
    h = hashlib.sha256()
    for f in _HANDLE_FILES:
        h.update((Path(__file__).parent / f).read_bytes())
    h.update(json.dumps([STRAIGHTEN_HANDLE_PACK, HANDLE_REUSE_PX], sort_keys=True).encode())
    return h.hexdigest()[:16]


HANDLE_DETECTOR_VERSION = _handle_detector_version()
_handle_cache: "OrderedDict[str, dict]" = OrderedDict()
_handle_lock = threading.Lock()


def _sig(x) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True, default=str).encode()).hexdigest()


def _photo_key(img) -> str:
    h = hashlib.sha256(str(img.shape).encode())
    h.update(np.ascontiguousarray(img).data)
    return h.hexdigest() + ":" + HANDLE_DETECTOR_VERSION


def _piece(mask, quad):
    """The handle pixels inside the front's box (a crop, so a photo's cache stays small)."""
    H, W = mask.shape
    x0, y0 = np.floor(quad.min(0)).astype(int) - 2
    x1, y1 = np.ceil(quad.max(0)).astype(int) + 3
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    return (y0, x0, mask[y0:y1, x0:x1].copy()) if x1 > x0 and y1 > y0 else (0, 0, np.zeros((0, 0), bool))


def straighten_handles(spec: dict, img, cache: bool = True):
    """Bool mask (H, W) of the handles in the photo, found inside the map's fronts. Fronts without four drawn sides
    are left out, as in snap. Do not change the returned array (it may be the cached one)."""
    from engine.quads import quads
    lines = spec.get("lines", {})
    fronts = [f for f in spec.get("fronts", []) if len(f.get("sides", [])) == 4 and all(s in lines for s in f["sides"])]
    if not fronts:
        return np.zeros(img.shape[:2], bool)
    sub = {**spec, "fronts": fronts}
    if not cache:
        return _detect_handles(sub, img)
    pk, ms = _photo_key(img), _sig(sub)
    rest = _sig({k: v for k, v in sub.items() if k not in ("lines", "fronts")})
    with _handle_lock:                                   # one detection at a time; a straighten waits for a warm-up
        ent = _handle_cache.get(pk)
        if ent is not None:
            _handle_cache.move_to_end(pk)
            if ms in ent["maps"]:
                ent["maps"].move_to_end(ms)
                return ent["maps"][ms]
        Q = quads(sub)
        if ent is None or ent["rest"] != rest:
            ent = {"rest": rest, "maps": OrderedDict(), "fronts": {}}
        old = ent["fronts"]
        keep, todo = [], []
        for f in fronts:
            o = old.get(f["id"])
            same = (o is not None and o[0] == _sig(f)
                    and float(np.abs(Q[f["id"]] - o[1]).max()) <= HANDLE_REUSE_PX)
            (keep if same else todo).append(f)
        if todo:
            found = _detect_handles({**sub, "fronts": todo} if keep else sub, img)
            mask = found.copy()
        else:
            mask = np.zeros(img.shape[:2], bool)
        fr = {}
        for f in keep:
            o = old[f["id"]]
            y0, x0, pc = o[2]
            mask[y0:y0 + pc.shape[0], x0:x0 + pc.shape[1]] |= pc
            fr[f["id"]] = o
        for f in todo:
            fr[f["id"]] = (_sig(f), Q[f["id"]], _piece(found, Q[f["id"]]))
        ent["fronts"] = fr
        ent["maps"][ms] = mask
        while len(ent["maps"]) > HANDLE_CACHE_MAPS:
            ent["maps"].popitem(last=False)
        _handle_cache[pk] = ent
        _handle_cache.move_to_end(pk)
        while len(_handle_cache) > HANDLE_CACHE_PHOTOS:
            _handle_cache.popitem(last=False)
        return mask


def _warm_handles(k: str, spec: dict) -> None:
    """Background: detect a photo's handles once when its map opens (only if none are stored for it yet)."""
    try:
        img = _image(k)
        if _photo_key(img) in _handle_cache:
            return
        straighten_handles(spec, img)
    except HTTPException:                                # no photo: nothing to warm
        return
    except Exception as e:                               # a warm-up never fails a request; straighten will retry
        log_error(f"warm handles {k}", e)


def straighten_lines(spec: dict, img) -> dict:
    """name -> {line, action, apply, shift_px} for every line the corrector looked at. A line whose move would cross
    more of a handle than before is kept (flag_handle, not applied; D-27), unless the joint runs under it (D-36)."""
    h, w = img.shape[:2]
    new, rep = vp_correct.correct_map(spec, (w, h), img, handles=straighten_handles(spec, img))
    out = {}
    for e in rep["lines"]:
        n, a = e["name"], e.get("action", "")
        line = e.get("suggested") if a == "suggest_unconfirmed" else new["lines"].get(n)
        out[n] = {"line": line, "action": a, "apply": a in APPLY_STRAIGHTEN and line is not None,
                  "shift_px": e.get("shift_px")}
    return out


@app.post("/api/v1/straighten")
def straighten(body: StraightenBody):
    _check_k(body.kitchen)
    t0 = time.perf_counter()
    try:
        res = straighten_lines(body.map, _image(body.kitchen))
    except Exception as e:
        log_error(f"straighten {body.kitchen}", e)
        raise HTTPException(422, f"STRAIGHTEN_FAILED:{type(e).__name__}")
    return {"lines": res, "ms": round((time.perf_counter() - t0) * 1000), "engine": vp_correct.__version__}


@app.post("/api/v1/snap")
def snap(body: SnapBody):
    _check_k(body.kitchen)
    if not (0 < body.search_px <= SNAP_MAX_PX):
        raise HTTPException(422, "SEARCH_PX_RANGE")
    t0 = time.perf_counter()
    try:
        res = snap_lines(body.map, _image(body.kitchen), body.names, body.search_px)
    except Exception as e:                       # say what failed, keep the server up, keep a record
        log_error(f"snap {body.kitchen} {body.names}", e)
        raise HTTPException(422, f"SNAP_FAILED:{type(e).__name__}")
    return {"lines": res, "ms": round((time.perf_counter() - t0) * 1000), "engine": line_fit.__version__}


# --- review (T-111, D-230): the owner's verdict on each draft map, tied to the draft's hash ---------------------------
def _sha256(p: Path) -> str | None:
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        return None


def _answers(k: str, base: str) -> dict[str, dict]:
    """The latest review answer per draft hash, from the kitchen's edit log."""
    p = _edit_paths(k, base)[1]
    out: dict[str, dict] = {}
    if not p.is_file():
        return out
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("op") == "review" and isinstance(e.get("map_sha256"), str):
            out[e["map_sha256"]] = e
    return out


@app.get("/api/v1/review")
def get_review():
    s = cur()
    if not s.review:
        return {"base": None, "name": s.folder.name, "items": [], "next": 0}
    items = []
    for k in kitchens():
        h = _sha256(s.map_path(s.review, k))
        if h is None:                    # no draft for this kitchen: nothing to review
            continue
        given = _answers(k, s.review)
        a = given.get(h)
        # changed = answered before, but for an earlier draft (the engine remapped it): the owner is told, not left to guess
        items.append({"id": k, "hash": h, "answer": a.get("answer") if a else None,
                      "where": a.get("where") if a else None, "at": a.get("server_t") if a else None,
                      "changed": a is None and bool(given)})
    nxt = next((i for i, x in enumerate(items) if x["answer"] is None), len(items))
    return {"base": s.review, "name": s.folder.name, "items": items, "next": nxt}


class AnswerBody(BaseModel):
    answer: Literal["right", "wrong", "fix"]
    hash: str = Field(min_length=64, max_length=64)                      # sha256 of the draft the owner saw
    where: list[float] | None = Field(default=None, min_length=2, max_length=2)   # "wrong": optional spot (image px)
    t: str | None = Field(default=None, max_length=40)                   # client time (ISO)


@app.post("/api/v1/review/{k}")
def post_answer(k: str, body: AnswerBody):
    s = cur()
    if not s.review:
        raise HTTPException(404, "NOT_A_REVIEW_SET")
    _check_k(k)
    if body.where is not None and body.answer != "wrong":
        raise HTTPException(422, "WHERE_ONLY_WRONG")
    if _sha256(s.map_path(s.review, k)) != body.hash:
        raise HTTPException(409, "DRAFT_CHANGED")                         # the answer must be for the exact draft seen
    ev = {"t": body.t or datetime.now(timezone.utc).isoformat(), "k": k, "base": s.review, "op": "review",
          "answer": body.answer, "map_sha256": body.hash, "where": body.where}
    if body.answer == "fix":
        fh = _sha256(_edit_paths(k, s.review)[0])
        if fh is None:
            raise HTTPException(409, "FIX_NOT_SAVED")
        ev["fix_sha256"] = fh
    append_log(k, LogBody(base=s.review, events=[ev]))
    return {"logged": 1, **{x: ev[x] for x in ("answer", "map_sha256")}}


# --- sets: one editor, any folder (D-84) ------------------------------------------------------------------------
RECENT_MAX = 8


def _recent_file() -> Path:
    return DATA_DIR / "recent-sets.json"


def _recent() -> list[str]:
    try:
        r = json.loads(_recent_file().read_text(encoding="utf-8"))
        return [x for x in r if isinstance(x, str)][:RECENT_MAX]
    except (OSError, ValueError):
        return []


def _set_info() -> dict:
    s = cur()
    known = [str(p) for p in (APP_DIR / "data" / "bench", APP_DIR / "data" / "own-kitchen") if p.is_dir()]
    recent = [r for r in dict.fromkeys(_recent() + known) if Path(r).is_dir()]
    return {"path": str(s.folder), "name": s.folder.name, "kitchens": len(kitchens()), "recent": recent}


@app.get("/api/v1/set")
def get_set():
    return _set_info()


class SetBody(BaseModel):
    path: str = Field(min_length=1, max_length=1000)


@app.post("/api/v1/set")
def open_set(body: SetBody):
    global _set
    s = load_set(Path(body.path))
    made = ensure_maps(s)
    _set = s
    _img_cache.clear()
    r = [str(s.folder)] + [x for x in _recent() if x != str(s.folder)]
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        _recent_file().write_text(json.dumps(r[:RECENT_MAX], ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return {**_set_info(), "made_maps": made}


def _counts(d: Path) -> tuple[int, int]:
    """Photos and maps directly in a folder or its images/ and map folders (a quick look, capped)."""
    photos = maps = 0
    for sub in (d, d / "images", d / "bench_d42", d / "maps"):
        try:
            for i, p in enumerate(sub.iterdir()):
                if i > 2000:
                    break
                ext = p.suffix.lower()
                photos += ext in PHOTO_EXT
                maps += ext == ".json" and sub.name in ("bench_d42", "maps")
        except OSError:
            continue
    return photos, maps + (1 if (d / "set.json").is_file() else 0)


@app.get("/api/v1/browse")
def browse(path: str = ""):
    """Folder list for the Browse dialog. Names only - nothing is read inside the files."""
    if not path:
        drives = [f"{c}:\\" for c in "CDEFGHIJKLMNOPQRSTUVWXYZ" if Path(f"{c}:\\").exists()]
        return {"path": "", "parent": None, "dirs": [{"name": d, "path": d, "photos": 0, "maps": 0} for d in drives]}
    d = Path(path).resolve()
    if not d.is_dir():
        raise HTTPException(404, "FOLDER_MISSING")
    dirs = []
    try:
        for p in sorted(d.iterdir(), key=lambda x: x.name.lower()):
            if not p.is_dir() or p.name.startswith((".", "$")) or p.name in ("node_modules", "__pycache__"):
                continue
            ph, mp = _counts(p)
            dirs.append({"name": p.name, "path": str(p), "photos": ph, "maps": mp})
    except OSError:
        raise HTTPException(403, "FOLDER_LOCKED")
    ph, mp = _counts(d)
    parent = str(d.parent) if d.parent != d else ""
    return {"path": str(d), "parent": parent, "dirs": dirs, "photos": ph, "maps": mp}


_start = os.environ.get("RULER_SET") or next((r for r in _recent() if Path(r).is_dir()), None)
if _start:                       # no RULER_SET: the folder used last (none yet: the bench in place, as before)
    _set = load_set(Path(_start))
    ensure_maps(_set)
