"""Snap of estimated front sizes to standard sizes (Yuval 8(a)) for the internal mm PDF – the same rule and the same
data file as web/src/core/sizes.ts (`schema/size-rules.json`); both test suites run the shared cases in
`schema/rules.cases.json`, so the two copies of the rule can't drift apart.

A width or height near a standard cabinet size becomes that size minus the gap; fronts that look identical (same kind
within `same_mm` on both sides, or linked by "same size as") get one size: the group's mean, snapped once. A group
holding the typed front keeps the typed width (D-111). The raw size stays beside it; both are estimates.
"""
import json
import math
import os
from pathlib import Path

RULES_PATH = Path(os.environ.get("SIZE_RULES_PATH", Path(__file__).resolve().parents[2] / "schema" / "size-rules.json"))
RULES = json.loads(RULES_PATH.read_text(encoding="utf-8"))


def whole_mm(v: float) -> str:
    """A size in whole mm for the PDF (T-009d r3): never a fraction (633.333… → "633"), halves up as the app's
    web/src/core/numbers.ts `formatMm` (Math.round); no thousands sign, as the PDF's other figures."""
    return str(int(math.floor(v + 0.5)))


def snap_mm(raw: float, axis: str, r: dict = RULES) -> tuple[float, float | None]:
    """→ (size, standard it snapped to or None). Same as sizes.ts `snapMm`."""
    if not (isinstance(raw, (int, float)) and math.isfinite(raw) and raw > 0):
        return raw, None
    best, best_d = None, math.inf
    for s in r["widths_mm"] if axis == "w" else r["heights_mm"]:
        d = min(abs(raw - s), abs(raw - (s - r["gap_mm"])))
        if d <= r["near_mm"] and d < best_d:
            best, best_d = s, d
    return (raw, None) if best is None else (best - r["gap_mm"], best)


def snap_sizes(fronts: list[dict], r: dict = RULES) -> dict[str, dict]:
    """fronts: {key, id, photo, kind, widthMm, heightMm, sizeLike?, typedW?} → key: {w, h, stdW, stdH, group}.
    Same as sizes.ts `snapSizes`."""
    parent = {f["key"]: f["key"] for f in fronts}

    def find(k):
        while parent[k] != k:
            k = parent[k]
        return k

    for i, a in enumerate(fronts):
        for b in fronts[i + 1:]:
            if a["photo"] != b["photo"]:
                continue
            linked = a.get("sizeLike") == b["id"] or b.get("sizeLike") == a["id"]
            near = a["kind"] == b["kind"] and abs(a["widthMm"] - b["widthMm"]) <= r["same_mm"] \
                and abs(a["heightMm"] - b["heightMm"]) <= r["same_mm"]
            if linked or near:
                ra, rb = find(a["key"]), find(b["key"])
                if ra != rb:
                    parent[rb] = ra
    groups: dict[str, list[dict]] = {}
    for f in fronts:
        groups.setdefault(find(f["key"]), []).append(f)
    out = {}
    for g, lst in groups.items():
        mean = lambda k: sum(f[k] for f in lst) / len(lst)  # noqa: E731
        typed = next((f for f in lst if f.get("typedW")), None)
        w = (typed["widthMm"], None) if typed else snap_mm(mean("widthMm"), "w", r)
        h = snap_mm(mean("heightMm"), "h", r)
        for f in lst:
            out[f["key"]] = {"w": w[0], "h": h[0], "stdW": w[1], "stdH": h[1], "group": g}
    return out
