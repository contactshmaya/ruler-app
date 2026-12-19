__version__ = "T10-app"
"""ruler-app bridge in place of Ruler's engine/harness.py (T-023, the "align fronts" engine copy).

Ruler's harness puts Yuval's baseline `code/` on sys.path and re-exports from it; that folder is not in this repo. The
copied engine modules (masks, renderer, rulepack, straighten) need only three names from it:
  - `quads`        → engine.quads.quads (same maths, re-written; see SOURCES.md)
  - `handle_mask`  → our copy of Yuval's agent geom.py (vendor/yuval/agent/geom.py). His agent version is the
                     baseline function plus one later rule (an arched / bow pull beside the door's side edge is kept as
                     a handle); see SOURCES.md.
  - `PACKS`        → server/packs (the kitchens rule pack copied from Ruler)
Nothing else of Ruler's harness (photo lists, refs, output folders, the evaluator) is used or copied.
"""
import os

from vendor.yuval.agent.geom import handle_mask  # noqa: F401

from .quads import quads  # noqa: F401

PACKS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "packs")
