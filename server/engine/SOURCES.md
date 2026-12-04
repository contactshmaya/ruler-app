# Engine files copied into ruler-app (source + changes)

Copied 2026-12-03 from the Ruler engine repo (`C:\DIR\AIDIR\Ruler`, branch `t6-spill-measure`, last commit touching
them `8a57d01`). Only the modules the map editor's photo snap needs. `__version__` kept.

| File here | Source | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `line_fit.py` | `Ruler/engine/line_fit.py` (T7) | `4e0255b7b8fee6e399654e7d6d1d90591e08be72557904cc34784bdcd48dafe6` | 1 line: `_line_sides` imports `quads` from `engine.quads` instead of `engine.harness` (the harness imports Yuval's baseline `code/`, which is not in this repo). Behaviour unchanged. |
| `vp_correct.py` | `Ruler/engine/vp_correct.py` (T7) | `5e242bb819ab5979159b04e67e93da2035ed748e46c454294ce05316c12126e4` | none (imported by `line_fit`; only used when `wall_angle` is on, which the editor does not use) |
| `quads.py` | re-written from Yuval's baseline `Ruler/code/geom.py:intersect` (SHA-256 `03a428f3…d471d1`) and `Ruler/code/tools.py:quads` (`20fd1150…0fc60170`) | – | same maths, ~10 lines; no other part of his files |
