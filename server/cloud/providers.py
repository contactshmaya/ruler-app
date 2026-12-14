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
  Textures / colour library from RENDER_ASSETS_DIR (never in git). One render at a time (the engine keeps
  module-level caches and switches).
- `FakeRenderEngine` – $0 flat recolour inside the front quads (keeps the photo's light), for tests and staging.
Every engine returns (out_bgr, paint_mask, info); the job runner refuses the render if any pixel outside the mask
changed (engine/qa.assert_no_bleed, app-CLAUDE §0).
"""
import json
import os
import sys
import tempfile
import threading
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
        return out, mask, {"painted_px": int(mask.sum()), "fronts": len(q)}


class OffRenderEngine:
    name, ready = "off", False

    def render(self, image_bgr, map_doc, color_hex):
        raise NotConfigured("RENDER_ENGINE=off")


YUVAL_AGENT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor", "yuval", "agent")
_YUVAL_LOCK = threading.Lock()


def _yuval_engine():
    if YUVAL_AGENT not in sys.path:
        sys.path.insert(0, YUVAL_AGENT)                  # Yuval's modules import each other by plain name
    import export_web                                    # noqa: E402 – our copy (vendor/yuval/agent)
    return export_web


def engine_map(map_doc: dict) -> dict:
    """The map as the renderer gets it: fronts that must not be painted (glass, out of the quote) are left out."""
    keep = [f for f in map_doc["fronts"] if "glass" not in (f.get("type"), f.get("kind")) and f.get("quote", True) is not False]
    return {**map_doc, "fronts": keep}


class YuvalRenderEngine:
    name, ready = "yuval", True
    style, quality, grow, margin = "slab", 95, 3, 16    # grow 3 px = D-47 (fronts + named extra areas + 3 px)

    def render(self, image_bgr, map_doc, color_hex):
        H, W = image_bgr.shape[:2]
        with tempfile.TemporaryDirectory(prefix="render_") as tmp:
            ok, buf = cv2.imencode(".png", image_bgr)    # lossless; the engine decodes by content, not by name
            if not ok:
                raise RuntimeError("photo encode failed")
            with open(os.path.join(tmp, "work.jpg"), "wb") as fh:
                fh.write(buf.tobytes())
            with open(os.path.join(tmp, "map_final.json"), "w", encoding="utf-8") as fh:
                json.dump(engine_map(map_doc), fh)
            with _YUVAL_LOCK:
                E = _yuval_engine()
                r = E.render_job((tmp, color_hex, self.style, W, self.quality, self.grow, self.margin,
                                  "map_final.json", None))
        out, mask = r.get("after_raw"), r.get("paint_mask")
        if r.get("error") or out is None or mask is None:
            raise RuntimeError("render failed")
        if out.shape != image_bgr.shape or mask.shape != (H, W):
            raise RuntimeError("render size changed")
        info = {k: r.get(k) for k in ("engine", "handles", "seconds", "raw_diff_outside", "warning")}
        info["painted_px"] = int(mask.sum())
        return out, mask.astype(bool), info


def make_map_provider(kind: str) -> MapProvider:
    return {"off": OffMapProvider, "fake": FakeMapProvider, "agent": AgentMapProvider}[kind]()


def make_render_engine(kind: str) -> RenderEngine:
    return {"off": OffRenderEngine, "fake": FakeRenderEngine, "yuval": YuvalRenderEngine}[kind]()
