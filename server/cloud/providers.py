"""Engines behind adapters: the automatic map (paid) and the recolour render ($0).

Automatic map
- `AgentMapProvider` (in `ai_provider.py`, T-011): the Claude agent maps of `Ruler/tests/run_t7_agent_maps.py`
  (our copy of Yuval's agent in `vendor/yuval/agent/`). Not ready (→ AUTO_MAP_OFF) until RULER_RELAY (the D-172
  budget relay; then no key is read) or ANTHROPIC_API_KEY is set.
- `FakeMapProvider` – $0, development / tests / staging only (refused in production): finds light rectangles in the
  photo (works on the synthetic kitchen) and returns them as a map. A recorded-response stand-in, not an engine.

Render
- `YuvalRenderEngine` – Yuval's renderer (D-18, D-105): our copy of `export_web.render_job` under
  server/vendor/yuval/agent/ (SOURCES.md), changed to also return the final array and its paint mask, so the job
  runner runs assert_no_bleed on the array before encoding. Rendered at the photo's own size (no resize), slab,
  default handles. Glass and fronts left out of the quote are taken out of the map first (owner 2026-11-29, I6),
  except "paint, don't quote" fronts (not_quoted 'paint_only', T-131: can't be measured in this photo), which are
  painted; side panels (type "panel") go in as kind "panel" fronts, so they are painted too (T-132 B).
  Textures / colour library from RENDER_ASSETS_DIR (never in git; staging / production: downloaded at start-up from
  the private bucket and checked, cloud/render_assets.py, T-036 – not ready until every file matches). One render at a time, each in its own process
  (the engine keeps module-level caches and switches); a render past its time is stopped and the lock freed.
  The engine gets an allow-listed map (`engine_map`), and its paint mask is cut to D-47 (fronts ∪ named extra
  areas + 3 px) computed from that map. Inside that, a front's paint ends at most 1 px past the map's line
  (`edge_limit`, D-115: one pixel out rather than an old-colour rim in); the bleed check still uses D-47. On outer
  edges that last pixel is paint and photo mixed by coverage (`soften_edges`, fix4: soft edges like the photo's).
  Along a narrow light strip between fronts the edge is re-mixed by the photo's own coverage (`strip_edges`,
  t010-strip: no stair steps, no old-colour rows, the strip's own rows not painted over).
- Both engines: the part of a front hidden behind another front (`behind`, I8) is never painted (`keep_hidden`).
  D-288 (T-129 r3): a plinth is never in front of a front - a plinth named in a front's `behind` covers nothing, and
  where a plinth's quad overlaps a front the front is drawn (photo_base.RULER_PLINTH_RECESSED), whatever the lists say.
  When the covering front is painted too, its face comes from a second render without the hidden front, so the
  hidden front's estimated edges and joint lines never land on it (`covered_by_painted`).
- The render process gets an allow-listed environment (`child_env`): no keys, no service settings.
- Open doors (D-108): a door's `state` + `leaf` reach the engine; the inside of the open door (its leaf near the door,
  `leaf_areas`) is a D-47 area.
- Seam gaps (T-128, D-286): a map's `seam_gaps` entry (engine/seam_gap.py: a same-material seam's line on the photo's
  gap centre, with the gap's width) reaches the engine only through the allow-list (`engine_seam_gaps`: a line of the
  map, 0 < gap_px <= SEAM_GAP_CAP_PX, the line still where the step put it). Within gap_px / 2 of that line the render
  keeps the photo (`keep_seam_gaps`): each front is painted up to its own side of the gap.
- Both engines, T-144 (the D-288 twin, "the worktop wins"): where a top-row base front's top line runs over the
  worktop's lip, the photo stays in that band (`keep_worktop`, engine/worktop_band.py; guarded, cut downward only,
  inside the front; the map and the quote are not changed). The info lists each trimmed front with its trimmed height
  and each front the guard refused (`worktop_band`); the job result carries both.
- Both engines, T-147 (the D-288 mirror, "a front never paints over a measured plinth"): where a painted front's quad
  runs down past a plinth's top line and the photo shows the front ending on that line, the render copy of the map
  takes the plinth's top line as that front's bottom (`clip_plinths`, engine/plinth_clip.py; guarded, bottom only,
  never wider; the saved map and the quote are not changed). The info lists each clipped front and each front the
  guard refused (`plinth_clip`); the job result carries both.
- `FakeRenderEngine` – $0 flat recolour inside the front quads (keeps the photo's light), for tests and staging.
Every engine returns (out_bgr, paint_mask, info); the job runner refuses the render if any pixel outside the mask
changed (engine/qa.assert_no_bleed, app-CLAUDE §0).
"""
import contextlib
import json
import logging
import os
import pickle
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from typing import Protocol

import cv2
import numpy as np

from engine.masks import recessed_ids
from engine.quads import quads

from .diag import SERVER_DIR, scrub

log = logging.getLogger("ruler.engine.render")


class NotConfigured(RuntimeError):
    pass


class ProviderError(RuntimeError):
    """The paid service failed. `cost_usd` = what it charged anyway (often 0). `trace` (T-094): the per-turn trace of
    the run so far (ids, timings, token counts, tool names only), or None."""

    def __init__(self, what: str, cost_usd: float = 0.0, trace: list | None = None):
        super().__init__(what)
        self.cost_usd = cost_usd
        self.trace = trace


class ConsentMissing(ProviderError):
    """T-039: the job has no per-photo provider consent (`params.provider_consent` is not true). Raised before any
    request, so it costs $0; job reason PROVIDER_CONSENT_REQUIRED."""

    def __init__(self, what: str = "no provider consent"):
        super().__init__(what, 0.0)


class BlurFailed(ProviderError):
    """T-039: the privacy blur (cloud/privacy_blur.py) raised. Nothing was sent ($0); job reason BLUR_FAILED."""

    def __init__(self, what: str = "blur failed"):
        super().__init__(what, 0.0)


def has_provider_consent(job_params) -> bool:
    """T-039 (D-209): the photo may go to the AI provider only with the carpenter's tap on the notice."""
    return isinstance(job_params, dict) and job_params.get("provider_consent") is True


@dataclass
class MapResult:
    map: dict
    cost_usd: float
    info: dict


class MapProvider(Protocol):
    name: str
    service: str
    ready: bool
    def auto_map(self, image_bgr: np.ndarray, job_params: dict | None = None) -> MapResult: ...


class RenderEngine(Protocol):
    name: str
    ready: bool
    # T-141: an engine may also take style= / handles= (keyword only, sent only when the job has a design)
    def render(self, image_bgr: np.ndarray, map_doc: dict, color_hex: str) -> tuple[np.ndarray, np.ndarray, dict]: ...


class OffMapProvider:
    name, service, ready = "off", "none", False

    def auto_map(self, image_bgr, job_params=None):
        raise NotConfigured("AUTO_MAP_PROVIDER=off")


class FakeMapProvider:
    name, service, ready = "fake", "fake", True

    def __init__(self, cost_usd: float = 0.0, min_area_frac: float = 0.004):
        self.cost_usd, self.min_area_frac = cost_usd, min_area_frac

    def auto_map(self, image_bgr, job_params=None):
        # sends nothing anywhere, so no blur here (the blur runs in AgentMapProvider, before the only outside call)
        g = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
        bright = (g > 215).astype(np.uint8)
        n, _, st, _ = cv2.connectedComponentsWithStats(bright)
        H, W = g.shape
        lines, fronts = {}, []
        boxes = sorted((tuple(int(v) for v in st[i][:4]) for i in range(1, n)
                        if st[i][4] >= self.min_area_frac * H * W), key=lambda b: (b[1], b[0]))
        for i, (x, y, w, h) in enumerate(boxes, 1):
            t, r, b, l = f"T{i}", f"R{i}", f"B{i}", f"L{i}"
            lines[t] = [[0.0, float(y)], [float(W), float(y)]]
            lines[b] = [[0.0, float(y + h)], [float(W), float(y + h)]]
            lines[l] = [[float(x), 0.0], [float(x), float(H)]]
            lines[r] = [[float(x + w), 0.0], [float(x + w), float(H)]]
            # synthetic fixture: a front clearly wider than high is a drawer (T-009c, so the screens show drawers)
            fronts.append({"id": f"F{i}", "type": "front", "kind": "drawer" if w > 1.8 * h else "door", "sides": [t, r, b, l]})
        return MapResult({"lines": lines, "fronts": fronts}, self.cost_usd, {"fronts": len(fronts)})


def hex_to_bgr(color_hex: str) -> tuple[int, int, int]:
    h = color_hex.lstrip("#")
    return int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16)


def paints(front: dict) -> bool:
    """Glass is never recoloured (owner 2026-11-29). D-96: a front left out of the quote is painted only when it is
    "paint, don't quote" (not_quoted 'paint_only'); "the client keeps it" and old maps' plain quote false are not."""
    if front.get("type", "front") not in ("front", "panel") or front.get("kind") == "glass":
        return False
    return front.get("quote", True) is not False or front.get("not_quoted") == "paint_only"


def glass_painted(f: dict) -> bool:
    """Engine contract (Ruler T10 RESULT.md, 12-19): glass (type or kind glass) is painted with quote true, or with
    quote false + not_quoted 'paint_only'; never with no quote or 'not_replaced'."""
    return "glass" in (f.get("type"), f.get("kind")) and (
        f.get("quote") is True or (f.get("quote") is False and f.get("not_quoted") == "paint_only"))


def included_glass_painted(map_doc: dict) -> dict:
    """T-024 (D-178, the app's `glass` flag): a copy of the map where each glass front the engine contract paints
    (`glass_painted`) is a solid front of its kind (door / drawer / panel), so `paints` and `engine_map` paint it like
    any other front (a paint-only one loses its quote marks in this copy only, so `engine_map` keeps it). Other glass
    is left as it is (never painted)."""
    def solid(f: dict) -> dict:
        if not glass_painted(f):
            return f
        kind = f.get("kind") if f.get("kind") in ("drawer", "panel") else "door"
        # Eddie's frame-only glass paint (pane mask) will replace this whole-front paint
        g = {**f, "type": "panel" if kind == "panel" else "front", "kind": kind}
        if g.get("quote") is False:
            g.pop("quote")
            g.pop("not_quoted", None)
        return g
    return {**map_doc, "fronts": [solid(f) for f in map_doc.get("fronts", [])]}


