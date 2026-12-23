"""Start-up render self-test (T-046): one render of a built-in synthetic kitchen through the full render path.

Staging / production: after the render assets are ready (cloud/render_assets.py), the engine renders this kitchen once
through YuvalRenderEngine.render – the same process start, allow-listed environment, asset folder, D-47 / D-115 cuts –
and checks the result with the same bleed assert the job runner uses (engine/qa.assert_no_bleed, 0.00 %, never
relaxed). Until that passes the renderer is not ready: /health render {available: false, reason: RENDER_OFF} and
the render routes answer 503 RENDER_OFF. So production proves its renderer without any user photo, and health never
says "available" for a renderer that can't render. T-049: the reason code (SELF_TEST_<...>, ASSETS_<...>) goes to the
log only, never to the open /health; a failed self-test is tried again with backoff (providers.YuvalRenderEngine);
after the first pass one full-size synthetic render is timed and its headroom to the render timeout logged.

The kitchen is drawn rectangles generated here (same layout as make_synthetic.py / the tests' synthetic kitchen):
never a customer photo. Logs: PASS / FAIL, a reason code, the failure text (exception type + code file:line, our own
messages with paths scrubbed: cloud/diag.py) and the seconds.
"""
import logging
import time

import numpy as np

from .diag import describe

log = logging.getLogger("ruler.engine.render_selftest")

W, H = 900, 600
COLOR = "#3B536B"
MIN_PAINTED_SHARE = 0.15        # the painted fronts cover ~0.3 of the frame; less = the render did not paint the fronts


def kitchen(w: int = W, h: int = H) -> np.ndarray:
    """Drawn rectangles only (wall, 4 upper doors, base door / 2 drawers / door) – never a customer photo."""
    img = np.full((h, w, 3), (175, 185, 190), np.uint8)
    sx, sy = w / 1800, h / 1200
    boxes = [(200, 140, 500, 520), (503, 140, 800, 520), (803, 140, 1100, 520), (1103, 140, 1400, 520),
             (200, 680, 600, 1060), (603, 680, 1000, 860), (603, 863, 1000, 1060), (1003, 680, 1400, 1060)]
    for x0, y0, x1, y1 in boxes:
        img[int(y0 * sy):int(y1 * sy), int(x0 * sx):int(x1 * sx)] = (228, 230, 232)
    return img


def kitchen_map(w: int = W) -> dict:
    """The kitchen's fronts as a map (shared lines), one glass front, one front out of the quote."""
    s = w / 1800

    def L(a, b):
        return [[a[0] * s, a[1] * s], [b[0] * s, b[1] * s]]
    lines = {"UT": L((0, 140), (1800, 140)), "UB": L((0, 520), (1800, 520)),
             "V0": L((200, 0), (200, 1200)), "V1": L((501.5, 0), (501.5, 1200)), "V2": L((801.5, 0), (801.5, 1200)),
             "V3": L((1101.5, 0), (1101.5, 1200)), "V4": L((1400, 0), (1400, 1200)),
             "BT": L((0, 680), (1800, 680)), "BB": L((0, 1060), (1800, 1060)), "BM": L((600, 861.5), (1000, 861.5)),
             "W1": L((601.5, 600), (601.5, 1100)), "W2": L((1001.5, 600), (1001.5, 1100))}
    fronts = [{"id": "U1", "kind": "door", "group": "U", "sides": ["UT", "V1", "UB", "V0"]},
              {"id": "U2", "kind": "door", "group": "U", "sides": ["UT", "V2", "UB", "V1"]},
              {"id": "U3", "kind": "door", "group": "U", "sides": ["UT", "V3", "UB", "V2"]},
              {"id": "U4", "type": "glass", "kind": "door", "group": "U", "sides": ["UT", "V4", "UB", "V3"]},
              {"id": "B1", "kind": "door", "group": "B", "sides": ["BT", "W1", "BB", "V0"]},
              {"id": "B2", "kind": "drawer", "group": "B", "sides": ["BT", "W2", "BM", "W1"]},
              {"id": "B3", "kind": "drawer", "group": "B", "sides": ["BM", "W2", "BB", "W1"]},
              {"id": "B4", "kind": "door", "group": "B", "quote": False, "sides": ["BT", "V4", "BB", "W2"]}]
    return {"lines": lines, "fronts": fronts}


