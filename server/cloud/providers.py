"""Engines behind adapters: the automatic map (paid) and the recolour render ($0).

Automatic map
- `AgentMapProvider` – TODO(auto-map-agent): the Claude agent maps of `Ruler/tests/run_t7_agent_maps.py` through
  `ai_provider.py`. Needs: the engine files copied in (agent + ai_provider + line_fit post-steps), the `anthropic`
  package (awaiting the owner), the ruler-app Anthropic key in Railway (owner), and the owner's go for any paid run.
  Until then it raises NotConfigured → reason AUTO_MAP_OFF.
- `FakeMapProvider` – $0, development / tests / staging only (refused in production): finds light rectangles in the
  photo (works on the synthetic kitchen) and returns them as a map. A recorded-response stand-in, not an engine.

Render
- `YuvalRenderEngine` – Yuval's renderer (D-18, D-105): our copy of `export_web.render_job` under
  server/vendor/yuval/agent/ (SOURCES.md), changed to also return the final array and its paint mask, so the job
  runner runs assert_no_bleed on the array before encoding. Rendered at the photo's own size (no resize), slab,
  default handles. Glass and fronts left out of the quote are taken out of the map first (owner 2026-11-29, I6).
  Textures / colour library from RENDER_ASSETS_DIR (never in git). One render at a time, each in its own process
  (the engine keeps module-level caches and switches); a render past its time is stopped and the lock freed.
  The engine gets an allow-listed map (`engine_map`), and its paint mask is cut to D-47 (fronts ∪ named extra
  areas + 3 px) computed from that map.
- Both engines: the part of a front hidden behind another front (`behind`, I8) is never painted (`keep_hidden`).
- `FakeRenderEngine` – $0 flat recolour inside the front quads (keeps the photo's light), for tests and staging.
Every engine returns (out_bgr, paint_mask, info); the job runner refuses the render if any pixel outside the mask
changed (engine/qa.assert_no_bleed, app-CLAUDE §0).
"""
import json
import multiprocessing
import os
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from typing import Protocol

import cv2
import numpy as np

from engine.quads import quads


class NotConfigured(RuntimeError):
    pass


class ProviderError(RuntimeError):
    """The paid service failed. `cost_usd` = what it charged anyway (often 0)."""

    def __init__(self, what: str, cost_usd: float = 0.0):
        super().__init__(what)
        self.cost_usd = cost_usd


@dataclass
class MapResult:
    map: dict
    cost_usd: float
    info: dict


class MapProvider(Protocol):
    name: str
    service: str
    ready: bool
    def auto_map(self, image_bgr: np.ndarray) -> MapResult: ...


class RenderEngine(Protocol):
    name: str
    ready: bool
    def render(self, image_bgr: np.ndarray, map_doc: dict, color_hex: str) -> tuple[np.ndarray, np.ndarray, dict]: ...


class AgentMapProvider:
    name, service, ready = "agent", "anthropic_haiku", False

    def auto_map(self, image_bgr):
        raise NotConfigured("AUTO_MAP_PROVIDER=agent is not wired yet")


class OffMapProvider:
    name, service, ready = "off", "none", False

    def auto_map(self, image_bgr):
        raise NotConfigured("AUTO_MAP_PROVIDER=off")


class FakeMapProvider:
    name, service, ready = "fake", "fake", True

    def __init__(self, cost_usd: float = 0.0, min_area_frac: float = 0.004):
        self.cost_usd, self.min_area_frac = cost_usd, min_area_frac

    def auto_map(self, image_bgr):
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
            fronts.append({"id": f"F{i}", "type": "front", "kind": "door", "sides": [t, r, b, l]})
        return MapResult({"lines": lines, "fronts": fronts}, self.cost_usd, {"fronts": len(fronts)})


def hex_to_bgr(color_hex: str) -> tuple[int, int, int]:
    h = color_hex.lstrip("#")
    return int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16)


def paints(front: dict) -> bool:
    """Glass is never recoloured (owner 2026-11-29); fronts left out of the quote are not painted (I6)."""
    if front.get("type", "front") not in ("front", "panel") or front.get("kind") == "glass":
        return False
    return front.get("quote", True) is not False


class FakeRenderEngine:
    name, ready = "fake", True

    def render(self, image_bgr, map_doc, color_hex):
        H, W = image_bgr.shape[:2]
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
        return out, mask, {"painted_px": int(mask.sum()), "fronts": len(q), "hidden_px": hidden_px}