class FakeRenderEngine:
    name, ready = "fake", True

    def render(self, image_bgr, map_doc, color_hex, style=None, handles=None):   # T-141: design ignored (colour only)
        H, W = image_bgr.shape[:2]
        map_doc, pc = clip_plinths(image_bgr, map_doc)   # T-147: a front never paints over a measured plinth
        mask = np.zeros((H, W), np.uint8)
        q = quads({"lines": map_doc["lines"], "fronts": [f for f in map_doc["fronts"] if paints(f)]})
        for poly in q.values():
            cv2.fillPoly(mask, [np.round(poly).astype(np.int32)], 1)
        mask = cv2.erode(mask, np.ones((3, 3), np.uint8)).astype(bool)
        out = image_bgr.copy()
        if mask.any():
            lab = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
            tgt = cv2.cvtColor(np.uint8([[hex_to_bgr(color_hex)]]), cv2.COLOR_BGR2LAB).astype(np.float32)[0, 0]
            Lm = float(np.median(lab[..., 0][mask]))
            rec = lab.copy()
            rec[..., 0] = np.clip(tgt[0] + (lab[..., 0] - Lm), 0, 255)
            rec[..., 1], rec[..., 2] = tgt[1], tgt[2]
            rec_bgr = cv2.cvtColor(rec.astype(np.uint8), cv2.COLOR_LAB2BGR)
            out[mask] = rec_bgr[mask]
        out, mask, hidden_px = keep_hidden(image_bgr, out, mask, map_doc)
        out, mask, wt_px, wt = keep_worktop(image_bgr, out, mask, map_doc)   # T-144: the worktop wins
        wt_band = worktop_band_mask(wt)                  # T-162: the band this render kept, off the JSON report
        return out, mask, {"painted_px": int(mask.sum()), "fronts": len(q), "hidden_px": hidden_px,
                           "worktop_px": wt_px, "worktop_band": wt, "worktop_band_mask": wt_band, "plinth_clip": pc}


class OffRenderEngine:
    name, ready = "off", False

    def render(self, image_bgr, map_doc, color_hex, style=None, handles=None):
        raise NotConfigured("RENDER_ENGINE=off")


YUVAL_AGENT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor", "yuval", "agent")
_YUVAL_LOCK = threading.Lock()


class RenderTimeout(RuntimeError):
    """The render did not finish in time; its process was stopped (the job runner answers TIMEOUT)."""


def _yuval_engine():
    if YUVAL_AGENT not in sys.path:
        sys.path.insert(0, YUVAL_AGENT)                  # Yuval's modules import each other by plain name
    import export_web                                    # noqa: E402 – our copy (vendor/yuval/agent)
    return export_web


# The map as the renderer gets it is an ALLOW-LIST (qa-auditor T-010): only what the render needs and what D-47
# names. Everything else a saved map may carry is dropped, because the engine widens its paint mask for it:
# `repairs` (any polygon), a top-level `_leaves` (the engine builds its own from the fronts), `config.seams` (a seam
# band of any width), `merge` (two fronts joined into one bigger one), `config` as a whole (the API renders slab with
# default handles). Kept: lines; fronts (their geometry and the labels the look reads); a door's `state` + `leaf`
# (D-108: the inside of an open door is a D-47 area - only a well-formed leaf, and the paint mask is cut to the leaf
# near its own door, see LEAF_REACH); `surfaces` (D-47's named strips / plinths); `occluders` and `fixed_lines` (they
# only keep paint off / keep lines still).
ENGINE_TOP_KEYS = ("lines", "fronts", "fixed_lines", "surfaces", "occluders")
# T-128 (D-286): `seam_gaps` is let through narrowly - only {line, gap_px} per entry, each naming a line of the map, with
# 0 < gap_px <= SEAM_GAP_CAP_PX and (when the entry has "at") the line still where the seam_gap step put it. It only
# KEEPS photo pixels (keep_seam_gaps) and drops the joint line on those sides; it never widens the paint mask, so T-010's
# "a seam band of any width" worry does not come back.
SEAM_GAP_CAP_PX = 12.0
ENGINE_FRONT_KEYS = ("id", "type", "kind", "group", "sides", "quote", "facing", "finish", "plinth", "state", "leaf")
ENGINE_SURFACE_KEYS = ("id", "type", "kind", "finish", "plinth", "poly", "holes")
DOOR_STATES = ("closed", "ajar", "open", "missing")
# An open door's leaf counts as D-47's "inside of an open door" only near its own door: within one door width left /
# right of the door's box and a quarter of its height above / below (a door swings about its hinge, so its leaf as
# photographed never reaches further). Leaf pixels past that keep the photo.
LEAF_REACH = (1.0, 0.25)


def _leaf_ok(lf) -> bool:
    if not isinstance(lf, (list, tuple)) or not 3 <= len(lf) <= 64:
        return False
    try:
        return all(len(pt) == 2 and all(np.isfinite(float(v)) for v in pt) for pt in lf)
    except (TypeError, ValueError):
        return False


def _engine_front(f: dict) -> dict:
    g = {k: f[k] for k in ENGINE_FRONT_KEYS if k in f}
    if g.get("state") not in DOOR_STATES:
        g.pop("state", None)
    if g.get("state") not in ("ajar", "open") or not _leaf_ok(g.get("leaf")):
        g.pop("leaf", None)
    if g.get("state") in ("ajar", "open") and "leaf" not in g:
        g.pop("state")                                    # an open door without a usable leaf: drawn as photographed
    # T-113 point 1: a plinth's run id (a label, no geometry: it only lets the pieces of one split plinth share their
    # light, render.RULER_PLINTH_RUN_LIGHT). Short strings on plinths only.
    rn = f.get("run")
    if f.get("type") == "plinth" and isinstance(rn, str) and 0 < len(rn) <= 64:
        g["run"] = rn
    return g


def _engine_paints(f: dict) -> bool:
    """A front `engine_map` hands the engine to paint: not glass, and in the quote - or out of it as "paint, don't
    quote" (D-96 not_quoted 'paint_only', T-131: "can't be measured in this photo"). Plain quote false ("not our
    work", old maps' switch) and 'not_replaced' stay out (not painted)."""
    if "glass" in (f.get("type"), f.get("kind")):
        return False
    return f.get("quote", True) is not False or f.get("not_quoted") == "paint_only"


def _engine_part(f: dict) -> dict:
    """T-132 B / T-131: the engine's copy of one front. A side panel (map type "panel") goes to the engine as type
    "front", kind "panel" - Yuval's engine paints only type "front" (render.py rows, geom.py front filters), and it
    already paints the agent's end panels that way - so the panel gets the front colour (priced as a panel by the
    quote, which never reads this copy). A paint-only front loses its quote marks in this copy only (the engine does not
    price; the quote reads the saved map)."""
    g = _engine_front(f)
    if g.get("type") == "panel":
        g["type"], g["kind"] = "front", "panel"
    if f.get("quote") is False and f.get("not_quoted") == "paint_only":
        g.pop("quote", None)
    return g


def underside_painted(map_doc: dict) -> dict:
    """T-149 (D-295): the underside strips the picture paints, {strip id: group of its cabinet's doors or None}. A strip
    (type "underside") is painted while its cabinet's cover mark is on; a strip no `underside_covers` entry names counts
    as on (the map found it; the app writes the entry once the carpenter taps the mark). Same rule as
    web/src/core/underside.ts `coverEntries`."""
    fronts = map_doc.get("fronts") or []
    by_id = {f.get("id"): f for f in fronts}
    named = {}
    for c in map_doc.get("underside_covers") or []:
        if isinstance(c, dict) and c.get("strip") in by_id:
            named.setdefault(c["strip"], []).append(c)
    out = {}
    for f in fronts:
        if f.get("type") != "underside":
            continue
        cs = named.get(f.get("id"))
        if cs and not all(c.get("cover") is True for c in cs):
            continue
        groups = [by_id[i].get("group") for c in (cs or []) for i in (c.get("fronts") or []) if i in by_id]
        out[f["id"]] = f.get("group") or next((g for g in groups if isinstance(g, str) and g), None)
    return out


def _engine_underside(f: dict, group) -> dict:
    """T-149: a painted underside goes to the engine as one of its own strips (type "strip", kind "underside", render.py
    header): the new colour on the photo's own luminance over the old finish's reflectance of its cabinet's doors
    (group), so it keeps the photo's shade (darker than the doors, an under-cabinet light spot still shows) and stays
    out of the rows, sizes, handles, plinth rule and seams, which only read type "front". No vendor change."""
    g = {"id": f["id"], "type": "strip", "kind": "underside", "sides": f["sides"]}
    if group:
        g["group"] = group
    return g


def engine_map(map_doc: dict, drop=()) -> dict:
    """The map as the renderer gets it (allow-list above). Fronts that must not be painted (glass, out of the quote
    unless paint-only) are left out, and so are the fronts in `drop`. Side panels go in as kind "panel" fronts; an
    underside strip goes in as an engine strip while its cover mark is on (T-149), else it is left out."""
    under = underside_painted(map_doc)                    # T-149: painted underside strips
    fronts = [_engine_underside(f, under[f["id"]]) if f.get("type") == "underside" else _engine_part(f)
              for f in map_doc["fronts"] if f.get("id") not in drop
              and (f.get("id") in under if f.get("type") == "underside" else _engine_paints(f))]
    out = {k: map_doc[k] for k in ENGINE_TOP_KEYS if k in map_doc}
    out["fronts"] = fronts
    gaps = engine_seam_gaps(map_doc)
    if gaps:
        out["seam_gaps"] = gaps
    if isinstance(out.get("surfaces"), list):
        out["surfaces"] = [{k: s[k] for k in ENGINE_SURFACE_KEYS if k in s} for s in out["surfaces"] if isinstance(s, dict)]
    return out


def engine_seam_gaps(map_doc: dict) -> list:
    """T-128: the allow-listed seam gaps, [{line, gap_px}] (see SEAM_GAP_CAP_PX)."""
    if not isinstance(map_doc.get("seam_gaps"), list) or not isinstance(map_doc.get("lines"), dict):
        return []
    from engine.seam_gap import valid_seam_gaps
    return [{"line": k, "gap_px": w} for k, w in valid_seam_gaps(map_doc, SEAM_GAP_CAP_PX).items()]