def run(render) -> tuple[bool, str | None, str | None]:
    """render(image, map, colour) -> (out, mask, info), the engine's own render. Returns (passed, code, text):
    code None on PASS, else SELF_TEST_TIMEOUT / SELF_TEST_BLEED / SELF_TEST_BAD_OUTPUT / SELF_TEST_ERROR."""
    from engine.qa import BleedError, assert_no_bleed
    from .providers import RenderTimeout
    img, mp = kitchen(), kitchen_map()
    t0 = time.monotonic()
    code, text = None, None
    try:
        out, mask, _info = render(img, mp, COLOR)
        if out is None or mask is None or out.shape != img.shape or mask.shape != img.shape[:2]:
            code, text = "SELF_TEST_BAD_OUTPUT", "wrong image or mask size"
        else:
            assert_no_bleed(img, out, mask)                          # the job runner's hard refusal, unchanged
            share = float(np.asarray(mask, bool).mean())
            if share < MIN_PAINTED_SHARE:
                code, text = "SELF_TEST_BAD_OUTPUT", f"painted share {share:.3f} < {MIN_PAINTED_SHARE}"
    except RenderTimeout as e:
        code, text = "SELF_TEST_TIMEOUT", describe(e)
    except BleedError as e:
        code, text = "SELF_TEST_BLEED", type(e).__name__
    except Exception as e:                                           # noqa: BLE001 – fail closed on anything
        code, text = "SELF_TEST_ERROR", describe(e)
    secs = time.monotonic() - t0
    if code is None:
        log.info("render self-test PASS (%.1f s)", secs)
        return True, None, None
    log.error("render self-test FAIL %s: %s (%.1f s) – renderer off (RENDER_OFF)", code, text, secs)
    return False, code, text


HEADROOM_MIN = 2.0              # T-049: the render timeout should be at least 2x a real-size render


def log_retry(tries: int, code: str | None, delay_s: float) -> None:
    """T-049: one line per failed start-up try (the FAIL line above has the code location); render stays off."""
    log.warning("render self-test try %d failed (%s) – renderer off (RENDER_OFF), next try in %.0f s",
                tries, code or "SELF_TEST_ERROR", delay_s)


def time_full_size(render, timeout_s: float, size: tuple[int, int] = (1800, 1200)) -> dict:
    """T-049: one render of the synthetic kitchen at real size (≈ a phone photo after the server's resize), timed.
    Logs the seconds and the headroom to the render timeout; WARNING when the headroom is under 2x (raise
    RENDER_TIMEOUT_S or speed the render up). Log only: it never turns the renderer off (the self-test is the gate;
    every job keeps its own bleed refusal)."""
    from .providers import RenderTimeout
    w, h = size
    img, mp = kitchen(w, h), kitchen_map(w)
    t0 = time.monotonic()
    code = None
    try:
        render(img, mp, COLOR)
    except RenderTimeout:
        code = "TIMEOUT"
    except Exception as e:                                           # noqa: BLE001 – log only
        code = type(e).__name__
    secs = time.monotonic() - t0
    headroom = (timeout_s / secs) if secs > 0 else float("inf")
    if code is not None:
        log.warning("render timing %dx%d: failed %s after %.1f s (timeout %.0f s)", w, h, code, secs, timeout_s)
    elif headroom < HEADROOM_MIN:
        log.warning("render timing %dx%d: %.1f s, timeout %.0f s, headroom %.1fx < %.0fx – raise RENDER_TIMEOUT_S "
                    "or speed the render up", w, h, secs, timeout_s, headroom, HEADROOM_MIN)
    else:
        log.info("render timing %dx%d: %.1f s, timeout %.0f s, headroom %.1fx", w, h, secs, timeout_s, headroom)
    return {"size": [w, h], "seconds": round(secs, 1), "timeout_s": timeout_s, "headroom": round(headroom, 1),
            "code": code}