class OffRenderEngine:
    name, ready = "off", False

    def render(self, image_bgr, map_doc, color_hex):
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
# `repairs` (any polygon), `_leaves` / front `state` + `leaf` (open doors, unbounded polygon), `config.seams` (a seam
# band of any width), `merge` (two fronts joined into one bigger one), `config` as a whole (the API renders slab with
# default handles). Kept: lines; fronts (their geometry and the labels the look reads); `surfaces` (D-47's named
# strips / plinths); `occluders` and `fixed_lines` (they only keep paint off / keep lines still).
ENGINE_TOP_KEYS = ("lines", "fronts", "fixed_lines", "surfaces", "occluders")
ENGINE_FRONT_KEYS = ("id", "type", "kind", "group", "sides", "quote", "facing", "finish", "plinth")
ENGINE_SURFACE_KEYS = ("id", "type", "kind", "finish", "plinth", "poly", "holes")


def engine_map(map_doc: dict) -> dict:
    """The map as the renderer gets it (allow-list above). Fronts that must not be painted (glass, out of the quote)
    are left out."""
    fronts = [{k: f[k] for k in ENGINE_FRONT_KEYS if k in f} for f in map_doc["fronts"]
              if "glass" not in (f.get("type"), f.get("kind")) and f.get("quote", True) is not False]
    out = {k: map_doc[k] for k in ENGINE_TOP_KEYS if k in map_doc}
    out["fronts"] = fronts
    if isinstance(out.get("surfaces"), list):
        out["surfaces"] = [{k: s[k] for k in ENGINE_SURFACE_KEYS if k in s} for s in out["surfaces"] if isinstance(s, dict)]
    return out


def _raster(shape, polys, s=4):
    """Polygons -> boolean mask at s x the image size (for exact covered / visible maths before downsampling)."""
    H, W = shape[:2]
    m = np.zeros((H * s, W * s), np.uint8)
    for p in polys:
        cv2.fillPoly(m, [np.round(np.asarray(p, float) * s).astype(np.int32)], 1)
    return m.astype(bool)


def hidden_mask(map_doc: dict, shape, s: int = 4):
    """I8: a painted front's part behind a front named in its `behind` list is never painted, and neither is the face
    of that covering front (else the estimated, hidden edges of the front behind it would draw their 3 px band and
    joint lines onto it). So: every covering front's quad, minus the visible part of the painted fronts. Any pixel
    even partly in it counts. None when nothing is hidden."""
    fronts = map_doc.get("fronts") or []
    if not any(f.get("behind") for f in fronts if paints(f)):
        return None
    q = {}
    for f in fronts:
        try:
            q[f["id"]] = quads({"lines": map_doc["lines"], "fronts": [f]})[f["id"]]
        except (KeyError, TypeError, ValueError, np.linalg.LinAlgError):
            continue
    covered = np.zeros((shape[0] * s, shape[1] * s), bool)
    visible = np.zeros_like(covered)
    for f in fronts:
        if not paints(f) or f.get("id") not in q:
            continue
        own = _raster(shape, [q[f["id"]]], s)
        cov = _raster(shape, [q[g] for g in (f.get("behind") or []) if g in q and g != f["id"]], s)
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


def _yuval_render_job(args):
    return _yuval_engine().render_job(args)


_CHILD_KEYS = ("after_raw", "paint_mask", "error", "engine", "handles", "seconds", "raw_diff_outside", "warning")


def _yuval_child(conn, target, args):
    """Runs in its own process, so a render that runs past its time can be stopped (and the lock freed)."""
    try:
        r = target(args)
        conn.send(("ok", {k: r.get(k) for k in _CHILD_KEYS}))
    except BaseException as e:                           # noqa: BLE001 – the parent gets the type name only
        conn.send(("err", type(e).__name__))
    finally:
        conn.close()