def keep_seam_gaps(image_bgr, out, mask, map_doc):
    """T-128 (D-286): within gap_px / 2 of each allow-listed seam gap's line, inside the fronts that use it, the render
    keeps the photo's gap. A pixel's share inside the gap is c = clip(gap_px / 2 + 0.5 - d, 0, 1) for its centre's
    distance d from the line (pixel i centred on coordinate i). Pixels fully inside the gap (c = 1) go back to the
    photo exactly and leave the mask. On the gap's border (0 < c < 1) new = out + c x (keep - out), where keep = the
    photo when it is darker (luma) than the render there, else the render (a border pixel holds part of the old face:
    never let that show lighter than the paint). Only pixels inside the mask change (bleed stays 0.00 %).
    Returns (out, mask, px kept as photo)."""
    gaps = engine_seam_gaps(map_doc)
    if not gaps or not mask.any():
        return out, mask, 0
    H, W = image_bgr.shape[:2]
    try:
        Q = quads({"lines": map_doc["lines"], "fronts": [f for f in map_doc.get("fronts", []) if paints(f)]})
    except (KeyError, TypeError, ValueError, np.linalg.LinAlgError):
        return out, mask, 0
    cov = np.zeros((H, W), np.float32)
    for g in gaps:
        k, w = g["line"], g["gap_px"]
        l = np.asarray(map_doc["lines"][k], float)
        L = float(np.linalg.norm(l[1] - l[0]))
        if L < 1e-6:
            continue
        u = (l[1] - l[0]) / L
        n = np.array([-u[1], u[0]])
        users = np.zeros((H, W), np.uint8)
        for f in map_doc.get("fronts", []):
            if k in f.get("sides", []) and f.get("id") in Q:
                cv2.fillPoly(users, [np.round(np.asarray(Q[f["id"]], float) * 16).astype(np.int32)], 1, cv2.LINE_8, 4)
        ys, xs = np.nonzero(cv2.dilate(users, np.ones((3, 3), np.uint8)))
        if not len(ys):
            continue
        d = np.abs((xs - l[0][0]) * n[0] + (ys - l[0][1]) * n[1])
        c = np.clip(0.5 * w + 0.5 - d, 0.0, 1.0).astype(np.float32)
        sel = c > 0
        np.maximum.at(cov, (ys[sel], xs[sel]), c[sel])
    band = mask & (cov > 0)
    if not band.any():
        return out, mask, 0
    gray = lambda a: cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(np.float32)
    darker = gray(image_bgr) <= gray(out)
    full = band & (cov >= 1.0)
    keep = np.where((darker | full)[..., None], image_bgr, out).astype(np.float32)
    res = out.copy()
    c = cov[band][:, None]
    o = out[band].astype(np.float32)
    res[band] = np.clip(np.round(o + c * (keep[band] - o)), 0, 255).astype(np.uint8)
    res[full] = image_bgr[full]
    return res, mask & ~full, int(full.sum())


def leaf_areas(shape, spec) -> np.ndarray:
    """D-108 / D-47: the inside of each open door = its leaf polygon, cut to LEAF_REACH around its own door."""
    H, W = shape[:2]
    m = np.zeros((H, W), bool)
    q = {f.get("id"): np.asarray(f["quad"], float) for f in spec.get("fronts", []) if f.get("quad") is not None}
    for lf in spec.get("_leaves") or []:
        qd = q.get(lf.get("id"))
        if qd is None:
            continue
        x0, y0 = qd.min(axis=0)
        x1, y1 = qd.max(axis=0)
        dx, dy = LEAF_REACH[0] * (x1 - x0), LEAF_REACH[1] * (y1 - y0)
        box = np.zeros((H, W), bool)
        box[max(0, int(np.floor(y0 - dy))):max(0, int(np.ceil(y1 + dy)) + 1),
            max(0, int(np.floor(x0 - dx))):max(0, int(np.ceil(x1 + dx)) + 1)] = True
        one = _raster(shape, [lf["poly"]], 4).reshape(H, 4, W, 4).any(axis=(1, 3))
        m |= one & box
    return m


def covered_by_painted(map_doc: dict, shape, s: int = 4):
    """I8, the other case: a painted front behind a front that is painted too. The engine draws the hidden front's
    estimated edges and joint lines across the covering front's face; there the render must come from a map without
    the hidden front. Returns (ids of the hidden fronts, mask of the covering fronts' faces outside the hidden fronts'
    visible parts) or None."""
    fronts = map_doc.get("fronts") or []
    by_id = {f.get("id"): f for f in fronts}
    pairs = [(f, [g for g in (f.get("behind") or []) if g != f.get("id") and g in by_id and paints(by_id[g])])
             for f in fronts if paints(f) and f.get("behind")]
    pairs = [(f, cov) for f, cov in pairs if cov]
    if not pairs:
        return None
    def quad(f):
        try:
            return quads({"lines": map_doc["lines"], "fronts": [f]})[f["id"]]
        except (KeyError, TypeError, ValueError, np.linalg.LinAlgError):
            return None
    cover = np.zeros((shape[0] * s, shape[1] * s), bool)
    visible = np.zeros_like(cover)
    ids = []
    for f, cov in pairs:
        qf, qc = quad(f), [quad(by_id[g]) for g in cov]
        qc = [c for c in qc if c is not None]
        if qf is None or not qc:
            continue
        ids.append(f["id"])
        c = _raster(shape, qc, s)
        cover |= c
        visible |= _raster(shape, [qf], s) & ~c
    if not ids:
        return None
    face = cover.reshape(shape[0], s, shape[1], s).any(axis=(1, 3)) \
        & ~visible.reshape(shape[0], s, shape[1], s).any(axis=(1, 3))
    return ids, face


def _raster(shape, polys, s=4):
    """Polygons -> boolean mask at s x the image size (for exact covered / visible maths before downsampling)."""
    H, W = shape[:2]
    m = np.zeros((H * s, W * s), np.uint8)
    for p in polys:
        cv2.fillPoly(m, [np.round(np.asarray(p, float) * s).astype(np.int32)], 1)
    return m.astype(bool)


