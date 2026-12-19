"""T-023 – the "align fronts" step (D-176 step 2; D-177 checked maps only) behind STRAIGHTEN_PREVIEW:

  off     the route refuses with STRAIGHTEN_OFF (default; production too until the owner reviews the sheets)
  stub    the as-is render with a dashed frame (tests, smoke, screenshots; never in production)
  engine  the real engine call (server/engine/straighten.py, copied from Ruler t10-straighten 8813125, SOURCES.md):
              image, qa = straighten(photo, map, asis_render, pack)
          Ready only when the kitchens pack has straighten.enabled (off in the pack until the owner reviews the T10
          sheets), so switching this on changes nothing until the pack does.

The engine's contract is mirrored here only: `Straightener.straighten(photo, map_doc, asis) -> (image, info)`, with
info = {"shown": bool, "reason_code": str | None, "reason": engine text | None, ...}. When shown is False the image is
the step-1 image unchanged and the app shows the reason code's text (web/messages preview.straighten.notShown.*).
"""
import logging

import numpy as np

log = logging.getLogger("ruler.engine.straighten")

# the engine's qa["reason"] texts (engine/straighten.py) -> the app's reason codes (one text each, HE + EN)
REASON_PREFIXES = (
    ("map not checked", "not_checked"),
    ("wide-angle lens", "wide_lens"),
    ("no painted fronts", "no_fronts"),
    ("weak vertical vanishing point", "weak_vp"),
    ("hard QA failed", "qa_failed"),
)
REASON_CODES = tuple(c for _, c in REASON_PREFIXES) + ("other",)


def reason_code(text):
    """The engine's reason text -> one of REASON_CODES (None when there is no reason)."""
    if not text:
        return None
    for prefix, code in REASON_PREFIXES:
        if str(text).startswith(prefix):
            return code
    return "other"


def straighten_stub(img: np.ndarray) -> np.ndarray:
    """Stub for the "align fronts" step: the as-is render with a dashed frame round the edge, so a test (and a person)
    can tell the two images apart. No geometry here."""
    out = img.copy()
    h, w = out.shape[:2]
    t, dash = max(4, min(h, w) // 150), max(16, min(h, w) // 40)
    for x in range(0, w, 2 * dash):
        out[:t, x:x + dash] = (180, 60, 200)
        out[h - t:, x:x + dash] = (180, 60, 200)
    for y in range(0, h, 2 * dash):
        out[y:y + dash, :t] = (180, 60, 200)
        out[y:y + dash, w - t:] = (180, 60, 200)
    return out


class OffStraightener:
    name, ready = "off", False

    def straighten(self, photo, map_doc, asis):
        raise RuntimeError("STRAIGHTEN_PREVIEW=off")


class StubStraightener:
    name, ready = "stub", True

    def straighten(self, photo, map_doc, asis):
        return straighten_stub(asis), {"shown": True, "reason_code": None, "reason": None, "stub": True}


class EngineStraightener:
    """The real engine. `pack_overrides` (tests / review runs only) are merged over the kitchens pack."""
    name = "engine"

    def __init__(self, pack_overrides=None):
        from engine.rulepack import load_pack
        self.pack = load_pack("kitchens", pack_overrides)
        self.ready = bool((self.pack.get("straighten") or {}).get("enabled"))

    def straighten(self, photo, map_doc, asis):
        from engine.straighten import straighten
        # the work image has no EXIF (re-encoded on upload, app-CLAUDE §3): the engine's lens guard cannot run here
        out, qa = straighten(photo, map_doc, asis, self.pack)
        info = {"shown": bool(qa.get("shown")), "reason": qa.get("reason"), "reason_code": reason_code(qa.get("reason")),
                "hard_fail": qa.get("hard_fail") or [], "skipped": len(qa.get("skipped") or [])}
        if not info["shown"]:
            log.info("straighten not shown: %s", info["reason_code"])           # a code only, never map or image data
        return out, info


def make_straightener(kind: str, pack_overrides=None):
    if kind == "stub":
        return StubStraightener()
    if kind == "engine":
        return EngineStraightener(pack_overrides)
    return OffStraightener()
