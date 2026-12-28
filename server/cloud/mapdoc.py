"""Map JSON check against the repo's single schema (`schema/map.schema.json`, app-CLAUDE §6a) – the same file the
web's Zod types are tested against, so web and engine can't drift.

A small validator for the keywords that schema uses (type, required, properties, additionalProperties, items,
minItems, maxItems, minLength, minimum, maximum, enum, local $ref) – no new package. Plus checks the schema can't say:
every side names an existing line, front ids are unique, size limits, and the openings rules (elevation (b), the same
checks as web/src/core/schema.ts).
"""
import hashlib
import json
import logging
import math
import os
from pathlib import Path

SCHEMA_PATH = Path(os.environ.get("MAP_SCHEMA_PATH", Path(__file__).resolve().parents[2] / "schema" / "map.schema.json"))
SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
MAX_FRONTS = 2000
MAX_LINES = 8000
MAX_BYTES = 2_000_000

log = logging.getLogger("ruler.engine.mapdoc")
ROW_OVERRIDES = ("W", "B")

_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool}


class MapInvalid(ValueError):
    pass


def _check(node, schema, where):
    if "$ref" in schema:                                  # local only: "#/$defs/name"
        ref = schema["$ref"]
        if not ref.startswith("#/$defs/"):
            raise MapInvalid(f"{where}: unsupported $ref")
        schema = SCHEMA["$defs"][ref.removeprefix("#/$defs/")]
    t = schema.get("type")
    if t == "number":
        if isinstance(node, bool) or not isinstance(node, (int, float)) or not math.isfinite(node):
            raise MapInvalid(f"{where}: number expected")
    elif t == "integer":                                  # JSON Schema: 3.0 is an integer (as Zod's .int() reads it)
        if isinstance(node, bool) or not (isinstance(node, int) or (isinstance(node, float) and node.is_integer())):
            raise MapInvalid(f"{where}: integer expected")
    elif t in _TYPES:
        if not isinstance(node, _TYPES[t]) or (t != "boolean" and isinstance(node, bool)):
            raise MapInvalid(f"{where}: {t} expected")
    if isinstance(node, (int, float)) and not isinstance(node, bool):
        if node < schema.get("minimum", -math.inf) or node > schema.get("maximum", math.inf):
            raise MapInvalid(f"{where}: out of range")
    if "enum" in schema and node not in schema["enum"]:
        raise MapInvalid(f"{where}: not one of {schema['enum']}")
    if isinstance(node, str) and len(node) < schema.get("minLength", 0):
        raise MapInvalid(f"{where}: too short")
    if isinstance(node, list):
        if len(node) < schema.get("minItems", 0) or len(node) > schema.get("maxItems", 10 ** 9):
            raise MapInvalid(f"{where}: wrong number of items")
        if "items" in schema:
            for i, x in enumerate(node):
                _check(x, schema["items"], f"{where}[{i}]")
    if isinstance(node, dict):
        for k in schema.get("required", []):
            if k not in node:
                raise MapInvalid(f"{where}: '{k}' missing")
        props = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for k, v in node.items():
            if k in props:
                _check(v, props[k], f"{where}.{k}")
            elif isinstance(extra, dict):
                _check(v, extra, f"{where}.{k}")
            elif extra is False:
                raise MapInvalid(f"{where}: unknown key '{k}'")


PAINTED_KINDS = ("door", "drawer", "panel")
OPENING_KINDS = PAINTED_KINDS                    # elevation (b): an opening is set only on a door, drawer or panel
HINGED = ("hinge_left", "hinge_right", "lift_up")
NEVER_QUOTED_KINDS = ("appliance", "other")   # D-119


def front_kind(f: dict) -> str:
    """Same as web/src/core/ops.ts frontKind."""
    t = f.get("type", "front")
    if t in ("glass", "plinth", "opening", "appliance"):
        return t
    if t == "panel" or (t == "front" and f.get("kind") == "panel"):
        return "panel"
    if t == "front":
        return "drawer" if f.get("kind") == "drawer" else "door"
    return "other"


def migrate_map(doc: dict) -> list[str]:
    """D-96 / D-119 migration of an older map, in place (same rules as web/src/core/classes.ts migrateMap):
    - a door / drawer / panel with quote false and no class gets not_quoted 'not_replaced' (what the old switch did:
      not painted); not_quoted elsewhere is dropped, except a valid one on glass with quote false (T-024, engine
      contract: glass + paint_only is painted);
    - D-119: quote true on an appliance / other part (frame, recess ...) is removed (never quoted) and its id added to
      the map's `quote_moved_out` note, so the carpenter adds that work as extra lines (D-89); quote false is kept.
    Returns the ids changed."""
    changed, moved = [], []
    for f in doc.get("fronts", []):
        before = (f.get("not_quoted"), "not_quoted" in f, f.get("quote"), "quote" in f)
        if front_kind(f) in PAINTED_KINDS and f.get("quote") is False:
            if f.get("not_quoted") not in ("paint_only", "not_replaced"):
                f["not_quoted"] = "not_replaced"
        elif not ("glass" in (f.get("type"), f.get("kind")) and f.get("quote") is False
                  and f.get("not_quoted") in ("paint_only", "not_replaced")):
            f.pop("not_quoted", None)      # T-024 (engine contract 12-19): a valid class on glass with quote false is kept
        if front_kind(f) in NEVER_QUOTED_KINDS and f.get("quote") is True:
            del f["quote"]
            moved.append(f.get("id"))
        if before != (f.get("not_quoted"), "not_quoted" in f, f.get("quote"), "quote" in f):
            changed.append(f.get("id"))
    if moved:
        old = doc.get("quote_moved_out") or []
        doc["quote_moved_out"] = old + [i for i in dict.fromkeys(moved) if i not in old]
    return changed


