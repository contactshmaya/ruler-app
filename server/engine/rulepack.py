__version__ = "T3"
"""Load a vertical rule-pack (packs/<name>/rules.json) and merge it over the core defaults."""
import copy
import json
import os

from .harness import PACKS

# Core defaults = experiment/recolor.py v2 PARAMS, plus the T1 additions (scaled shrink, interior AA).
CORE_DEFAULTS = {
    "paint_types": ["front"],
    "handles": {"enabled": True},
    "edges": {
        "guided_r": 2, "guided_eps": 1e-4,
        "erode_px": 2,                    # shrink at the reference resolution ...
        "erode_ref_long_side": 2016,      # ... = the work-image long side (README)
        "erode_scale": True,              # T1: scale the shrink with the photo's long side
        "erode_min_px": 1, "erode_max_px": 4,
        "aa_px": 1,                       # T1: interior anti-aliasing ring width (inside the mask only)
        "shrink_at_image_border": False,  # T1: the photo frame is not a material edge - no shrink / AA there
    },
    "occluders": {"subtract": True, "classes": None, "dilate_px": 0},
    "vegetation": {"enabled": False},
    "bottom_cavity": {"enabled": False},
    "shading": {
        "material_split": 3.0, "illum_range": [0.08, 1.25], "texture_gain": 0.6, "shading_sigma": 0.012,
        "knee": -1.0, "slope": 0.5, "floor": -3.0, "ceil": 1.5, "chroma_min": 0.35,
    },
    "handle_refine": {
        "handle_core_dL": 8.0, "handle_wood_chroma": 8.0, "handle_keep_dab": 6.0, "handle_keep_dark": 30.0,
        "handle_shadow_dab": 3.0, "handle_shadow_min_chroma": 4.0, "handle_shadow_neutral_dL": 20.0,
    },
    # T3 (masks.handle_halo): shrink the handle cut-out to the metal - reclaim door-like pixels and the cast shadow
    # (handle core shifted along the per-segment light direction). Off until human review of output/T3_handle_halo/.
    "handle_halo": {
        "enabled": False, "metal_dL": 25.0, "door_dL": 8.0, "door_dab": 6.0, "shadow_min_dL": 6.0,
        "shadow_max_dL": 30.0, "max_shift_px": 14, "min_core_px": 30, "min_shadow_overlap": 0.25,
        "min_handles_agree": 2, "agree_px": 3.0, "segment_overlap": 0.5,
    },
    "colors": {"sage": "#7A8B74", "slate": "#3B536B"},
    "ai": {"provider": "reference"},
}

# The exact experiment v2 behaviour (fixed 2 px shrink, no AA) - used by the parity test.
LEGACY_V2_EDGES = {"erode_scale": False, "aa_px": 0, "shrink_at_image_border": True}


def deep_merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_pack(name_or_path, overrides=None):
    path = name_or_path if name_or_path.endswith(".json") else os.path.join(PACKS, name_or_path, "rules.json")
    with open(path, encoding="utf-8") as fh:
        pack = json.load(fh)
    merged = deep_merge(CORE_DEFAULTS, {k: v for k, v in pack.items() if not k.startswith("_")})
    merged = deep_merge(merged, overrides)
    merged["_pack"] = pack.get("vertical", os.path.basename(os.path.dirname(path)))
    merged["_pack_version"] = pack.get("pack_version")
    return merged


def load_hook(pack):
    """A vertical pack may ship packs/<name>/hook.py (declared in rules.json as "hook": "hook.py"). Returns the module
    or None. engine/ only calls the functions a pack provides; vertical heuristics never live in engine/."""
    name = pack.get("hook")
    if not name:
        return None
    import importlib.util
    path = os.path.join(PACKS, pack["_pack"], name)
    spec = importlib.util.spec_from_file_location(f"packs_{pack['_pack']}_hook", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