def signed_dist_polys(shape, polys, reach: float) -> np.ndarray:
    """Signed distance of each pixel centre (pixel i centred on coordinate i, OpenCV's convention) to the union of the
    polygons, in px: negative inside, positive outside. Computed only within `reach` + 1 px of each polygon's box;
    +inf elsewhere. Outside the polygons it is the exact distance to the nearest outline."""
    H, W = shape[:2]
    sd = np.full((H, W), np.inf)
    for p in polys:
        p = np.asarray(p, float).reshape(-1, 2)
        if len(p) < 3 or not np.isfinite(p).all():
            continue
        x0, y0 = np.floor(p.min(axis=0) - reach - 1).astype(int)
        x1, y1 = np.ceil(p.max(axis=0) + reach + 1).astype(int)
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, W - 1), min(y1, H - 1)
        if x1 < x0 or y1 < y0:
            continue
        ys, xs = np.mgrid[y0:y1 + 1, x0:x1 + 1].astype(float)
        d = np.full(xs.shape, np.inf)
        for a, b in zip(p, np.roll(p, -1, axis=0)):    # distance to each side (segment)
            v = b - a
            t = np.clip(((xs - a[0]) * v[0] + (ys - a[1]) * v[1]) / max(float(v @ v), 1e-12), 0.0, 1.0)
            d = np.minimum(d, np.hypot(xs - a[0] - t * v[0], ys - a[1] - t * v[1]))
        # T-151: the sign from an exact even-odd test on the pixel centres. (A 16x cv2.fillPoly also filled centres up
        # to ~0.5 px past a right / bottom line: sd < 0 there, so the D-115 band never saw those pixels.)
        inside = np.zeros(xs.shape, bool)
        for a, b in zip(p, np.roll(p, -1, axis=0)):
            if a[1] != b[1]:
                cross = (a[1] > ys) != (b[1] > ys)
                xint = a[0] + (ys - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
                inside ^= cross & (xs < xint)
        inside &= d > 0                                  # a centre on the line counts as on it (sd 0), not inside
        win = sd[y0:y1 + 1, x0:x1 + 1]
        np.minimum(win, np.where(inside, -d, d), out=win)
    return sd


def near_polys(shape, polys, reach: float) -> np.ndarray:
    """Pixels whose centre (pixel i centred on coordinate i, OpenCV's convention) lies inside a polygon or at most
    `reach` px from its outline."""
    return signed_dist_polys(shape, polys, reach) <= reach + 1e-9


EDGE_SOFT_OUT_PX = 1.0  # fix4: the paint area = the front grown by this (D-115: paint up to 1 px past the line)
EDGE_SD_REACH = 9.0    # one signed distance map per render (speed follow-up), reach = the widest user (lift: 9 px)
EDGE_JOINT_PX = 7      # gaps narrower than this between painted areas are joints: never blended (= RULER_EDGE close_px)


EDGE_BAND_SRC_PX = 3.0  # T-151: a band pixel takes the paint of the front's nearest inner pixel within this


def soften_edges(image_bgr, out, mask, fronts_q, named=None, grow=EDGE_SOFT_OUT_PX, sd=None):
    """T-010 fix4 (owner 2026-12-15): soft outer edges like the photo's (its 20-80 % edge width is 0.5-0.75 px; a hard
    pixel edge is 0.1-0.5 px), by sub-pixel coverage. On a front's OUTER edge (no other painted front / named area
    within EDGE_JOINT_PX across it), a pixel just outside the map line becomes paint x c + photo x (1 - c), where
    c = the share of the pixel (1 x 1 px box around its centre) inside the paint area = the front grown by `grow` px
    (D-115: paint up to 1 px past the line), i.e. c = clip(grow + 0.5 - d, 0, 1) for the centre's distance d past the
    line. Inside the line and up to grow - 0.5 px out the paint stays full (no old-colour rim); the next pixel fades
    (20-80 % width 0.6 px). Only pixels inside the paint mask change, and only toward the photo: the area that may
    change never grows (bleed stays 0). T-151: "paint" = the engine's paint at the front's nearest inner pixel, and the
    band is every pixel 0 < d <= grow (the engine leaves the photo 0-0.5 px out on right / bottom sides). Joints
    between fronts are left as they are. `sd` = a shared
    signed_dist_polys of the same fronts with reach >= grow + 1 (same values where they matter). Returns (out, px)."""
    if not fronts_q:
        return out, 0
    H, W = image_bgr.shape[:2]
    if sd is None:
        sd = signed_dist_polys(image_bgr.shape, fronts_q, grow + 1)
    # T-151: the whole D-115 band (0 < sd <= grow), not only its outer half: the engine paints pixel centres inside
    # the line only (its raster sits ~0.4 px up-left of the map's line), so on right / bottom sides the pixels 0-0.5 px
    # out were the photo and a fade toward the photo could not paint them.
    ring = mask & (sd > 0) & (sd <= grow + 1e-9)            # the front's own band, not a named area's band
    if not ring.any():
        return out, 0
    body = sd <= 0
    if named is not None:
        body = body | named
    k = np.ones((EDGE_JOINT_PX, EDGE_JOINT_PX), np.uint8)
    joint = cv2.morphologyEx(body.astype(np.uint8), cv2.MORPH_CLOSE, k) > 0
    ring &= ~joint
    if not ring.any():
        return out, 0
    # T-151: the paint of a band pixel = the engine's paint at the nearest inner pixel of the front (sd <= -1, inside
    # the mask and painted), so the band is the front's own colour whatever the engine left there; no inner pixel
    # within EDGE_BAND_SRC_PX (a sliver of a front): the engine's own value, as before.
    src = mask & (sd <= -1.0) & np.any(out != image_bgr, axis=2)
    o = out[ring].astype(np.float32)
    if src.any():
        dist, lab = cv2.distanceTransformWithLabels((~src).astype(np.uint8), cv2.DIST_L2, 5,
                                                    labelType=cv2.DIST_LABEL_PIXEL)
        sy, sx = np.nonzero(src)
        ly = np.zeros(int(lab.max()) + 1, np.int64)
        lx = np.zeros_like(ly)
        ly[lab[sy, sx]], lx[lab[sy, sx]] = sy, sx
        near = dist[ring] <= EDGE_BAND_SRC_PX
        li = lab[ring]
        o[near] = out[ly[li[near]], lx[li[near]]].astype(np.float32)
    cov = np.clip(grow + 0.5 - sd[ring], 0.0, 1.0)[:, None]
    res = out.copy()
    ph = image_bgr[ring].astype(np.float32)
    res[ring] = np.clip(np.round(ph + cov * (o - ph)), 0, 255).astype(np.uint8)
    return res, int(ring.sum())


EDGE_LIFT_IN_PX = 3.0      # fix5: how far inside a front's line dark leftovers are lifted
EDGE_LIFT_PAINT_L = (110.0, 160.0)  # fix5: paint luma where lifting starts / is full (dark paint: no change)
EDGE_LIFT_RAMP = (4.0, 24.0)        # fix5: a pixel this much darker (luma) than the paint / the outside: none / full
EDGE_LIFT_MAX = 0.9                 # fix5: never replace a pixel fully (keeps some of the photo's fine texture)


def _local_mean(values, valid, k):
    """Mean of `values` (H x W x C float) over the valid pixels in a k x k box (or a (width, height) box); (mean,
    weight share)."""
    k = (k, k) if np.isscalar(k) else tuple(k)
    w = cv2.boxFilter(valid.astype(np.float32), -1, k, normalize=True, borderType=cv2.BORDER_CONSTANT)
    v = values * valid[..., None]
    s = cv2.boxFilter(v.astype(np.float32), -1, k, normalize=True, borderType=cv2.BORDER_CONSTANT)
    if s.ndim == 2:
        s = s[..., None]
    return s / np.maximum(w, 1e-6)[..., None], w


def lift_light_edges(image_bgr, out, mask, fronts_q, reach=EDGE_LIFT_IN_PX, sd=None):
    """T-010 fix5 (owner 2026-12-15, D-128): on LIGHT paint, dark leftovers of the old colour near a front's outer edge
    (and under a strip) show; Yuval's shrink-and-enlarge blur mixes them into the paint. Here, only inside the paint
    mask and only for pixels whose centre is at most `reach` px inside the map line (up to 0.5 px past it, the last
    fully painted pixel), a pixel darker than the local paint is pulled toward the local paint colour:
        new = out + w x (paint - out),  w = gate(paint luma) x min(ramp(paint - L), ramp(outside - L)) x EDGE_LIFT_MAX
    paint = mean of the rendered paint 4-9 px inside (15 x 15 box), outside = mean of the photo 1.5-5 px past the line
    outside the mask (11 x 11 box). gate = 0 at paint luma <= 110 (dark paint: nothing changes), 1 at >= 160. The
    pixel must also be darker than what lies beyond the edge: a dark gap / joint line or a shadow beyond the edge is
    real and stays; where nothing lies beyond (fronts touching) nothing changes. Only pixels inside the mask change
    (bleed stays 0.00 %); nothing paints outward. `sd` = a shared signed_dist_polys of the same fronts with
    reach >= EDGE_SD_REACH. Returns (out, px changed by > 0.5 luma)."""
    if not fronts_q or not mask.any():
        return out, 0
    if sd is None:
        sd = signed_dist_polys(image_bgr.shape, fronts_q, EDGE_SD_REACH)
    band = mask & (sd >= -reach - 1e-9) & (sd <= 0.5)
    if not band.any():
        return out, 0
    L = lambda a: cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(np.float32)
    of = out.astype(np.float32)
    paint_src = mask & (sd <= -4.0) & (sd >= -9.0)
    paint, pw = _local_mean(of, paint_src, 15)
    outside_src = (~mask) & (sd >= 1.5) & (sd <= 5.0)
    outside, ow = _local_mean(L(image_bgr)[..., None], outside_src, 11)
    band &= (pw > 1e-3) & (ow > 1e-3)
    if not band.any():
        return out, 0
    ys, xs = np.nonzero(band)
    p = paint[ys, xs]                                                   # local paint colour (BGR)
    pl = p @ np.array([0.114, 0.587, 0.299], np.float32)                # its luma
    lo = L(out)[ys, xs]
    ol = outside[ys, xs, 0]
    ramp = lambda d: np.clip((d - EDGE_LIFT_RAMP[0]) / (EDGE_LIFT_RAMP[1] - EDGE_LIFT_RAMP[0]), 0.0, 1.0)
    gate = np.clip((pl - EDGE_LIFT_PAINT_L[0]) / (EDGE_LIFT_PAINT_L[1] - EDGE_LIFT_PAINT_L[0]), 0.0, 1.0)
    w = (gate * np.minimum(ramp(pl - lo), ramp(ol - lo)) * EDGE_LIFT_MAX)[:, None]
    if not (w > 0).any():
        return out, 0
    o = of[ys, xs]
    new = np.clip(np.round(o + w * (p - o)), 0, 255).astype(np.uint8)
    res = out.copy()
    res[ys, xs] = new
    moved = np.abs(new.astype(np.float32) - o).max(1) > 0.5
    return res, int(moved.sum())


STRIP_IN_PX = (2.5, 4.0)   # t010-strip: pixels this far inside a front's line: fully / not at all re-mixed
STRIP_GAP_SD = 1.0         # t010-strip: strip (gap) reference pixels lie at least this far from every front's line
STRIP_MIN_CONTRAST = 40.0  # t010-strip: the strip must be this much lighter (luma) than the old front beside it
STRIP_BOX = 15             # t010-strip: box (px) of the local strip / old-front / paint references
STRIP_MIN_WIDTH_PX = 3.0   # t010-strip: the photo's strip must be at least this wide (a lit joint gap is ~1-2 px)
STRIP_SIDE_SHARE = 0.5     # t010-move2: a front side is a strip side when strip-edge pixels lie along >= this share
STRIP_JOINT_KEEP_PX = 3.0  # t010-move2: within this of a front's other sides, a pixel darker than the old front is a
                           # joint gap: paint x the photo's darkness ratio (the gap stays dark, as in the photo)
STRIP_LIGHT_PX = (12.0, 16.0)   # t010-move2: light beside a strip follows the photo fully to 12 px, fading out at 16
STRIP_LIGHT_REF_PX = 4.0   # t010-move2: the reference rows lie STRIP_LIGHT_PX[1] .. + this from the strip side
STRIP_LIGHT_BOX = 21       # t010-move2: box (px) of the per-row light references along the strip
STRIP_LIGHT_FROM_PX = 2.5  # t010-move2: rows nearer the strip hold its blur: strip_edges' re-mix handles them
STRIP_LIGHT_GAIN_MAX = 1.5  # t010-move2: sanity cap of the lift (a ratio of local means; the hp10 dips need <= 1.35)
STRIP_LIGHT_PHOTO_ROWS = 3.0   # t010-move2: the photo's row reference takes this many rows either side (grain)


def _seg_frame(a, b, inside_pt, x, y):
    """Coordinates of pixel centres (x, y) against segment a->b: t (0..1 along it) and d (px, + toward inside_pt)."""
    v = b - a
    ln = max(float(np.hypot(*v)), 1e-9)
    n = np.array([-v[1], v[0]]) / ln
    if float(np.dot(inside_pt - a, n)) < 0:
        n = -n
    t = ((x - a[0]) * v[0] + (y - a[1]) * v[1]) / (ln * ln)
    d = (x - a[0]) * n[0] + (y - a[1]) * n[1]
    return t, d


def _seg_dist(a, b, x, y):
    v = b - a
    t = np.clip(((x - a[0]) * v[0] + (y - a[1]) * v[1]) / max(float(v @ v), 1e-12), 0.0, 1.0)
    return np.hypot(x - a[0] - t * v[0], y - a[1] - t * v[1])


def _strip_sides(fronts_q, strip_px, shape):
    """t010-move2: [(front index, front quad, side index)] of the sides that run along a qualifying strip: strip-edge pixels
    (`strip_px`, the pixels strip_edges re-mixes) within 4.5 px of >= STRIP_SIDE_SHARE of the side's length."""
    H, W = shape[:2]
    near = cv2.dilate(strip_px.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    out = []
    for fi, q in enumerate(fronts_q or []):
        q = np.asarray(q, float).reshape(-1, 2)
        if len(q) < 3 or not np.isfinite(q).all():
            continue
        for i in range(len(q)):
            a, b = q[i], q[(i + 1) % len(q)]
            n = int(max(np.hypot(*(b - a)), 1.0))
            s = np.linspace(0.0, 1.0, n + 1)
            px = np.clip(np.round(a[0] + s * (b[0] - a[0])).astype(int), 0, W - 1)
            py = np.clip(np.round(a[1] + s * (b[1] - a[1])).astype(int), 0, H - 1)
            if near[py, px].mean() >= STRIP_SIDE_SHARE:
                out.append((fi, q, i))
    return out


def _strip_relight(image_bgr, out, mask, sides):
    """t010-move2 (owner-eye review h, hp10 spots a / b green, D-137): beside a strip, the engine shades the new front
    in a soft band 3-15 px deep (green: luma x0.73-0.83 against the rows 16-20 px in) that the photo does not have -
    the photo is x0.89-1.02 there. Here that band is lifted to the PHOTO's light: per front side along a strip, per
    1 px row at depth k from the side, with local means along the side (STRIP_LIGHT_BOX; pixels >= 3 px from the
    front's other sides; the photo's row mean over +-STRIP_LIGHT_PHOTO_ROWS rows, against its wood grain):
        gain = clip(min(photo_k / photo_ref, 1) / (render_k / render_ref), 1, STRIP_LIGHT_GAIN_MAX)
                                                                     ref = rows STRIP_LIGHT_PX[1] .. + REF_PX deep
    applied to the render (all channels), fully up to STRIP_LIGHT_PX[0] deep and fading to none at STRIP_LIGHT_PX[1].
    Lift only (never darker than the engine) and never above the photo's own reference level (no light the photo
    does not show, D-137); a band the photo really has stays. Only mask pixels inside the front change.
    Returns (out, changed mask)."""
    H, W = out.shape[:2]
    L = lambda a: cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(np.float32)
    lp, lo = L(image_bgr), L(out)
    r0, r1 = STRIP_LIGHT_PX
    rr = r1 + STRIP_LIGHT_REF_PX
    gain = np.ones((H, W), np.float32)
    done = np.zeros((H, W), bool)
    B = STRIP_LIGHT_BOX
    for _fi, q, i in sides:
        a, b = q[i], q[(i + 1) % len(q)]
        c = q.mean(axis=0)
        across = 2 * int(np.ceil(rr)) + 1                     # the box: STRIP_LIGHT_BOX along the side, and deep
        kb = (B, across) if abs(b[0] - a[0]) >= abs(b[1] - a[1]) else (across, B)   # enough to reach the ref rows
        min_w = 8.0 / (B * across)                            # >= 8 px of a row in the box
        x0, y0 = np.floor(q.min(axis=0)).astype(int)
        x1, y1 = np.ceil(q.max(axis=0)).astype(int)
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, W - 1), min(y1, H - 1)
        if x1 <= x0 or y1 <= y0:
            continue
        ys, xs = np.mgrid[y0:y1 + 1, x0:x1 + 1].astype(np.float64)
        t, d = _seg_frame(a, b, c, xs, ys)
        inside = np.zeros(xs.shape, np.uint8)
        cv2.fillPoly(inside, [np.round((q - [x0, y0]) * 16).astype(np.int32)], 1, cv2.LINE_8, 4)
        others = np.full(xs.shape, np.inf)
        for j in range(len(q)):
            if j != i:
                others = np.minimum(others, _seg_dist(q[j], q[(j + 1) % len(q)], xs, ys))
        mk = mask[y0:y1 + 1, x0:x1 + 1]
        base = (inside > 0) & mk & (t >= 0.0) & (t <= 1.0)
        stat = base & (others >= 3.0)
        wp, wo = lp[y0:y1 + 1, x0:x1 + 1, None], lo[y0:y1 + 1, x0:x1 + 1, None]
        ref = stat & (d >= r1) & (d < rr)
        pref, w_ref = _local_mean(wp, ref, kb)
        oref, _ = _local_mean(wo, ref, kb)
        g = np.ones(xs.shape, np.float32)
        zone = base & (d >= STRIP_LIGHT_FROM_PX) & (d < r1) & ~done[y0:y1 + 1, x0:x1 + 1]
        for k in range(int(np.ceil(STRIP_LIGHT_FROM_PX)), int(np.ceil(r1)) + 1):
            row = stat & (d >= k - 0.5) & (d < k + 0.5)
            if not row.any():
                continue
            prow = stat & (d >= max(k - STRIP_LIGHT_PHOTO_ROWS, STRIP_LIGHT_FROM_PX)) & \
                (d < k + STRIP_LIGHT_PHOTO_ROWS + 0.5)
            pk, w_k = _local_mean(wp, prow, kb)
            ok_, _ = _local_mean(wo, row, kb)
            sel = zone & (d >= k - 0.5) & (d < k + 0.5) & (w_k > min_w) & (w_ref > min_w)
            target = np.minimum(pk[..., 0] / np.maximum(pref[..., 0], 1e-3), 1.0)   # the photo's light, <= its ref
            have = ok_[..., 0] / np.maximum(oref[..., 0], 1e-3)                    # the render's
            gk = np.clip(target / np.maximum(have, 1e-3), 1.0, STRIP_LIGHT_GAIN_MAX)  # lift only, never darken
            g[sel] = gk[sel]
        wd = np.clip((r1 - d) / (r1 - r0), 0.0, 1.0)
        gz = np.where(zone, 1.0 + wd * (g - 1.0), 1.0).astype(np.float32)
        win = gain[y0:y1 + 1, x0:x1 + 1]
        win[zone] = gz[zone]
        done[y0:y1 + 1, x0:x1 + 1] |= zone
    ch = done & mask & (np.abs(gain - 1.0) > 1e-4)
    if not ch.any():
        return out, ch
    res = out.copy()
    res[ch] = np.clip(np.round(out[ch].astype(np.float32) * gain[ch][:, None]), 0, 255).astype(np.uint8)
    return res, ch & (res != out).any(axis=2)


def _strip_joint_dist(sides, shape):
    """t010-move2: the distance to the nearest NON-strip side (a joint or an outer side) of the fronts that have a
    strip side, within 4 px of those sides; inf elsewhere."""
    H, W = shape[:2]
    jd = np.full((H, W), np.inf)
    keep = {(fi, i) for fi, _q, i in sides}
    fronts = {fi: q for fi, q, _i in sides}
    for fi, q in fronts.items():
        for j in range(len(q)):
            if (fi, j) in keep:
                continue
            a, b = q[j], q[(j + 1) % len(q)]
            x0 = int(max(np.floor(min(a[0], b[0])) - 4, 0)); x1 = int(min(np.ceil(max(a[0], b[0])) + 4, W - 1))
            y0 = int(max(np.floor(min(a[1], b[1])) - 4, 0)); y1 = int(min(np.ceil(max(a[1], b[1])) + 4, H - 1))
            if x1 < x0 or y1 < y0:
                continue
            ys, xs = np.mgrid[y0:y1 + 1, x0:x1 + 1].astype(np.float64)
            win = jd[y0:y1 + 1, x0:x1 + 1]
            np.minimum(win, _seg_dist(a, b, xs, ys), out=win)
    return jd


def strip_edges(image_bgr, out, mask, fronts_q, named=None, sd=None):
    """t010-strip (owner-eye review f, hp10 rule C4): a front's edge along a narrow unpainted strip (a light
    decorative strip or trim between two fronts, narrower than EDGE_JOINT_PX, so soften_edges leaves it alone) is
    re-mixed by the PHOTO's own sub-pixel coverage instead of the map line's hard pixel steps.
    Why: the engine fills a front's quad at pixel centres, so along a long, slightly slanted line its paint ends in
    1 px stair steps (one step every 1/slope px); where the map line is up to a pixel or two off the real edge, the
    strip's rows under the paint are covered (grey / green blocks on the strip) and old-colour rows between the line
    and the real edge stay (dark pieces that start and stop at the steps). The engine's joint shading also draws a
    dark band on the front along the strip that the photo does not show (D-137).
    How: per pixel of the paint mask from STRIP_IN_PX[1] px inside the line to 1 px past it (D-115: never further
    out), with local references S = the strip's photo colour (unpainted gap pixels >= STRIP_GAP_SD px from every
    line, lighter half), D = the old front's photo colour (3-7 px inside), P = the rendered paint (4-9 px inside):
        c = clip((S - photo) / (S - D), 0, 1)        (the old front's share of the pixel, from the photo)
        new = photo + c x (P - D)                     (the old front's share becomes paint, the strip's share stays)
    blended in with weight max(1 - c, ramp(depth)): strip pixels always, front pixels fully up to STRIP_IN_PX[0]
    inside, fading to none at STRIP_IN_PX[1]. Only where S is at least STRIP_MIN_CONTRAST lighter than D and the
    photo's strip is at least STRIP_MIN_WIDTH_PX wide (strip share summed over a STRIP_BOX box / STRIP_BOX): dark
    joint gaps and thin lit joint gaps keep the engine's joint lines; a strip the photo cannot tell from the front is
    left alone. Only
    pixels inside the mask change (bleed stays 0.00 %); a darker spot in the photo stays darker by the same amount
    (no brightening beyond the photo's own light). `sd` = the shared signed_dist_polys (reach >= 9). Returns
    (out, px changed by > 0.5).
    t010-move2 (owner-eye review h): on the sides of the fronts that run along such a strip, first `_strip_relight`
    lifts the engine's soft dark band beside the strip (3-16 px in) to the photo's own light there (lift only, never
    above the photo's reference rows, never darker); then, within STRIP_JOINT_KEEP_PX of a front's other sides, a pixel
    darker than the old front is a joint gap running into the strip: paint x (photo / D), so the gap stays as dark as
    the photo's (and as the engine's own joint line above it on hp10) instead of turning a light grey patch (paint -
    a fixed amount)."""
    if not fronts_q or not mask.any():
        return out, 0
    if sd is None:
        sd = signed_dist_polys(image_bgr.shape, fronts_q, EDGE_SD_REACH)
    body = sd <= 0
    if named is not None:
        body = body | named
    k = np.ones((EDGE_JOINT_PX, EDGE_JOINT_PX), np.uint8)
    gap = (cv2.morphologyEx(body.astype(np.uint8), cv2.MORPH_CLOSE, k) > 0) & ~body
    unpainted = ~(out != image_bgr).any(axis=2)
    cand = gap & unpainted & (sd >= STRIP_GAP_SD) & np.isfinite(sd)
    band = mask & (sd >= -STRIP_IN_PX[1]) & (sd <= 1.0 + 1e-9)
    if not cand.any() or not band.any():
        return out, 0
    L = lambda a: cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(np.float32)
    lp = L(image_bgr)
    pf = image_bgr.astype(np.float32)
    s1, sw = _local_mean(lp[..., None], cand, STRIP_BOX)          # strip: mean, then the mean of its lighter half
    cand2 = cand & (lp >= s1[..., 0] - 1e-3)
    S, sw2 = _local_mean(lp[..., None], cand2, STRIP_BOX)
    dsrc = (sd <= -3.0) & (sd >= -7.0)
    D, dw = _local_mean(pf, dsrc, STRIP_BOX)
    psrc = mask & (sd <= -4.0) & (sd >= -9.0)
    P, pw = _local_mean(out.astype(np.float32), psrc, STRIP_BOX)
    band &= (sw2 > 1e-3) & (dw > 1e-3) & (pw > 1e-3)
    if not band.any():
        return out, 0
    Dmap = D @ np.array([0.114, 0.587, 0.299], np.float32)
    share = np.clip((lp - Dmap) / np.maximum(S[..., 0] - Dmap, 1.0), 0.0, 1.0)   # the strip's share of each pixel
    near = (gap | band) & (sw2 > 1e-3) & (dw > 1e-3) & (S[..., 0] - Dmap >= STRIP_MIN_CONTRAST)
    width = cv2.boxFilter((share * near).astype(np.float32), -1, (STRIP_BOX, STRIP_BOX), normalize=False,
                          borderType=cv2.BORDER_CONSTANT) / STRIP_BOX    # strip px per px of edge in the box
    ys, xs = np.nonzero(band)
    Dl = Dmap[ys, xs]
    Sl = S[ys, xs, 0]
    ok = (Sl - Dl >= STRIP_MIN_CONTRAST) & (width[ys, xs] >= STRIP_MIN_WIDTH_PX)
    if not ok.any():
        return out, 0
    ys, xs, Dl, Sl = ys[ok], xs[ok], Dl[ok], Sl[ok]
    base_out = out
    strip_px = np.zeros(mask.shape, bool)
    strip_px[ys, xs] = True
    sides = _strip_sides(fronts_q, strip_px, image_bgr.shape)
    if sides:                                                           # t010-move2: light beside the strip, joints
        out, lit = _strip_relight(image_bgr, out, mask, sides)
        if lit.any():
            P, pw = _local_mean(out.astype(np.float32), psrc, STRIP_BOX)
    c = np.clip((Sl - lp[ys, xs]) / (Sl - Dl), 0.0, 1.0)[:, None]
    matte = pf[ys, xs] + c * (P[ys, xs] - D[ys, xs])
    if sides:                                       # t010-move2: a joint gap that runs into the strip stays a gap:
        jd = _strip_joint_dist(sides, image_bgr.shape)                  # paint x the photo's own darkness there,
        gapd = (jd[ys, xs] <= STRIP_JOINT_KEEP_PX) & (lp[ys, xs] < Dl)  # not paint minus a fixed amount (grey)
        if gapd.any():
            r = (lp[ys, xs][gapd] / np.maximum(Dl[gapd], 1.0))[:, None]
            matte[gapd] = P[ys, xs][gapd] * r
    depth = np.clip((sd[ys, xs] + STRIP_IN_PX[1]) / (STRIP_IN_PX[1] - STRIP_IN_PX[0]), 0.0, 1.0)[:, None]
    w = np.maximum(1.0 - c, depth)
    o = out[ys, xs].astype(np.float32)
    new = np.clip(np.round(o + w * (matte - o)), 0, 255).astype(np.uint8)
    res = out.copy()
    res[ys, xs] = new
    moved = np.abs(res.astype(np.float32) - base_out.astype(np.float32)).max(axis=2) > 0.5
    return res, int(moved.sum())


OCC_ON_FRONT_SHARE = 0.7   # = render._tighten_occluders: an occluder with >= this share on one front hangs on it


def standing_occluders(shape, occluders, fronts_q) -> np.ndarray | None:
    """T-010 fix5 (hp15): the pixels of occluders that STAND in front of the cabinets (a person, a chair: less than
    OCC_ON_FRONT_SHARE of the occluder lies on any one front). The engine never paints them (render.py: "things
    standing before the cabinets are never touched"), but its joint lines (`_edge_profile`) and Ruler patch 3's shade
    lines run along the map's front edges straight across them. Occluders hanging on a front (a towel, a traced
    handle) are left to the engine, which paints their old-colour part on purpose. None when there are none."""
    H, W = shape[:2]
    fq = []
    for q in fronts_q or []:
        q = np.asarray(q, float).reshape(-1, 2)
        if len(q) and np.isfinite(q).all():
            fq.append((np.round(q * 16).astype(np.int32), _poly_box(q, H, W)))
    keep = np.zeros((H, W), bool)
    for o in occluders or []:
        try:
            p = np.asarray(o, float).reshape(-1, 2)
        except (TypeError, ValueError):
            continue
        if len(p) < 3 or not np.isfinite(p).all():
            continue
        ob = _poly_box(p, H, W)                   # speed (T-010 follow-up): draw only inside the boxes, not full-size
        if ob is None:
            continue
        ox0, oy0, ox1, oy1 = ob
        om = _fill_in_box(np.round(p * 16).astype(np.int32), ob)
        area = int(om.sum())
        if area < 30:
            continue
        best = 0
        for q16, fb in fq:
            if fb is None:
                continue
            x0, y0, x1, y1 = max(ox0, fb[0]), max(oy0, fb[1]), min(ox1, fb[2]), min(oy1, fb[3])
            if x1 < x0 or y1 < y0:                # the boxes do not meet: no shared pixel
                continue
            fm = _fill_in_box(q16, (x0, y0, x1, y1))
            best = max(best, int((om[y0 - oy0:y1 - oy0 + 1, x0 - ox0:x1 - ox0 + 1] & fm).sum()))
        if best < OCC_ON_FRONT_SHARE * area:
            keep[oy0:oy1 + 1, ox0:ox1 + 1] |= om > 0
    return keep if keep.any() else None


def _poly_box(p, H, W):
    """Inclusive pixel box (x0, y0, x1, y1) holding every pixel cv2.fillPoly can set for polygon p, cut to the image;
    None when it lies outside. One pixel of slack on each side (fillPoly's rounding never reaches further)."""
    x0, y0 = np.floor(p.min(axis=0)).astype(int) - 1
    x1, y1 = np.ceil(p.max(axis=0)).astype(int) + 1
    x0, y0, x1, y1 = max(int(x0), 0), max(int(y0), 0), min(int(x1), W - 1), min(int(y1), H - 1)
    return None if x1 < x0 or y1 < y0 else (x0, y0, x1, y1)


def _fill_in_box(p16, box):
    """cv2.fillPoly of a 4-bit fixed-point polygon (p16 = round(p x 16)), drawn only inside `box` (inclusive pixel box):
    the same pixels as a full-size fillPoly cut to the box (a whole-pixel shift does not change the rasterisation)."""
    x0, y0, x1, y1 = box
    m = np.zeros((y1 - y0 + 1, x1 - x0 + 1), np.uint8)
    cv2.fillPoly(m, [p16 - np.array([x0 * 16, y0 * 16], np.int32)], 1, cv2.LINE_8, 4)
    return m


def hidden_mask(map_doc: dict, shape, s: int = 4):
    """I8: a painted front's part behind a front named in its `behind` list is never painted, and neither is the face
    of that covering front (else the estimated, hidden edges of the front behind it would draw their 3 px band and
    joint lines onto it). So: every covering front's quad, minus the visible part of the painted fronts. Any pixel
    even partly in it counts. None when nothing is hidden. D-288 (T-129 r3): a plinth named in a front's `behind`
    covers nothing (a plinth is never in front of a front)."""
    fronts = map_doc.get("fronts") or []
    if not any(f.get("behind") for f in fronts if paints(f)):
        return None
    q = {}
    for f in fronts:
        try:
            q[f["id"]] = quads({"lines": map_doc["lines"], "fronts": [f]})[f["id"]]
        except (KeyError, TypeError, ValueError, np.linalg.LinAlgError):
            continue
    rec = recessed_ids(map_doc)                          # D-288: a plinth never covers a front
    covered = np.zeros((shape[0] * s, shape[1] * s), bool)
    visible = np.zeros_like(covered)
    for f in fronts:
        if not paints(f) or f.get("id") not in q:
            continue
        own = _raster(shape, [q[f["id"]]], s)
        cov = _raster(shape, [q[g] for g in (f.get("behind") or []) if g in q and g != f["id"] and g not in rec], s)
        covered |= cov
        visible |= own & ~cov
    hid = covered & ~visible
    if not hid.any():
        return None
    return hid.reshape(shape[0], s, shape[1], s).any(axis=(1, 3))


def keep_hidden(image_bgr, out, mask, map_doc):
    """Puts the photo back on the hidden parts (I8) and takes them out of the paint mask. Returns (out, mask, px)."""
    hid = hidden_mask(map_doc, image_bgr.shape)
    if hid is None:
        return out, mask, 0
    out = out.copy()
    out[hid] = image_bgr[hid]
    return out, mask & ~hid, int(hid.sum())


def keep_worktop(image_bgr, out, mask, map_doc):
    """T-144 (the D-288 twin): the worktop wins - where a top-row base front's top line runs over the worktop's lip,
    the photo stays in that band (engine/worktop_band.py: cut downward only, inside the front, guarded). Only pixels
    already in the mask go back to the photo, so the bleed check is unchanged. The map is not changed (the quoted size
    stays: T-145). Returns (out, mask, px kept as photo, report {"trimmed": [...], "refused": [...]})."""
    from engine.worktop_band import worktop_band
    try:
        keep, rep = worktop_band(image_bgr, map_doc, paints)
    except (KeyError, TypeError, ValueError, IndexError, np.linalg.LinAlgError):
        log.warning("worktop band step failed; render unchanged")
        return out, mask, 0, {"trimmed": [], "refused": [{"id": None, "why": "error"}]}
    if keep is None:
        return out, mask, 0, rep
    rep["_band"] = keep          # T-162: the band itself, for the report-only visibility check (popped by the engines)
    band = keep & mask
    if not band.any():
        return out, mask, 0, rep
    out = out.copy()
    out[band] = image_bgr[band]
    return out, mask & ~band, int(band.sum()), rep


def worktop_band_mask(rep):
    """T-162 (D-313): takes the band mask keep_worktop left on its report (`_band`) off the report, so the report stays
    JSON (it goes into the job result as is) and the mask goes to the render info as `worktop_band_mask` (the exact
    pixels the T-144 step kept as photo, before `& mask`). None when the step found no band, failed or was replaced."""
    return rep.pop("_band", None) if isinstance(rep, dict) else None


def clip_plinths(image_bgr, map_doc):
    """T-147: the map the render uses - a front whose quad runs past a measured plinth's top line ends on it
    (engine/plinth_clip.py). Returns (map, report {"clipped": [...], "refused": [...]}); the same map when nothing is
    clipped. A failure leaves the map as it is."""
    from engine.plinth_clip import plinth_clip
    try:
        return plinth_clip(image_bgr, map_doc, paints)
    except (KeyError, TypeError, ValueError, IndexError, np.linalg.LinAlgError):
        log.warning("plinth clip step failed; render unchanged")
        return map_doc, {"clipped": [], "refused": [{"id": None, "why": "error"}]}


def _is_plinth(f) -> bool:
    return isinstance(f, dict) and "plinth" in (f.get("type"), f.get("kind"))


@contextlib.contextmanager
def plinths_out_of_handle_plan():
    """T-141 owner's eye FIX 1 (Handleless): the vendor handle planner (handle_plan.plan, its `below_of`) reads a plinth
    right under a base door as the lower unit of an oven tower and calls the door a wall cabinet without a pull, so the
    integrated pull went on drawers only. While this is open the planner gets the fronts without the plinths (a plinth
    never gets a pull: the planner skips it anyway). Ours, around the vendor copy (unchanged); undone at the end."""
    _yuval_engine()
    import handle_plan                                   # noqa: E402 – our copy (vendor/yuval/agent)
    orig = handle_plan.plan

    def plan(fronts, *a, **kw):
        return orig([f for f in fronts if not _is_plinth(f)], *a, **kw)
    handle_plan.plan = plan
    try:
        yield
    finally:
        handle_plan.plan = orig


def _yuval_render_job(args):
    """In the render process. A job with the integrated pull (T-141 Handleless) plans base doors over a plinth too."""
    if len(args) > 8 and args[8] == "integrated":
        with plinths_out_of_handle_plan():
            return _yuval_engine().render_job(args)
    return _yuval_engine().render_job(args)


_CHILD_KEYS = ("after_raw", "paint_mask", "error", "engine", "handles", "seconds", "raw_diff_outside", "warning")
_CHILD_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "render_child.py")