def check_openings(doc: dict) -> None:
    """Elevation (b) rules the schema can't say (same as web/src/core/schema.ts `openingErrors`)."""
    for f in doc["fronts"]:
        fid = f["id"]
        if "opening" in f and front_kind(f) not in OPENING_KINDS:
            raise MapInvalid(f"front '{fid}': opening only on a door, drawer or panel")
        if ("hinges" in f or "hinge_cups" in f) and f.get("opening") not in HINGED:
            raise MapInvalid(f"front '{fid}': hinges only with a hinged or lift-up opening")
        if "hinge_cups" in f and len(f["hinge_cups"]) != f.get("hinges", -1):
            raise MapInvalid(f"front '{fid}': one cup position per hinge")


def check_undersides(doc: dict) -> None:
    """T-149 (D-295): the underside cover marks name parts of this map, and a typed depth is > 0 (the schema keeps it
    <= 3000). Same as web/src/core/schema.ts `undersideErrors`."""
    ids = {f["id"] for f in doc["fronts"]}
    for i, c in enumerate(doc.get("underside_covers") or []):
        for fid in c["fronts"]:
            if fid not in ids:
                raise MapInvalid(f"underside cover {i}: names a missing front '{fid}'")
        if "strip" in c and c["strip"] not in ids:
            raise MapInvalid(f"underside cover {i}: names a missing strip '{c['strip']}'")
        if "depth_mm" in c and not c["depth_mm"] > 0:
            raise MapInvalid(f"underside cover {i}: depth must be above 0")


def drop_bad_row_override(doc) -> bool:
    """T-009d r2 (Vera): a row_override that is not W / B is dropped with a warning (logged, no map content), in place;
    the map is kept and the row shows its guess again. Same as web/src/core/schema.ts parseMap. → True when dropped."""
    if isinstance(doc, dict) and "row_override" in doc and doc["row_override"] not in ROW_OVERRIDES:
        del doc["row_override"]
        log.warning("map row_override dropped: not W or B")
        return True
    return False


CHECK_MARKS = ("owner_checked", "carpenter_checked")   # D-77 owner's mark, D-177 carpenter's finish


def marks_digest(m: dict) -> str:
    """T-154: SHA-256 of the map apart from the two check marks (JSON, sorted keys): "the same map" for the marks."""
    body = {k: v for k, v in m.items() if k not in CHECK_MARKS}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()


def stale_marks(doc: dict, first_seen) -> list[str]:
    """T-154 (rulebook a2, r4): the check marks in `doc` that do not hold, so the save drops them.

    `first_seen(key, value)` gives `marks_digest` of the FIRST earlier saved version of this map that carried
    `key == value`, or None when no earlier version ever carried that value. Mark values are ISO times stamped by the
    check itself (editor: `owner_check` / `finish`), so a value never seen before is a fresh check of the map sent and
    is kept, and a value seen before is kept only while the map equals (`marks_digest`) the version it was set on. Using
    the first carrier, not the newest, also holds on older data where a mark was carried onto later edits; from r1 on
    every version carrying a value equals its first one. A mark once dropped stays dropped however often a stale client
    sends it again, with or without mark-less versions in between."""
    out = []
    digest = None
    for k in CHECK_MARKS:
        v = doc.get(k)
        if v is None:
            continue
        seen = first_seen(k, v)
        if seen is None:
            continue
        digest = digest or marks_digest(doc)
        if seen != digest:
            out.append(k)
    return out


def validate_map(doc) -> dict:
    """→ the map, migrated to the current fields (D-96, `migrate_map`); unknown keys kept, as the schema allows.
    Raises MapInvalid with a short reason."""
    if len(json.dumps(doc)) > MAX_BYTES:
        raise MapInvalid("map too large")
    drop_bad_row_override(doc)
    _check(doc, SCHEMA, "map")
    if len(doc["fronts"]) > MAX_FRONTS or len(doc["lines"]) > MAX_LINES:
        raise MapInvalid("too many fronts or lines")
    seen = set()
    for i, f in enumerate(doc["fronts"]):
        if f["id"] in seen:
            raise MapInvalid(f"front id '{f['id']}' used twice")
        seen.add(f["id"])
        for s in f["sides"]:
            if s not in doc["lines"]:
                raise MapInvalid(f"front '{f['id']}' names a missing line '{s}'")
    check_openings(doc)
    check_undersides(doc)
    migrate_map(doc)
    return doc
