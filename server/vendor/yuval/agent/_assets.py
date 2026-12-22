"""RULER-APP (ours, not Yuval's): where the renderer's image / colour assets live.

`colors/` (shade library, Formex web scrape) and `materials/` (textures, ~45 MB) are never in git (app-CLAUDE §1).
They are read from the folder in RENDER_ASSETS_DIR. When it is not set, development falls back to the local Ruler
copy of Yuval's delivery 08 (git-ignored, outside this repo).
Staging / production (T-036): the engine downloads them at start-up from the private Supabase Storage bucket
`render-assets` into /data/render-assets (or RENDER_ASSETS_DIR), checks every file against the bucket's manifest
(SHA-256) and hands that folder to the render process as RENDER_ASSETS_DIR (server/cloud/render_assets.py).
"""
import os

_REL = os.path.join("Ruler", "output", "yuval_08", "A1-A2-מנוע", "agent")


def _dev_default():
    """The nearest folder above this file that has Ruler/output/yuval_08/... (the repo's parent in development)."""
    d = os.path.dirname(os.path.abspath(__file__))
    while True:
        cand = os.path.join(d, _REL)
        if os.path.isdir(cand):
            return cand
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def root():
    return os.environ.get("RENDER_ASSETS_DIR") or _dev_default() or os.path.dirname(os.path.abspath(__file__))