# The render process gets an ALLOW-LISTED environment (qa-auditor T-010): only what Python, numpy / OpenCV and the
# render need. Never a key or a service setting: names that look like one are refused even if listed here.
CHILD_ENV_KEYS = (
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "HOME",
    "USERPROFILE", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "LANG", "LANGUAGE", "LC_ALL", "LC_CTYPE", "TZ",
    "RENDER_ASSETS_DIR", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OPENCV_LOG_LEVEL",
)
_CHILD_ENV_DENY = ("KEY", "SECRET", "TOKEN", "PASSWORD", "PASSWD", "CREDENTIAL", "SUPABASE", "ANTHROPIC", "FAL_",
                   "GEMINI", "OPENAI", "STRIPE", "DATABASE", "JWT")


def child_env(parent=None) -> dict:
    """The render process's environment: allow-listed names only, none that looks like a secret."""
    parent = os.environ if parent is None else parent
    up = {k.upper(): k for k in parent}
    env = {}
    for name in CHILD_ENV_KEYS:
        k = up.get(name)
        if k is not None and not any(d in name for d in _CHILD_ENV_DENY):
            env[k] = parent[k]
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def child_sys_path(path=None, cwd=None) -> list:
    """T-046: the import path the render process gets – every entry ABSOLUTE, the server folder first.
    The production server runs the `uvicorn` console script, whose sys.path holds "" (uvicorn's --app-dir default =
    "the current folder") and no absolute /app/server; the render process runs in its own temp folder, so "" there
    found nothing and `import cloud.providers` failed (ModuleNotFoundError) on every render. A relative entry is
    resolved against the parent's current folder, which is what it meant in the parent."""
    path = list(sys.path if path is None else path)
    cwd = os.getcwd() if cwd is None else cwd
    out, seen = [], set()
    for p in [SERVER_DIR] + path:
        a = os.path.abspath(os.path.join(cwd, p)) if isinstance(p, str) else None
        if a is None or os.path.normcase(a) in seen:
            continue
        seen.add(os.path.normcase(a))
        out.append(a)
    return out


