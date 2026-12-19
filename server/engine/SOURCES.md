# Engine files copied into ruler-app (source + changes)

Copied 2026-12-03 from the Ruler engine repo (`C:\DIR\AIDIR\Ruler`, branch `t6-spill-measure`, last commit touching
them `8a57d01`). Only the modules the map editor's photo snap needs. `__version__` kept.

| File here | Source | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `line_fit.py` | `Ruler/engine/line_fit.py` (T7) | `4e0255b7b8fee6e399654e7d6d1d90591e08be72557904cc34784bdcd48dafe6` | 1 line: `_line_sides` imports `quads` from `engine.quads` instead of `engine.harness` (the harness imports Yuval's baseline `code/`, which is not in this repo). Behaviour unchanged. |
| `vp_correct.py` | `Ruler/engine/vp_correct.py` (T7) | `5e242bb819ab5979159b04e67e93da2035ed748e46c454294ce05316c12126e4` | none. Imported by `line_fit` (only when `wall_angle` is on) and, since 2026-12-06, called by the editor's "Straighten to perspective" (`/api/v1/straighten`, I18 / D-69) with the photo, no handle mask, default settings |
| `quads.py` | re-written from Yuval's baseline `Ruler/code/geom.py:intersect` (SHA-256 `03a428f3…d471d1`) and `Ruler/code/tools.py:quads` (`20fd1150…0fc60170`) | – | same maths, ~10 lines; no other part of his files |
| `qa.py` | `Ruler/engine/qa.py` (T2, Ruler commit `a975755`) | `1f7f1e1bbeabf4a5989b60e933ed404f378ebc7865896c69954c04e56780f767` | 2026-12-13 (cloud API): only `BleedError`, `assert_no_bleed`, `exterior_bleed_pct` copied (same code), for the render job's hard bleed refusal. Coverage / visibility QA not copied yet (comes with the renderer). |

## T-023 (2026-12-19): "Align fronts" engine (D-176 / D-177)

Copied 2026-12-19 from the Ruler engine repo, branch `t10-straighten`, commit `5f7706e15b204111fff332c102f6f5d3033b0085`
(read with `git show 5f7706e:<path>`; nothing in Ruler was checked out or changed). Contract: Ruler
`output/T10_straighten_20261219/RESULT.md` "Engine API": `image, qa = straighten(photo, map, asis_render, pack)`;
`qa["shown"]` False → the image is the step-1 image unchanged and `qa["reason"]` says why. The server calls it only from
`cloud/straighten.py` (STRAIGHTEN_PREVIEW=engine, and only while the pack has `straighten.enabled`, which is off).
SHA-256 = of the file as stored in that commit (LF).
Correction (T-023 r3, QA F1): the first version of this note named commit `8813125`, which no longer exists in Ruler
(the branch was rewritten); every source hash below was re-checked against `5f7706e` (read only) and matches.

| File here | Source | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `straighten.py` | `Ruler/engine/straighten.py` (T10) | `345e5fbacb25439616c933d26181e4394301ad67ffc95b48a03dca36779a8d94` | `map_checked` also accepts the carpenter's "finish" mark `carpenter_checked` (D-177 r2, owner or carpenter; T-023 r2). Copy SHA-256 `8aba65b8…2102745`. Nothing else. |
| `masks.py` | `Ruler/engine/masks.py` (T10) | `5f544959ab892e6f1b054f32eb6b9d8737b78d793fdbe02f42da9dd56b6b2eda` | none (its `from .harness import handle_mask, quads` goes to the app's `harness.py` below) |
| `renderer.py` | `Ruler/engine/renderer.py` (T1) | `646710e04efbec0bb91243787bd872636b06b4fee4538fcf32159718539ba71a` | none. Only `to_lab` is used by the app (the app passes the step-1 image, so the engine's own `render` is not called); `render` comes along because `straighten.py` imports it |
| `rulepack.py` | `Ruler/engine/rulepack.py` (T3) | `cbb22b1c3eee2f5b691d7d4f817451926ce21800a9a8df9166e38852f1110b00` | none (`PACKS` from the app's `harness.py`; `load_hook` is not called, the pack's `hook.py` is not copied) |
| `../packs/kitchens/rules.json` | `Ruler/packs/kitchens/rules.json` (pack T10) | `a600943b751b16654ef142bfe6ea5e98049138a4141c8ccb71d7b7a041bc0f40` | one word: a customer's surname in the `dimensions._doc` note is replaced by "reference kitchen" (privacy: no names in the repo; the privacy check found it). Copy SHA-256 `8ad5a2cd…26c552`. `straighten.enabled` is false (owner review of the T10 sheets first). Its `ai` block (agent / SAM settings) is not read by the app; `hook.py` not copied |
| `vp_correct.py` | (already here, T7) | – | not re-copied: the 5f7706e file is the same apart from line endings (checked 2026-12-19) |
| `harness.py` | **not a copy**: the app's own bridge in place of Ruler's `engine/harness.py` (which puts Yuval's baseline `code/` on the path) | – | exports only `quads` (= `engine/quads.py`), `handle_mask` (= our copy of Yuval's agent `vendor/yuval/agent/geom.py`) and `PACKS` (= `server/packs`). Difference from Ruler's runs: Yuval's agent `handle_mask` is his baseline function plus one later rule (an arched / bow pull standing beside the door's side edge is kept as a handle, 16 lines); everything else in the function is the same (compared 2026-12-19). Copy SHA-256 `00006a80…ff6`. |