def _run_child(target, args, deadline: float) -> dict:
    ctx = multiprocessing.get_context("spawn")
    recv, send = ctx.Pipe(duplex=False)
    p = ctx.Process(target=_yuval_child, args=(send, target, args), daemon=True, name="yuval-render")
    p.start()
    send.close()
    try:
        while not recv.poll(min(0.5, max(0.0, deadline - time.monotonic()))):
            if time.monotonic() >= deadline:
                raise RenderTimeout("render timed out")
            if not p.is_alive() and not recv.poll(0.2):
                raise RuntimeError(f"render process ended without an answer (exit {p.exitcode})")
        try:
            status, payload = recv.recv()
        except EOFError:
            raise RuntimeError("render process ended without an answer")
        if status != "ok":
            raise RuntimeError(f"render failed ({payload})")
        return payload
    finally:
        if p.is_alive():
            p.kill()                                     # a timed-out render is stopped, not left holding the lock
        p.join(10)
        recv.close()


class YuvalRenderEngine:
    name, ready = "yuval", True
    style, quality, grow, margin = "slab", 95, 3, 16    # grow 3 px = D-47 (fronts + named extra areas + 3 px)
    target = staticmethod(_yuval_render_job)            # tests swap in a stand-in

    def __init__(self, timeout_s: float = 90.0):
        self.timeout_s = float(timeout_s)

    def d47_mask(self, shape, map_path):
        """D-47 from the map we hand the engine: the fronts (every pixel the map's quad touches, no anti-alias spill)
        ∪ the named extra areas of render.extra_mask (strips, plinths, surfaces), grown by 3 px."""
        _yuval_engine()
        from geom import load                            # noqa: E402 – our copy (vendor/yuval/agent)
        from render import extra_mask                    # noqa: E402
        spec = load(map_path)
        spec.pop("config", None)                         # no seam band (allow-list drops it already)
        s = 4
        q = [f["quad"] for f in spec["fronts"] if f.get("type", "front") == "front" and f.get("quad") is not None]
        m = _raster(shape, q, s).reshape(shape[0], s, shape[1], s).any(axis=(1, 3))
        ex = extra_mask(shape, spec)
        if ex is not None:
            m |= ex
        g = 2 * self.grow + 1
        return cv2.dilate(m.astype(np.uint8), np.ones((g, g), np.uint8)) > 0

    def render(self, image_bgr, map_doc, color_hex):
        deadline = time.monotonic() + self.timeout_s
        H, W = image_bgr.shape[:2]
        with tempfile.TemporaryDirectory(prefix="render_") as tmp:
            ok, buf = cv2.imencode(".png", image_bgr)    # lossless; the engine decodes by content, not by name
            if not ok:
                raise RuntimeError("photo encode failed")
            with open(os.path.join(tmp, "work.jpg"), "wb") as fh:
                fh.write(buf.tobytes())
            mp = os.path.join(tmp, "map_final.json")
            with open(mp, "w", encoding="utf-8") as fh:
                json.dump(engine_map(map_doc), fh)
            allowed = self.d47_mask(image_bgr.shape, mp)
            if not _YUVAL_LOCK.acquire(timeout=max(0.0, deadline - time.monotonic())):
                raise RenderTimeout("render queue")
            try:
                r = _run_child(self.target, (tmp, color_hex, self.style, W, self.quality, self.grow, self.margin,
                                             "map_final.json", None), deadline)
            finally:
                _YUVAL_LOCK.release()
        out, mask = r.get("after_raw"), r.get("paint_mask")
        if r.get("error") or out is None or mask is None:
            raise RuntimeError("render failed")
        if out.shape != image_bgr.shape or mask.shape != (H, W):
            raise RuntimeError("render size changed")
        mask = mask.astype(bool)
        wide = mask & ~allowed                           # D-47: never wider than fronts ∪ named areas + 3 px
        if wide.any():                                   # (e.g. the engine snapped a line past the map's line)
            out = out.copy()
            out[wide] = image_bgr[wide]
            mask = mask & allowed
        out, mask, hidden_px = keep_hidden(image_bgr, out, mask, map_doc)
        info = {k: r.get(k) for k in ("engine", "handles", "seconds", "raw_diff_outside", "warning")}
        info.update(painted_px=int(mask.sum()), d47_clipped_px=int(wide.sum()), hidden_px=hidden_px)
        return out, mask, info


def make_map_provider(kind: str) -> MapProvider:
    return {"off": OffMapProvider, "fake": FakeMapProvider, "agent": AgentMapProvider}[kind]()


def make_render_engine(kind: str, timeout_s: float = 90.0) -> RenderEngine:
    if kind == "yuval":
        return YuvalRenderEngine(timeout_s)
    return {"off": OffRenderEngine, "fake": FakeRenderEngine}[kind]()