class RenderChildFailed(RuntimeError):
    """The render process raised (T-046): the message names the exception type and the code location only."""


def child_failure_text(payload) -> str:
    """Log / message text of a render process failure: exception type, the last frame (file:line function), our own
    innermost frame when it differs, the module that failed to import. Never a message, a path or an image."""
    if not isinstance(payload, dict):                    # an older child answers the type name only
        return scrub(payload, 80)
    parts = [scrub(payload.get("type") or "?", 60)]
    if payload.get("where"):
        parts.append(f"at {scrub(payload['where'], 120)}")
    if payload.get("ours") and payload.get("ours") != payload.get("where"):
        parts.append(f"(ours {scrub(payload['ours'], 120)})")
    if payload.get("module"):
        parts.append(f"module {scrub(payload['module'], 80)}")
    return " ".join(parts)


# T-101: waits between the tries of opening the answer file (5 tries, 1.0 s of waiting at most). Under load on Windows
# the open was denied (PermissionError 13) right after the child swapped the file into place, likely a scanner holding
# the new file for a moment. Only PermissionError is retried; a missing or corrupt answer fails at once.
_ANSWER_OPEN_WAITS = (0.1, 0.2, 0.3, 0.4)


def _read_answer(ans: str, pid: int):
    """Opens and unpickles the child's answer, retrying a denied open a bounded number of times. Each retry is logged
    with the child pid, the try number and the elapsed ms only (never the path or the bytes)."""
    tries = len(_ANSWER_OPEN_WAITS) + 1
    t0 = time.monotonic()
    for n in range(1, tries + 1):
        try:
            fh = open(ans, "rb")
        except PermissionError as e:
            ms = int((time.monotonic() - t0) * 1000)
            if n == tries:
                log.error("render answer open denied: pid %s, gave up after %d tries, %d ms", pid, tries, ms)
                raise RenderChildFailed(f"render answer could not be opened (PermissionError after {tries} tries, "
                                        f"{ms} ms)") from e
            log.warning("render answer open denied: pid %s, try %d of %d, %d ms, retry", pid, n, tries, ms)
            time.sleep(_ANSWER_OPEN_WAITS[n - 1])
            continue
        with fh:
            return pickle.load(fh)


