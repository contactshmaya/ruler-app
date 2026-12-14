"""Map JSON check against the repo's single schema (`schema/map.schema.json`, app-CLAUDE §6a) – the same file the
web's Zod types are tested against, so web and engine can't drift.

A small validator for the keywords that schema uses (type, required, properties, additionalProperties, items,
minItems, maxItems, minLength) – no new package. Plus checks the schema can't say: every side names an existing
line, front ids are unique, and size limits.
"""
import json
import math
import os
from pathlib import Path

SCHEMA_PATH = Path(os.environ.get("MAP_SCHEMA_PATH", Path(__file__).resolve().parents[2] / "schema" / "map.schema.json"))
SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
MAX_FRONTS = 2000
MAX_LINES = 8000
MAX_BYTES = 2_000_000

_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool}


class MapInvalid(ValueError):
    pass


def _check(node, schema, where):
    t = schema.get("type")
    if t == "number":
        if isinstance(node, bool) or not isinstance(node, (int, float)) or not math.isfinite(node):
            raise MapInvalid(f"{where}: number expected")
    elif t in _TYPES:
        if not isinstance(node, _TYPES[t]) or (t != "boolean" and isinstance(node, bool)):
            raise MapInvalid(f"{where}: {t} expected")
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


def validate_map(doc) -> dict:
    """→ the map (unchanged; unknown keys kept, as the schema allows). Raises MapInvalid with a short reason."""
    if len(json.dumps(doc)) > MAX_BYTES:
        raise MapInvalid("map too large")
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
    return doc
