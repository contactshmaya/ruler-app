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
  POST /api/v1/snap                             -> photo snap of the given lines (engine/line_fit.fit_lines)
Errors are written to data/server-errors.log (time, request, error; never image bytes).
"""
import json
import os
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from engine import line_fit, vp_correct

APP_DIR = Path(__file__).resolve().parent.parent
RULER_DIR = Path(os.environ.get("RULER_DIR", APP_DIR.parent / "Ruler"))
DATA_DIR = Path(os.environ.get("RULER_APP_DATA", APP_DIR / "data"))

SOURCES = {
    "hand": lambda k: RULER_DIR / "bench_d42" / f"{k}.json",
    "agent": lambda k: RULER_DIR / "output" / "T7_agent_maps" / f"{k}.json",
    "best": lambda k: RULER_DIR / "output" / "T7_render_truth" / "maps" / f"{k}_best.json",
}
BASES = tuple(SOURCES)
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


def kitchens() -> list[str]:
    d = RULER_DIR / "bench_d42"
    return sorted(p.stem for p in d.glob("*.json")) if d.is_dir() else []


def _check_k(k: str) -> str:
    if k not in kitchens():                      # whitelist: also blocks any path tricks
        raise HTTPException(404, "UNKNOWN_KITCHEN")
    return k


def _edit_paths(k: str, base: str) -> tuple[Path, Path]:
    d = DATA_DIR / "edits" / k
    return d / f"{base}.json", d / f"{base}.log.jsonl"


def _owner_checked(p: Path) -> bool:
    """The owner marked this edited map as checked (D-70 / D-77)."""
    try:
        return bool(json.loads(p.read_text(encoding="utf-8")).get("owner_checked"))
    except (OSError, ValueError, AttributeError):
        return False


def _history_path(k: str, base: str) -> Path:
    return DATA_DIR / "edits" / k / f"{base}.history.jsonl"


def _photo_path(k: str) -> Path:
    return RULER_DIR / "images" / f"{k}.jpg"


def _image(k: str):
    if k not in _img_cache:
        img = cv2.imread(str(_photo_path(k)), cv2.IMREAD_COLOR)
        if img is None:
            raise HTTPException(404, "PHOTO_MISSING")
        _img_cache[k] = img
    return _img_cache[k]


@app.get("/api/v1/health")
def health():
    return {"ok": True, "kitchens": len(kitchens())}


@app.get("/api/v1/kitchens")
def list_kitchens():
    out = []
    for k in kitchens():
        maps = [s for s in BASES if SOURCES[s](k).is_file()]
        edits = [s for s in BASES if _edit_paths(k, s)[0].is_file()]
        checked = [s for s in edits if _owner_checked(_edit_paths(k, s)[0])]
        out.append({"id": k, "maps": maps, "edits": edits, "checked": checked})
    return {"kitchens": out}


@app.get("/api/v1/kitchens/{k}/photo")
def photo(k: str):
    p = _photo_path(_check_k(k))
    if not p.is_file():
        raise HTTPException(404, "PHOTO_MISSING")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/v1/kitchens/{k}/maps/{source}")
def get_map(k: str, source: str):
    _check_k(k)
    if source in SOURCES:
        p = SOURCES[source](k)
    elif source.startswith("edit-") and source[5:] in BASES:
        p = _edit_paths(k, source[5:])[0]
    else:
        raise HTTPException(404, "UNKNOWN_SOURCE")
    if not p.is_file():
        raise HTTPException(404, "MAP_MISSING")
    return json.loads(p.read_text(encoding="utf-8"))


class SaveBody(BaseModel):
    map: dict


@app.put("/api/v1/kitchens/{k}/maps/edit-{base}")
def save_map(k: str, base: str, body: SaveBody):
    _check_k(k)
    if base not in BASES:
        raise HTTPException(404, "UNKNOWN_SOURCE")
    p, _ = _edit_paths(k, base)
    p.parent.mkdir(parents=True, exist_ok=True)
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
    if line != last:
        with h.open("a", encoding="utf-8", newline="\n") as f:     # "\n" only, so the repeat check above matches
            f.write(line + "\n")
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


def straighten_lines(spec: dict, img) -> dict:
    """name -> {line, action, apply, shift_px} for every line the corrector looked at."""
    h, w = img.shape[:2]
    new, rep = vp_correct.correct_map(spec, (w, h), img)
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