def _run_child(target, args, deadline: float, extra_env: dict | None = None) -> dict:
    """Runs target(args) in its own process (python -I, allow-listed environment), so a render that runs past its
    time can be stopped (and the lock freed) and the render never sees the server's keys."""
    with tempfile.TemporaryDirectory(prefix="render_ipc_", ignore_cleanup_errors=True) as ipc:
        job, ans = os.path.join(ipc, "job.pkl"), os.path.join(ipc, "answer.pkl")
        with open(job, "wb") as fh:
            pickle.dump((child_sys_path(), target.__module__, target.__qualname__, args, _CHILD_KEYS), fh,
                        protocol=pickle.HIGHEST_PROTOCOL)
        env = child_env()
        env.update(extra_env or {})                      # T-036: the downloaded assets folder (RENDER_ASSETS_DIR)
        p = subprocess.Popen([sys.executable, "-I", _CHILD_SCRIPT, job, ans], env=env,
                             cwd=ipc, stdin=subprocess.DEVNULL)
        try:
            while True:
                if os.path.exists(ans):
                    break
                if p.poll() is not None:
                    if os.path.exists(ans):
                        break
                    log.error("render process ended without an answer (exit %s)", p.returncode)
                    raise RenderChildFailed(f"render process ended without an answer (exit {p.returncode})")
                if time.monotonic() >= deadline:
                    raise RenderTimeout("render timed out")
                time.sleep(0.05)
            status, payload = _read_answer(ans, p.pid)
            if status != "ok":
                text = child_failure_text(payload)
                log.error("render process failed: %s", text)
                raise RenderChildFailed(f"render failed ({text})")
            return payload
        finally:
            if p.poll() is None:
                p.kill()                                 # a timed-out render is stopped, not left holding the lock
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                pass


