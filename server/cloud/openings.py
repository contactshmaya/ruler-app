"""Elevation (b): what the PDF needs to draw a front's opening, hinges and handle (design 2026-12-17 §3).

CTO Q14: the guess lives only in the TS core (web/src/core/openings.ts), which writes `opening_src: "guess"`; this file
never guesses an opening, it only reads the map and the shared rule file `schema/hinge-rules.json` for the defaults the
map leaves out (hinge count by height, cup positions, handle by kind and row). Same rules as the TS `defaultHinges`,
`cupsOf` and `handleOf`; the tests check both against the same file.
"""
import json
import os
from pathlib import Path

RULES_PATH = Path(os.environ.get("HINGE_RULES_PATH", Path(__file__).resolve().parents[2] / "schema" / "hinge-rules.json"))
RULES = json.loads(RULES_PATH.read_text(encoding="utf-8"))

HINGED = ("hinge_left", "hinge_right", "lift_up")
SIDE_HINGED = ("hinge_left", "hinge_right")


def has_openings(fronts: list[dict]) -> bool:
    """The map carries opening data (the carpenter opened the Openings mode): the PDF draws symbols and fills."""
    return any("opening" in f for f in fronts)


def default_hinges(edge_mm: float | None) -> int:
    """Hinge count by the size along the hinge edge (height; the width for a lift-up). Unknown: the rule's value."""
    if edge_mm is None or not edge_mm > 0:
        return RULES["hinges_unknown_height"]
    for r in RULES["hinges_by_height"]:
        if edge_mm <= r["max_mm"]:
            return r["hinges"]
    return RULES["hinges_over_max"]


def hinge_count(f: dict, w_mm: float | None, h_mm: float | None) -> int:
    if f.get("opening") not in HINGED:
        return 0
    n = f.get("hinges")
    if isinstance(n, (int, float)) and not isinstance(n, bool):     # 3.0 = 3 (schema "integer", as Zod reads it)
        return int(n)
    return default_hinges(w_mm if f["opening"] == "lift_up" else h_mm)


def cups(f: dict, w_mm: float | None, h_mm: float | None) -> list[tuple[str, float | None]]:
    """(edge, mm from that edge) per cup: the front's own, else the defaults – cup 1 from the top, the rest from the
    bottom (lift-up: from the left, the last from the right), middle ones spaced evenly; None = needs the size."""
    n = hinge_count(f, w_mm, h_mm)
    own = f.get("hinge_cups")
    if isinstance(own, list) and len(own) == n:
        return [(c["edge"], float(c["mm"])) for c in own]
    lift = f.get("opening") == "lift_up"
    length = w_mm if lift else h_mm
    first = RULES["lift_up_cup_side_mm"] if lift else RULES["cup_top_mm"]
    last = RULES["lift_up_cup_side_mm"] if lift else RULES["cup_bottom_mm"]
    out: list[tuple[str, float | None]] = []
    for i in range(n):
        if i == 0:
            out.append(("left" if lift else "top", float(first)))
        elif i == n - 1:
            out.append(("right" if lift else "bottom", float(last)))
        elif length is None:
            out.append(("left" if lift else "bottom", None))
        elif lift:
            out.append(("left", float(round(first + (length - first - last) * i / (n - 1)))))
        else:
            out.append(("bottom", float(round(last + (length - first - last) * (n - 1 - i) / (n - 1)))))
    return out


def place_for(f: dict, kind: str, row: str) -> str:
    """Where a chosen handle sits when no place is given (rule file), by kind and row ("W" = wall row)."""
    o, p = f.get("opening"), RULES["handle_places"]
    return p["drawer"] if (o == "drawer" or kind == "drawer") else p["lift_up"] if o == "lift_up" else \
        p["wall_door"] if row == "W" else p["base_door"]


def handle_of(f: dict, kind: str, row: str, kitchen: dict | None) -> dict | None:
    """The handle drawn: the front's own, else the kitchen's default (placed as the kind needs), else None – no
    handle is guessed (owner 2026-12-18). Same as the TS `handleOf`."""
    if isinstance(f.get("handle"), dict):
        return f["handle"]
    if not isinstance(kitchen, dict):
        return None
    place = place_for(f, kind, row)
    return {**kitchen, "place": "center" if place == "center" else kitchen.get("place", place)}
