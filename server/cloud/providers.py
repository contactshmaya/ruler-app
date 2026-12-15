"""Engines behind adapters: the automatic map (paid) and the recolour render ($0).

Automatic map
- `AgentMapProvider` (in `ai_provider.py`, T-011): the Claude agent maps of `Ruler/tests/run_t7_agent_maps.py`
  (our copy of Yuval's agent in `vendor/yuval/agent/`). Not ready (→ AUTO_MAP_OFF) until ANTHROPIC_API_KEY is set.
- `FakeMapProvider` – $0, development / tests / staging only (refused in production): finds light rectangles in the
  photo (works on the synthetic kitchen) and returns them as a map. A recorded-response stand-in, not an engine.

Render
- `YuvalRenderEngine` – TODO(render-yuval): Yuval's `render_one` (D-18; our copy must go under server/vendor/yuval/
  with SOURCES.md) changed to also return its paint mask, so the server can run assert_no_bleed on the array before
  encoding. Glass not recoloured (owner 2026-11-29). Until then NotConfigured → reason RENDER_OFF.
- `FakeRenderEngine` – $0 flat recolour inside the front quads (keeps the photo's light), for tests and staging.
Every engine returns (out_bgr, paint_mask, info); the job runner refuses the render if any pixel outside the mask
changed (engine/qa.assert_no_bleed, app-CLAUDE §0).
"""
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
    """Glass is never recoloured (owner 2026-11-29). D-96: a front left out of the quote is painted only when it is
    "paint, don't quote" (not_quoted 'paint_only'); "the client keeps it" and old maps' plain quote false are not."""
    if front.get("type", "front") not in ("front", "panel") or front.get("kind") == "glass":
        return False
    return front.get("quote", True) is not False or front.get("not_quoted") == "paint_only"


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


class YuvalRenderEngine:
    name, ready = "yuval", False

    def render(self, image_bgr, map_doc, color_hex):
        raise NotConfigured("RENDER_ENGINE=yuval is not wired yet")


def make_map_provider(kind: str, settings=None) -> MapProvider:
    if kind == "agent":
        from .ai_provider import AgentMapProvider
        return AgentMapProvider.from_settings(settings) if settings is not None else AgentMapProvider()
    return {"off": OffMapProvider, "fake": FakeMapProvider}[kind]()


def make_render_engine(kind: str) -> RenderEngine:
    return {"off": OffRenderEngine, "fake": FakeRenderEngine, "yuval": YuvalRenderEngine}[kind]()


def __getattr__(name):                     # `providers.AgentMapProvider` without a circular import
    if name == "AgentMapProvider":
        from .ai_provider import AgentMapProvider
        return AgentMapProvider
    raise AttributeError(name)
