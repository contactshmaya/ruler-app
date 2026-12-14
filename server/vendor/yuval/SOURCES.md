# Our copies of Yuval's files (app-CLAUDE §0, D-19)

Originals are never touched. Each file here keeps its source path and the original's SHA-256; every change we make
to a copy is listed in its row (what and why).

| File here | Source (local copy of Yuval's delivery) | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `elev.py` | `Ruler/output/yuval_package/07-לבקשת-שמעיה/שרטוט-2/code/elev.py` (שרטוט 2) | `6ae37428ec7f476534746ea422f99cfb03cea19f76165d3134810da9c5f0d397` | none (copied 2026-12-13, byte for byte) |
| `server/cloud/elevation.py` (not in this folder) | `analyse`, `classify`, `number`, `find_holes`, `counts`, `units`, `base_info` and `MAX_VIEW_DEG` from `…/שרטוט-2/code/draw.py` | `7e46fe0a3effd90499285ec92d913767d9479d258ea51ecb4fcb1d9ee0c8628a` | 2026-12-13: only the analysis part is copied; the PDF / drawing part is not (needs `reportlab` + `python-bidi`, new packages awaiting the owner). In the copied functions: two no-op lines dropped (unused `Ubot` in `classify`, `d['door'] -= 0` in `counts`), Hebrew comments / docstrings put in English; maths unchanged. `elevation_json` (ours) feeds `analyse` only fronts with 4 sides and turns its result into plain JSON (relative boxes, no mm). |