class YuvalRenderEngine:
    name = "yuval"
    style, quality, grow, margin = "slab", 95, 3, 16    # grow 3 px = D-47 (fronts + named extra areas + 3 px)
    EDGE_OUT_PX = 1                                     # D-115: paint may go 1 px past a front's edge, no further
    target = staticmethod(_yuval_render_job)            # tests swap in a stand-in
    # T-141 (D-301): the designs a job may ask for. Style: slab | shaker (65 mm frame). Handles: None (the engine's
    # default, as before) | "none" | "integrated" (the routed finger pull, slab only). Anything else is refused.
    STYLES = ("slab", "shaker")
    HANDLES = (None, "none", "integrated")

    def __init__(self, timeout_s: float = 90.0, assets=None, self_test: bool | None = None):
        self.timeout_s = float(timeout_s)
        self.assets = assets            # T-036: cloud/render_assets.RenderAssets (staging / production) or None (dev)
        # T-046: with the asset gate (staging / production) the renderer is ready only after the start-up self-test
        # (cloud/render_selftest.py) rendered the built-in synthetic kitchen through this engine. Dev / tests: off.
        self.self_test = (assets is not None) if self_test is None else bool(self_test)
        self.self_test_state = "waiting" if self.self_test else "off"     # waiting / running / pass / fail / off
        self.self_test_code: str | None = None
        self.self_test_tries = 0                         # T-049: start-up tries so far (retried with backoff)
        self.assets_tries = 0                            # T-059: failed asset downloads so far (same backoff)
        self.timing: dict | None = None                  # T-049: the start-up full-size timing render (log only)
        self._start_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    @property
    def ready(self) -> bool:
        """T-036: with an asset gate, ready only once every asset matches the bucket's manifest (fail closed).
        T-046: and, when the self-test is on, only once it passed."""
        if self.assets is not None and not self.assets.ready:
            return False
        return not self.self_test or self.self_test_state == "pass"

    @property
    def not_ready_code(self) -> str | None:
        """Why the renderer is off, as a code for logs / tests (T-049: not on the open /health) (None when ready):
        ASSETS_<...> of the asset gate
        (ASSETS_LOADING while it runs), SELF_TEST_PENDING while the self-test waits or runs, or its failure code."""
        if self.ready:
            return None
        if self.assets is not None and not self.assets.ready:
            return getattr(self.assets, "code", None) or "ASSETS_LOADING"
        if self.self_test_state == "fail":
            return self.self_test_code or "SELF_TEST_ERROR"
        return "SELF_TEST_PENDING"

    # T-049: a failed start-up self-test is tried again after 30 s, 1 min, 2 min, 4 min, 8 min, then every 10 min
    # until it passes (render stays off – fail closed – between tries). T-059: a failed asset download too (its own
    # count). Tests shrink these.
    RETRY_FIRST_S = 30.0
    RETRY_MAX_S = 600.0
    # T-049: after the first pass, one real-size synthetic render (≈ a phone photo after the server's resize) is timed
    # and logged with its headroom to timeout_s, so the Railway log shows both timings. None = skip (tests).
    TIMING_SIZE: tuple[int, int] | None = (1800, 1200)

    def retry_delay(self, tries: int) -> float:
        """Seconds to wait after the `tries`-th failed try: 30 s doubling, capped at 10 min."""
        return min(self.RETRY_MAX_S, self.RETRY_FIRST_S * 2 ** max(0, tries - 1))

    def run_self_test(self) -> bool:
        """T-046: one render of the built-in synthetic kitchen through the full render path (render process,
        allow-listed environment, asset folder, bleed assert). Sets self_test_state; logs PASS / FAIL.
        T-049: on the first pass, the full-size timing render runs before the state turns to pass (so no user
        render queues behind it); its result is logged only and never turns the renderer off."""
        from .render_selftest import run, time_full_size
        self.self_test_tries += 1
        self.self_test_state, self.self_test_code = "running", None
        ok, code, _text = run(self.render)
        if ok and self.timing is None and self.TIMING_SIZE:
            self.timing = time_full_size(self.render, self.timeout_s, self.TIMING_SIZE)
        self.self_test_state, self.self_test_code = ("pass", None) if ok else ("fail", code)
        return ok

    def _start_work(self) -> None:
        from .render_assets import RETRY_CODES, log_retry as log_assets_retry
        from .render_selftest import log_retry
        # T-059: a failed asset download is tried again with the self-test's backoff (render stays off between tries);
        # codes a new try can't fix (no storage settings, a bad manifest, a missing or wrong file) wait for a restart.
        while self.assets is not None and not self.assets.ready and not self.assets.load():
            code = getattr(self.assets, "code", None)
            if code not in RETRY_CODES:
                return                                   # the gate logged its reason; the self-test can't run
            self.assets_tries += 1
            delay = self.retry_delay(self.assets_tries)
            log_assets_retry(self.assets_tries, code, delay)
            if self._stop.wait(delay):
                return
        while self.self_test and self.self_test_state != "pass" and not self._stop.is_set():
            if self.run_self_test():
                return
            delay = self.retry_delay(self.self_test_tries)
            log_retry(self.self_test_tries, self.self_test_code, delay)
            if self._stop.wait(delay):
                return

    def stop(self) -> None:
        """T-049: end the retry loop (tests; the thread is a daemon in the server)."""
        self._stop.set()

    def start(self) -> None:
        """Background start-up (idempotent): load the assets (T-036), then the self-test (T-046)."""
        with self._start_lock:
            if self._thread is not None:
                return
            self._thread = threading.Thread(target=self._start_work, name="render-start", daemon=True)
            self._thread.start()

    def join(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def child_extra_env(self) -> dict:
        return self.assets.child_env() if self.assets is not None else {}

    def _areas(self, shape, map_path):
        """(fronts, named): the fronts = every pixel the map's quads touch (no anti-alias spill); named = the extra
        areas of render.extra_mask (strips, plinths, surfaces) ∪ the inside of open doors (leaf near the door, D-108).
        Both from the map we hand the engine."""
        _yuval_engine()
        from geom import load                            # noqa: E402 – our copy (vendor/yuval/agent)
        from render import extra_mask                    # noqa: E402
        spec = load(map_path)
        spec.pop("config", None)                         # no seam band (allow-list drops it already)
        s = 4
        q = [f["quad"] for f in spec["fronts"] if f.get("type", "front") == "front" and f.get("quad") is not None]
        fronts = _raster(shape, q, s).reshape(shape[0], s, shape[1], s).any(axis=(1, 3))
        named = np.zeros(shape[:2], bool)
        ex = extra_mask(shape, spec)
        if ex is not None:
            named |= ex
        named |= leaf_areas(shape, spec)
        return fronts, named, q

    def d47_mask(self, shape, map_path, areas=None):
        """D-47: (fronts ∪ named extra areas ∪ open-door insides) grown by 3 px. The bleed gate's area – never wider."""
        fronts, named, _ = areas or self._areas(shape, map_path)
        g = 2 * self.grow + 1
        return cv2.dilate((fronts | named).astype(np.uint8), np.ones((g, g), np.uint8)) > 0

    def edge_limit(self, shape, map_path, areas=None, sd=None):
        """D-115: a front's paint reaches its edge and goes at most EDGE_OUT_PX (1 px) past it (pixel centre within
        1 px of the map's line); the named areas keep their D-47 band. Always inside d47_mask. `sd` = a shared
        signed_dist_polys of the fronts with reach >= EDGE_OUT_PX (equal values up to reach + 1 px)."""
        fronts, named, q = areas or self._areas(shape, map_path)
        g = 2 * self.grow + 1
        near = near_polys(shape, q, self.EDGE_OUT_PX) if sd is None else sd <= self.EDGE_OUT_PX + 1e-9
        lim = near \
            | (cv2.dilate(named.astype(np.uint8), np.ones((g, g), np.uint8)) > 0)
        return lim & self.d47_mask(shape, map_path, (fronts, named, q))

    def _one(self, tmp, map_name, color_hex, W, deadline, style=None, handles=None):
        return _run_child(self.target, (tmp, color_hex, style or self.style, W, self.quality, self.grow, self.margin,
                                        map_name, handles), deadline, self.child_extra_env())

    def _checked(self, r, image_bgr):
        out, mask = r.get("after_raw"), r.get("paint_mask")
        if r.get("error") or out is None or mask is None:
            # T-046: the engine's own error text ("Type: message") with paths scrubbed, or what was missing
            why = scrub(r.get("error"), 160) if r.get("error") else \
                "no image" if out is None else "no paint mask"
            log.error("render engine answered without a render: %s", why)
            raise RenderChildFailed(f"render failed ({why})")
        if out.shape != image_bgr.shape or mask.shape != image_bgr.shape[:2]:
            raise RuntimeError("render size changed")
        return out, mask.astype(bool)

    def render(self, image_bgr, map_doc, color_hex, style=None, handles=None):
        """style / handles (T-141): one job's design; None = slab with the engine's default handles (as before)."""
        if style not in (None,) + self.STYLES or handles not in self.HANDLES:
            raise ValueError("unknown render style or handles")
        deadline = time.monotonic() + self.timeout_s
        H, W = image_bgr.shape[:2]
        map_doc, pc = clip_plinths(image_bgr, map_doc)   # T-147: a front never paints over a measured plinth
        cov = covered_by_painted(map_doc, image_bgr.shape)
        with tempfile.TemporaryDirectory(prefix="render_", ignore_cleanup_errors=True) as tmp:
            ok, buf = cv2.imencode(".png", image_bgr)    # lossless; the engine decodes by content, not by name
            if not ok:
                raise RuntimeError("photo encode failed")
            with open(os.path.join(tmp, "work.jpg"), "wb") as fh:
                fh.write(buf.tobytes())
            mp = os.path.join(tmp, "map_final.json")
            with open(mp, "w", encoding="utf-8") as fh:
                json.dump(engine_map(map_doc), fh)
            areas = self._areas(image_bgr.shape, mp)
            allowed = self.d47_mask(image_bgr.shape, mp, areas)
            sd = signed_dist_polys(image_bgr.shape, areas[2], max(EDGE_SD_REACH, self.EDGE_OUT_PX))   # once per render
            limit = self.edge_limit(image_bgr.shape, mp, areas, sd)
            if cov is not None:                          # I8: the covering front's face without the hidden lines
                with open(os.path.join(tmp, "map_cover.json"), "w", encoding="utf-8") as fh:
                    json.dump(engine_map(map_doc, drop=cov[0]), fh)
            if not _YUVAL_LOCK.acquire(timeout=max(0.0, deadline - time.monotonic())):
                raise RenderTimeout("render queue")
            try:
                r = self._one(tmp, "map_final.json", color_hex, W, deadline, style, handles)
                r2 = self._one(tmp, "map_cover.json", color_hex, W, deadline, style, handles) if cov is not None else None
            finally:
                _YUVAL_LOCK.release()
        out, mask = self._checked(r, image_bgr)
        cover_px = 0
        if r2 is not None:
            out2, mask2 = self._checked(r2, image_bgr)
            face = cov[1]
            out = out.copy()
            out[face] = out2[face]
            mask = mask.copy()
            mask[face] = mask2[face]
            back = face & ~mask                          # never more than the second render's own mask
            out[back] = image_bgr[back]
            cover_px = int(face.sum())
        wide = mask & ~allowed                           # D-47: never wider than fronts ∪ named areas + 3 px
        if wide.any():                                   # (e.g. the engine snapped a line past the map's line)
            out = out.copy()
            out[wide] = image_bgr[wide]
            mask = mask & allowed
        far = mask & ~limit                              # D-115: a front's paint ends 1 px past its edge
        if far.any():
            out = out.copy()
            out[far] = image_bgr[far]
            mask = mask & limit
        occ = standing_occluders(image_bgr.shape, map_doc.get("occluders"), areas[2])   # fix5: no lines on people
        occ_px = 0
        if occ is not None and (mask & occ).any():
            occ_px = int((mask & occ).sum())
            out = out.copy()
            out[occ] = image_bgr[occ]
            mask = mask & ~occ
        out, lift_px = lift_light_edges(image_bgr, out, mask, areas[2], sd=sd)   # fix5: light paint, dark leftovers
        out, soft_px = soften_edges(image_bgr, out, mask, areas[2], areas[1], sd=sd)   # fix4: soft outer edges
        out, strip_px = strip_edges(image_bgr, out, mask, areas[2], areas[1], sd=sd)   # t010-strip: strip edges
        out, mask, hidden_px = keep_hidden(image_bgr, out, mask, map_doc)
        out, mask, gap_px = keep_seam_gaps(image_bgr, out, mask, map_doc)   # T-128: the photo's gap stays
        out, mask, wt_px, wt = keep_worktop(image_bgr, out, mask, map_doc)   # T-144: the worktop wins
        wt_band = worktop_band_mask(wt)                  # T-162: the band this render kept, off the JSON report
        info = {k: r.get(k) for k in ("engine", "handles", "seconds", "raw_diff_outside", "warning")}
        if style or handles:
            info.update(style=style or self.style, handles_asked=handles)
            if r.get("warning"):                         # e.g. the engine fell back from shaker to slab (export_web)
                log.warning("render design %s/%s: engine warning", style or self.style, handles)
        info.update(painted_px=int(mask.sum()), d47_clipped_px=int(wide.sum()), edge_cut_px=int(far.sum()),
                    hidden_px=hidden_px, cover_px=cover_px, edge_soft_px=soft_px, edge_lift_px=lift_px, edge_strip_px=strip_px, occluder_px=occ_px,
                    seam_gap_px=gap_px, worktop_px=wt_px, worktop_band=wt, worktop_band_mask=wt_band, plinth_clip=pc)
        return out, mask, info


def make_map_provider(kind: str, settings=None) -> MapProvider:
    if kind == "agent":
        from .ai_provider import AgentMapProvider
        return AgentMapProvider.from_settings(settings) if settings is not None else AgentMapProvider()
    return {"off": OffMapProvider, "fake": FakeMapProvider}[kind]()


def make_render_engine(kind: str, timeout_s: float = 90.0, assets=None, self_test: bool | None = None) -> RenderEngine:
    if kind == "yuval":
        return YuvalRenderEngine(timeout_s, assets, self_test)
    return {"off": OffRenderEngine, "fake": FakeRenderEngine}[kind]()


def __getattr__(name):                     # `providers.AgentMapProvider` without a circular import
    if name == "AgentMapProvider":
        from .ai_provider import AgentMapProvider
        return AgentMapProvider
    raise AttributeError(name)
