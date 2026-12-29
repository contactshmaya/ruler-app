# Engine files copied into ruler-app (source + changes)

Copied 2026-12-03 from the Ruler engine repo (`C:\DIR\AIDIR\Ruler`, branch `t6-spill-measure`, last commit touching
them `8a57d01`). Only the modules the map editor's photo snap needs. `__version__` kept.

| File here | Source | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `line_fit.py` | `Ruler/engine/line_fit.py` (T7) | `4e0255b7b8fee6e399654e7d6d1d90591e08be72557904cc34784bdcd48dafe6` | 1 line: `_line_sides` imports `quads` from `engine.quads` instead of `engine.harness` (the harness imports Yuval's baseline `code/`, which is not in this repo). Behaviour unchanged. |
| `vp_correct.py` | `Ruler/engine/vp_correct.py` (T7) | `5e242bb819ab5979159b04e67e93da2035ed748e46c454294ce05316c12126e4` | none. Imported by `line_fit` (only when `wall_angle` is on) and, since 2026-12-06, called by the editor's "Straighten to perspective" (`/api/v1/straighten`, I18 / D-69) with the photo and default settings; no handle mask until T-156, since then (2026-12-28, D-27) with the photo's handle mask from `masks.build_mask` (`app.py:straighten_handles`, kitchens pack, `paint_over` off), so `flag_handle` acts. No change to this copy |
| `quads.py` | re-written from Yuval's baseline `Ruler/code/geom.py:intersect` (SHA-256 `03a428f3…d471d1`) and `Ruler/code/tools.py:quads` (`20fd1150…0fc60170`) | – | same maths, ~10 lines; no other part of his files |
| `qa.py` | `Ruler/engine/qa.py` (T2, Ruler commit `a975755`) | `1f7f1e1bbeabf4a5989b60e933ed404f378ebc7865896c69954c04e56780f767` | 2026-12-13 (cloud API): only `BleedError`, `assert_no_bleed`, `exterior_bleed_pct` copied (same code), for the render job's hard bleed refusal. Coverage / visibility QA not copied yet (comes with the renderer). **T-157 r2 (2026-12-28):** `assert_no_bleed` does its check in one pass and returns the measured exterior bleed share (% of pixels outside the mask with any changed value; 0.0 whenever it returns) so the job writes that number without a second pass. Refusal in effect unchanged: shape check first, then any changed value of any pixel outside the mask refuses (no tolerance; was `not np.array_equal(orig[~mask], out[~mask])`, `tests/test_bleed_measured_t157.py` checks both agree case by case). Its error text is unchanged. `exterior_bleed_pct` unchanged. Faster: about 100 / 400-480 ms vs 310-330 / 1140-1170 ms (old check + separate number) and 177 / 773 ms (old check alone) at 3 / 12 MP. |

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
| `straighten.py` | `Ruler/engine/straighten.py` (T10) – **replaced by the T10b copy, see T-029 below** | `345e5fbacb25439616c933d26181e4394301ad67ffc95b48a03dca36779a8d94` | `map_checked` also accepts the carpenter's "finish" mark `carpenter_checked` (D-177 r2, owner or carpenter; T-023 r2). Copy SHA-256 `8aba65b8…2102745`. Nothing else. |
| `masks.py` | `Ruler/engine/masks.py` (T10) – **replaced by the T10b copy, see T-029 below** | `5f544959ab892e6f1b054f32eb6b9d8737b78d793fdbe02f42da9dd56b6b2eda` | none (its `from .harness import handle_mask, quads` goes to the app's `harness.py` below) |
| `renderer.py` | `Ruler/engine/renderer.py` (T1) – **replaced by the T10b copy, see T-029 below** | `646710e04efbec0bb91243787bd872636b06b4fee4538fcf32159718539ba71a` | none. Only `to_lab` is used by the app (the app passes the step-1 image, so the engine's own `render` is not called); `render` comes along because `straighten.py` imports it |
| `rulepack.py` | `Ruler/engine/rulepack.py` (T3) | `cbb22b1c3eee2f5b691d7d4f817451926ce21800a9a8df9166e38852f1110b00` | none (`PACKS` from the app's `harness.py`; `load_hook` is not called, the pack's `hook.py` is not copied) |
| `../packs/kitchens/rules.json` | `Ruler/packs/kitchens/rules.json` (pack T10) – **replaced by the T10b copy, see T-029 below** | `a600943b751b16654ef142bfe6ea5e98049138a4141c8ccb71d7b7a041bc0f40` | one word: a customer's surname in the `dimensions._doc` note is replaced by "reference kitchen" (privacy: no names in the repo; the privacy check found it). Copy SHA-256 `8ad5a2cd…26c552`. `straighten.enabled` is false (owner review of the T10 sheets first). Its `ai` block (agent / SAM settings) is not read by the app; `hook.py` not copied |
| `vp_correct.py` | (already here, T7) | – | not re-copied: the 5f7706e file is the same apart from line endings (checked 2026-12-19) |
| `harness.py` | **not a copy**: the app's own bridge in place of Ruler's `engine/harness.py` (which puts Yuval's baseline `code/` on the path) | – | exports only `quads` (= `engine/quads.py`), `handle_mask` (= our copy of Yuval's agent `vendor/yuval/agent/geom.py`) and `PACKS` (= `server/packs`). Difference from Ruler's runs: Yuval's agent `handle_mask` is his baseline function plus one later rule (an arched / bow pull standing beside the door's side edge is kept as a handle, 16 lines); everything else in the function is the same (compared 2026-12-19). Copy SHA-256 `00006a80…ff6`. |

## T-029 (2026-12-20): engine sync T9e + T10b

Copied 2026-12-20 from the Ruler engine repo, read with `git show <commit>:<path>` (nothing in Ruler was checked out or
changed): T9e = commit `79c9a71` (plinth geometry), T10b = commit `5cf2323` (seam split, handles painted over D-185, no
white rim on moved fronts, min_move). `engine/map_post.py` (T9d, unchanged since) is not copied: `plinth.py` does not
import it, and the app does not run the plinth rule yet. `line_fit.py`, `vp_correct.py`, `rulepack.py`, `qa.py`,
`harness.py`: no change in Ruler between `5f7706e` and `5cf2323` (git diff empty), so not re-copied; `line_fit.py` here
equals the `79c9a71` file apart from the recorded import (checked 2026-12-20).
SHA-256 = of the file as stored in that commit (LF); copy SHA-256 = the file in this repo (LF).
**Every new behaviour is OFF in the app** (pack flags below); with the app pack the results are byte-identical to the
T10 copy (`server/tests/test_engine_sync_t029.py`, golden hashes taken with the T10 files before the copy).

| File here | Source | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `plinth.py` (new) | `Ruler/engine/plinth.py` (T9e, `79c9a71`) | `3444181cf30342e00779ec45ac34e3034da0add0603ad93d2059f172216a307e` | none (copy SHA-256 = source). Its `from engine.harness import quads` goes to the app's `harness.py` bridge; `line_fit` / `vp_correct` are the app's copies. `DEFAULTS["enabled"]` is False and nothing in the app calls `add_plinths` yet (no `map_post`). Emits lines `PLn_t`, `PLn_b`, `PLn_l`, `PLn_r`; a corner line shared by two plinths keeps the name the first plinth gave it (`PLn_l` / `PLn_r`) |
| `masks.py` | `Ruler/engine/masks.py` (T10b, `5cf2323`) | `5c0c0c049702b98eeb2d2de49cbad3a6439f578526c4956b3fc6d80739285997` | none (copy SHA-256 = source). New: `seam_band` (pack `seam_fill`) and `handles.paint_over`; both off in the app pack |
| `renderer.py` | `Ruler/engine/renderer.py` (T10b, `5cf2323`) | `255de4bda9a7c36b7f1554370ba2747a9281b5507e5271d7df4fd5b2e63e2770` | none (copy SHA-256 = source). New `fill_shading` runs only when `build_mask` returns painted-over handles (pack `handles.paint_over`, off) |
| `straighten.py` | `Ruler/engine/straighten.py` (T10b, `5cf2323`) | `14a390cc96e48e7f9db8acb0f49e9a7de5f91b9ca59585f03f43647d9971c134` | the same T-023 r2 change re-applied: `map_checked` also accepts `carpenter_checked`. Nothing else. Copy SHA-256 `510a3400b23720f92f48cfb6ed814f0bc6ab92eafb61eb16621b2adf4ffab3ea`. New `rim_fill_pt` (engine default 4.0 = on) and `min_move_pt` (0 = off) are set to 0.0 by the app pack |
| `../packs/kitchens/rules.json` | `Ruler/packs/kitchens/rules.json` (pack T10b, `5cf2323`) | `e45cac3fe50e6068bf03dd09d8a4ee23336f172b64e6e4600a3d80612faecde0` | (1) the same surname word in `dimensions._doc` replaced by "reference kitchen" (privacy). (2) flags off in the app (Ruler has them on): `handles.paint_over` false, `seam_fill.enabled` false, `plinth_rule.enabled` false; `straighten` gets `"rim_fill_pt": 0.0, "min_move_pt": 0.0`; each `_doc` notes "ruler-app copy (T-029)". `straighten.enabled` stays false (T-023). Copy SHA-256 `31fc977222d6fc20bacbdb4acacc3e73e56fbc766fd0fb6dcb5d23e1586f29bd` |

## T-082 (2026-12-24): plinth sync T9j + T9k

Copied 2026-12-24 from the Ruler engine repo, read with `git show 36d5bda:<path>` (nothing in Ruler was checked out or
changed). T9j = commit `784fba8` (owner answers on the T9i sheet), T9k = `b7820a5`, `585c709`, `36d5bda` (owner answers
on the T9j sheet and the owner's eye on the T9k crops); `36d5bda` contains both, so the file is taken from there.
Imports are unchanged since T9e (`vp_correct`, `line_fit`, and `engine.harness.quads` through the app's bridge).
**Where the app uses it:** nowhere outside tests. The app's maps come from Yuval's agent (`vendor/yuval/agent`, called by
`cloud/ai_provider.py`); renders use `vendor/yuval` too; from `server/engine` the app calls only `qa` (render bleed
refusal), `quads`, `rulepack` + `straighten` (Align fronts, off) and `line_fit` / `vp_correct` (editor snap / Straighten
to perspective). No `map_post` step exists, so `plinth_rule.enabled` stays **false**: turning it on needs a caller first.
SHA-256 = of the file as stored in that commit (LF); copy SHA-256 = the file in this repo (LF).

| File here | Source | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `plinth.py` | `Ruler/engine/plinth.py` (T9k, `36d5bda`; replaces the T9e copy) | `f43b4b8aa82e43146be308687c3652861f5770a8c1f425f9c6228e3c44fa8fe4` | none (copy SHA-256 = source; `tests/test_engine_sync_t082.py` checks it). New since T9e (all from Ruler, every one behind a `plinth_rule` setting): T9f/T9g vertical ends + corner joints, T9h re-align + one plinth per run, T9i end rules, T9j `seam_gap_keep` / `tall_by_neighbour` / `ajar_door_ends` / `reach_object`, T9k `wall_line` / `corner_top` / `corner_bay` (+ bay split). The app copy's only earlier local fix (none on `plinth.py`; the recorded ones are `line_fit.py` import and `straighten.py` `carpenter_checked`) is untouched |
| `../packs/kitchens/rules.json` | `plinth_rule` of `Ruler/packs/kitchens/rules.json` (pack T9k, `36d5bda`) | – (only this block) | the T9j / T9k settings copied (`end_rules`, `corner_in_len` 0.3, `corner_past_open`, `occlusion_trim`, `seam_gap_keep`, `tall_by_neighbour`, `ajar_door_ends`, `reach_object`, `wall_line`, `corner_top`, `corner_bay`) with their `_doc_t9j` / `_doc_t9k` notes and a `_doc_app` note; **`enabled` stays false** (Ruler has it on). Nothing else in the pack changed (the T10c / T11 blocks of the Ruler pack are not part of this card). Copy SHA-256 `e9919debc84fd8d1986137c6aab44d5141989167a7117eb97c0afbf6752eb47f` |
| `../tests/test_plinth_t9j_t082.py`, `../tests/test_plinth_t9k_t082.py` | `Ruler/tests/test_plinth_t9j.py`, `test_plinth_t9k.py` (`36d5bda`) | – | one import each: `from tools import quads` (Yuval's baseline `code/`, not in this repo) -> `from engine.quads import quads`; the harness comment. Tests and thresholds unchanged |

## T-085 (2026-12-24): the plinth step in the auto-map job

Copied 2026-12-24 from the Ruler engine repo with `git show 36d5bda:<path>` (nothing in Ruler changed).
**Where the app uses it:** `cloud/plinths.py` (`PlinthStep`, new, app code) runs after the agent's map is validated in
`cloud/jobs.py` `_auto_map`: `map_post.post_map` with only the pack's `plinth_rule` (so the `near_edge` / `bottom_snap`
branches, whose modules are not in the app, never run), in a worker with a time limit (60 s). The agent's map is kept
on a time-out, an error, a checked map, any change to a non-plinth front or an invalid result. `ready` = the pack's
`plinth_rule.enabled` (still **false**: on by default only after the T-085 bench and the owner's eye). The step is
version-agnostic: a later plinth sync replaces `plinth.py` / the pack block only.

| File here | Source | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `map_post.py` | `Ruler/engine/map_post.py` (T11, last changed `4301dd1`; read at `36d5bda`) | `967f43a883ed106034b88200b57102140e4ad0e19a2323d6340c24cb57845a45` | none (copy SHA-256 = source; `tests/test_plinths_live_t085.py` checks it) |
| `../tests/test_plinth_t9f_t085.py`, `../tests/test_plinth_t9g_t085.py`, `../tests/test_plinth_t9i_t085.py` | `Ruler/tests/test_plinth_t9f.py`, `test_plinth_t9g.py`, `test_plinth_t9i.py` (`36d5bda`) | – | imports only (Vera's note on T-082): `from tools import quads` -> `from engine.quads import quads`; t9f's `validate` -> `from vendor.yuval.agent.tools import validate`; the harness comment. Tests and thresholds unchanged |

## T-085 r2 (2026-12-25): plinth sync T9l (T-083 r1 / r2 + D-245)

Copied 2026-12-25 from the Ruler engine repo with `git show 0ec1d5a:<path>` (nothing in Ruler changed). T9l = `faa8fff`
(T-083: ajar_nearest, end_colour_trim), `1e0d35a` (T-083 r2: end_seam), `0ec1d5a` (T-085 r2, owner D-245: under an
open bay the plinth follows the photo's band - continues in one pass, or stops at a cavity; open_bay_band). The step
(`cloud/plinths.py`) is unchanged; `plinth_rule.enabled` stays **false** until the owner's eye passes the T-085 crops.

| File here | Source | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `plinth.py` | `Ruler/engine/plinth.py` (T9l, `0ec1d5a`; replaces the T9k copy) | `a49f1a59c9b1fca10520be6affcfcedadaf5ed739f0db6d6a6bb13ae8913419d` | none (copy SHA-256 = source; `tests/test_engine_sync_t082.py` now pins this one, version T9l, source tag `plinth_rule T9l`) |
| `../packs/kitchens/rules.json` | `plinth_rule` of `Ruler/packs/kitchens/rules.json` (pack T9l, `0ec1d5a`) | – (only this block) | the T9l settings copied (`ajar_nearest`, `end_colour_trim`, `end_seam`, `open_bay_band`) with `_doc_t9l`; **`enabled` stays false** |
| `../tests/test_plinth_t9l_t085.py` | `Ruler/tests/test_plinth_t9l.py` (`0ec1d5a`) | – | imports only: `from tools import quads` -> `from engine.quads import quads`; the harness comment |

## T-128 (2026-12-27): seam gap centre + gap width (Ruler T12, CTO decision D-286)

Copied 2026-12-27 from the Ruler engine repo, branch `t128-seam-gap`, commit `4ba3ea9` (worktree `Ruler-wt\t097`).
SHA-256 = of the file as stored in that commit (LF); copy SHA-256 = the file here (LF). Run by the live plinth step
(`cloud/plinths.py`, last in its post_map call); its guard accepts exactly the step's own changes (`undo_seam_gaps`).
The render side is app code: `cloud/providers.py` (`engine_seam_gaps` allow-list, cap 12 px; `keep_seam_gaps`) and
`vendor/yuval/agent/render.py` (`RULER_SEAM_GAP_NO_JOINT`).

| File here | Source | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `seam_gap.py` (new) | `Ruler/engine/seam_gap.py` (T12 r2, `793637b`; r1 `4ba3ea9` was `2143f886...`) | `4732b32710c18b7a2213de92e38369a4a1e95d1bf11d6aede5c912f3ac0e67d3` | none (copy SHA-256 = source; pinned in `tests/test_engine_sync_t082.py`). Its `from engine.harness import quads` goes to the app's `harness.py` bridge. r2 (owner's eye FIX own_075318 RR): a gap needs a real dark core (core L* <= 0.25 x the darker face's) |
| `map_post.py` | `Ruler/engine/map_post.py` (T12, `4ba3ea9`; replaces the `fef619d` copy `f18238c7...`) | `b18eca0f36d9ebb116e04b1cfe9b1a3c822a56dbc0d39d11e91d0250a79662b4` | none (pinned in `tests/test_plinths_live_t085.py` and `tests/test_engine_sync_t082.py`). New step 4 `seam_gap` |
| `../packs/kitchens/rules.json` | `seam_gap` block of `Ruler/packs/kitchens/rules.json` (pack T12, `4ba3ea9`) | – (only this block) | `enabled` true; `_doc` names the app side. Ruler's `masks.py` / `renderer.py` T12 change (the band leaves Ruler's own paint mask) is not copied: the app renders with Yuval's engine |

## T-113 follow-up (2026-12-27): plinth sync T9p r6 (floor gap, corner clip, top snap, bay floor, thin panel)

Copied 2026-12-27 from the Ruler engine repo, branch `t113-followup-geom`, commit `fef619d` (base `69113b1`; made in
Ruler first, no app-only divergence). T9p: the floor clamp takes the thin dark plinth-floor gap (`floor_gap`); a part's
slanted bottom at a corner joint moves the joint's top (`corner_part_clip`); the plinth top snaps to the bottom line of
the fronts on it, split at a front's side where those bottoms differ, pieces keep the parent's `run` (`top_snap`; the
renderer lights a run as one, e771615); the open-bay joint judges with the photo's floor line (`bay_floor`); r6: a split
plinth is clamped and measured over its whole span. New `engine/thin_panel.py` (r2, owner point 10): a thin "panel" in
the gap between two fronts is dropped, run by `map_post` before the plinth rule. `cloud/plinths.py` (app code, not a
copy) passes `thin_panel` to `post_map` when the pack has it on, and its guard accepts exactly the panels that step
reports as dropped.

| File here | Source | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `plinth.py` | `Ruler/engine/plinth.py` (T9p r7, `995bb1a`; replaces the T9o copy; r6 `fef619d` was `24f6fc63...`) | `dfd40b070ac3dfeb40263ef9643dcf21b7681b31c59d3a608bf3777c0c5d325e` | none (copy SHA-256 = source, LF; `tests/test_engine_sync_t082.py` pins it, version T9p, source tag `plinth_rule T9p`). r7 (`bay_run`, owner's eye): a plinth carried across an open bay takes the run id of the plinth it continues |
| `map_post.py` | `Ruler/engine/map_post.py` (`fef619d`; replaces the T11 copy) | `f18238c78015359a67a49d17b8dd9fa583d799c51dfc79d0d06fe4a09584fff3` | none (pinned in `tests/test_plinths_live_t085.py` and `tests/test_engine_sync_t082.py`) |
| `thin_panel.py` (new) | `Ruler/engine/thin_panel.py` (T9p r2, `fef619d`) | `19ff1c77aa30d38ad45f0690959b63da26af7317491250c9ac91cb0b180b6aa3` | none (pinned in `tests/test_engine_sync_t082.py`) |
| `../packs/kitchens/rules.json` | `plinth_rule` + `thin_panel` of `Ruler/packs/kitchens/rules.json` (pack T9p r6, `fef619d`) | – (only these blocks) | `floor_gap`, `corner_part_clip`, `top_snap`, `bay_floor` (true), `bay_run` (r7, **false** since r7b: a shared run kept two boards' photo difference) with `_doc_t9p*`; `thin_panel` block (on); the app's `pack_version` stays its own |
| `../tests/test_plinth_t9p_t113.py`, `../tests/test_thin_panel_t113.py` | `Ruler/tests/test_plinth_t9p.py`, `Ruler/tests/test_thin_panel.py` (`fef619d`) | – | imports only: `from tools import quads` -> `from engine.quads import quads`; the harness comment |

## T-113 c (2026-12-26): plinth sync T9o (plinth bottom never below the floor line found in the photo)

Copied 2026-12-26 from the Ruler engine repo, branch `t113-plinth-light-depth`, commit `f2356d6` (base T9n `a813052`;
the change was made in Ruler first, no app-only divergence; the same files are unchanged in `69113b1` on `t113-with-t105`).
T9o: where the band under the plinth's colour is floor on columns that agree on one line, the plinth's bottom moves up
onto that seam (`floor_clamp`; up only; ends, corners (D-266) and the open-bay joint (T-097) untouched; no floor line
found -> nothing changes); new check `floor_paint_px`. `engine/map_post.py` is unchanged.

| File here | Source | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `plinth.py` | `Ruler/engine/plinth.py` (T9o, `f2356d6`; replaces the T9n copy) | `1299f9e3acb759f2f910b49fbbdb9b00190c126805b2048cb8c2123c35120fe3` | none (copy SHA-256 = source, LF; `tests/test_engine_sync_t082.py` pins it, version T9o, source tag `plinth_rule T9o`) |
| `../packs/kitchens/rules.json` | `plinth_rule` of `Ruler/packs/kitchens/rules.json` (pack T9o, `f2356d6`) | – (only this block) | `floor_clamp` (true) with `_doc_t9o`; the app's `pack_version` stays its own |
| `../tests/test_plinth_t9o_t113.py` | `Ruler/tests/test_plinth_t9o.py` (`f2356d6`) | – | imports only: `from tools import quads` -> `from engine.quads import quads`; the harness comment |

## T-104 (2026-12-25): plinth sync T9n (own_hob_low W1: to the corner, top below the fronts; D-266)

Copied 2026-12-25 from the Ruler engine repo, branch `t104-plinth-corner`, commit `a813052` (base T9m r3 `22dd676`;
the change was made in Ruler first, no app-only divergence). T9n: under an end side panel standing on the run's line,
when the photo walk found plinth under it, the plinth runs to the panel's outer side (`panel_corner`); a plinth top
end more than 1 px inside a front / panel standing on it moves down onto that bottom line (`top_below_parts`).
`engine/map_post.py` is unchanged.

| File here | Source | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `plinth.py` | `Ruler/engine/plinth.py` (T9n, `a813052`; replaces the T9m r3 copy) | `992a527c3d9cdfbdbded695b9cdc95e095e2512c60be974fb5463a32780c7b90` | none (copy SHA-256 = source, LF; `tests/test_engine_sync_t082.py` pins it, version T9n, source tag `plinth_rule T9n`) |
| `../packs/kitchens/rules.json` | `plinth_rule` of `Ruler/packs/kitchens/rules.json` (pack T9n, `a813052`) | – (only this block) | `panel_corner`, `top_below_parts` (true) with `_doc_t9n` |
| `../tests/test_plinth_t9n_t104.py` | `Ruler/tests/test_plinth_t9n.py` (`a813052`) | – | imports only: `from tools import quads` -> `from engine.quads import quads`; the harness comment |

## T-097 (2026-12-25): plinth sync T9m (own_hob_low: open bay, end panel)

Copied 2026-12-25 from the Ruler engine repo, branch `t097-open-bay-plinth`, commits `880c36e` + r2 `5fe3c31` + r3 `22dd676` (base T9l `0ec1d5a`;
the change was made in Ruler first, no app-only divergence). T9m: the outward end walk judges by the colours at
that end (`end_local_colour`), and two plinths on one straight line with an open bay between them meet in one joint
(`line_bay`). `engine/map_post.py` is unchanged.

| File here | Source | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `plinth.py` | `Ruler/engine/plinth.py` (T9m r3, `22dd676`; replaces the T9l copy) | `2f81a5b9c666bbdd2a7a20792f2c9bc09c802d2a0599cc9dc5192dd610c42bb6` | none (copy SHA-256 = source, LF; `tests/test_engine_sync_t082.py` now pins this one, version T9m, source tag `plinth_rule T9m`) |
| `../packs/kitchens/rules.json` | `plinth_rule` of `Ruler/packs/kitchens/rules.json` (pack T9m, `880c36e`) | – (only this block) | `end_local_colour`, `line_bay` (true) with `_doc_t9m`; `_doc_app` notes T-097 |
| `../tests/test_plinth_t9m_t097.py` | `Ruler/tests/test_plinth_t9m.py` (`5fe3c31`) | – | imports only: `from tools import quads` -> `from engine.quads import quads`; the harness comment |

## T-129 r3 (2026-12-27): D-288 plinths are recessed (Ruler T12 r3)

`masks.py` (the app's T10b copy) gets the same D-288 part as Ruler's `engine/masks.py` T12 r3 (branch
`t129-plinth-recessed`): `RECESSED_TYPES = ("plinth",)`, `recessed_ids(ref_map)`, and `visible_quad_mask(..., recessed)`
ignores a front's `behind` entry naming a plinth (used by `build_mask` and `reference_region`). The rest of the copy
stays T10b, so its SHA-256 is not the Ruler file's (it was not pinned before either). `cloud/providers.hidden_mask` uses
`recessed_ids` the same way. No pinned file (`plinth.py`, `map_post.py`, `thin_panel.py`, `seam_gap.py`) changed.

## T-132 A (2026-12-27): near-edge refinement per front (Ruler T13) + recess-aware plinth wall end (Ruler T9q)

Made in Ruler first on branch `t132a-near-edge` (worktree `Ruler-wt/t9k`, from `9b025de`), commit `4716934`; copied
byte for byte. The app runs `edge_refine` from `cloud/edge_step.py` (its own guard) BEFORE the plinth step; Ruler's
`map_post.py` is unchanged (pinned SHA unchanged), so the step is not part of `post_map`.

| File here | Source | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `edge_refine.py` (new) | `Ruler/engine/edge_refine.py` (T13, `4716934`) | `8c1de2f4888884b0bfa46bc361eff053e6cf8363f321940f364ae34a312275db` | none (copy SHA-256 = source, LF; pinned in `tests/test_engine_sync_t082.py`) |
| `plinth.py` | `Ruler/engine/plinth.py` (T9q, `4716934`; replaces the T9p r7 copy) | `2bf9e16128bfb1d298177cddf8348d084486f445c78063eb4de58cb7a2f02d91` | none (copy SHA-256 = source, LF) |
| `../packs/kitchens/rules.json` | `plinth_rule` of Ruler's pack (`4716934`) + the app's own `edge_refine` block | – | `plinth_rule.wall_recess` true + `_doc_t9q`; `edge_refine.enabled` **true** here (Ruler: false, its map_post does not run it) |
| `../tests/test_plinth_wall_recess_t132.py` | `Ruler/tests/test_plinth_wall_recess.py` (`4716934`) | – | imports only (`engine.quads`, `tests.test_plinth_t9i_t085`) |
| `../tests/test_edge_refine_t132.py` | app's own (its `TestEdgeRefineEngine` = Ruler `tests/test_edge_refine.py`) | – | plus the guard, step and job tests |

T-132 A r2: `edge_refine.py` replaced by Ruler T13 r2 `7d67e5d` (SHA-256 `242ce2bc14c78fe9cded68c4918579278e9a81bc65469415e8fc461c6dbdae35`, copy = source): the outside level is the first dip's own dark run (075445 U5 left side). No threshold changed.

T-132 A r3 (CTO rule, dishwasher end): `plinth.py` replaced by Ruler T9q r2 `bd3fab8` (SHA-256 `9de9da610ce61e2d46fe0871eb6761948f9aa7cb43fd9a7d6394109e0493075a`, copy = source): `appliance_door_end` (pack on). `../tests/test_plinth_appliance_end_t132.py` = Ruler `tests/test_plinth_appliance_end.py` (imports only).

T-142 (owner's high-angle demo points 1, 2, 7): `plinth.py` replaced by Ruler T9q r3 + r3b `9db3e7c` (SHA-256 `3dd88349ab48083f91249eb1b9c76bef2b4d68c767a5454bec56b52a6c0fce24`, copy = source): `floor_joints` (pack on) - an edge is not skipped as shading when the floor's tile joints run on up through the band under it and end at it and the photo's other plinths agree on the depth. `../tests/test_plinth_floor_joints_t142.py` = Ruler `tests/test_plinth_floor_joints.py` (imports only).

T-143 (owner's high-angle demo points 5, 6): `plinth.py` replaced by Ruler T9q r4 `c82948f` (SHA-256 `b053cd1978f0fb6eaa6ed929cd95e6257c83c10e0af98d7f4a587cba6f585ae1`, copy = source): `border_run_on` (pack on) - where the front beyond a plinth's end is cut by the photo edge, the plinth runs on under it to the frame or its visible end instead of stopping flush. `../tests/test_plinth_border_run_on_t143.py` = Ruler `tests/test_plinth_border_run_on.py` (imports only).

T-142 owner's eye (T-139 points 2, 7): `plinth.py` replaced by Ruler T9q r3c `e70d2c1` (SHA-256 `0fed35df1b522ad0c0b6bb28c37f1ea3ed52b42f54ce76ce0c1bd204aacbeb5b`, copy = source): under `floor_joints`, a run whose edge the floor joints kept gets its bottom line moved up onto the plinth's own thin dark gap with the floor (no new setting). `../tests/test_plinth_floor_joints_t142.py` = Ruler `tests/test_plinth_floor_joints.py` (imports only).

T-138 (verified own_075418 dishwasher end): `plinth.py` replaced by Ruler T9q r5 `087fc03` (SHA-256 `1602f809ce18b23a3c5cc07c306bf78cca892c706dc39bf5ac3444bf273b42e4`, copy = source): `side_strip` (pack on) - at an appliance end, a cabinet side seen as a strip between the plinth and the appliance ends the plinth at the strip's inner edge (setback_de / end_de / setback_out unchanged). `../tests/test_plinth_side_strip_t138.py` = Ruler `tests/test_plinth_side_strip.py` (imports only).

## T-159 step 1 (2026-12-29): on-screen visibility rule, report only (rulebook mismatch a1, D-02 / D-18)

Copied 2026-12-29 from the Ruler engine repo, read from the working file `C:\DIR\AIDIR\Ruler\engine\qa.py` (clean in
git, last commit touching it `98e954e`; nothing in Ruler was changed, not even line endings).
Source SHA-256 (file, LF) `1f7f1e1bbeabf4a5989b60e933ed404f378ebc7865896c69954c04e56780f767` (the same file as the
2026-12-13 `qa.py` copy above). Copied block = source lines 54-204 (`VISIBILITY_DEFAULTS`, `_lab`, `_dE`,
`visibility_qa`), SHA-256 of the block (LF, no final newline) `4d427047242b1ef6738cb722c0353fa4930aca6ec3ef8162917f87ec1b007650`.

| File here | Source | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `visibility_qa.py` (new) | `Ruler/engine/qa.py` lines 54-204 (T2) | file `1f7f1e1b...0f767`, block `4d427047...7650` | none in the block (byte for byte; thresholds = the approved 2026-11-23 numbers, `tests/test_visibility_qa_t159.py` checks the block hash and the numbers). Added only: a module docstring, `import numpy as np`, `__version__ = "T2"` (put in a new file so `qa.py` and `assert_no_bleed` stay byte for byte unchanged). `front_coverage` and `mask_iou` not copied (not needed). **Report only:** nothing in the job runner, render engine or self-test calls it; `cloud/visibility_report.py` (app code, not a copy) builds its inputs from the app render, `scripts/measure_visibility_t159.py` runs it over the local renders. |

T-159 r2 (2026-12-29, CTO decision b): the copy is now called by the render job, REPORT ONLY (`cloud/jobs.py` -> `cloud/visibility_report.log_report`, after `assert_no_bleed` passed): one log line per render with ids and numbers, never raises, never refuses, changes no number of the result. The copied block is unchanged (same hash). `visibility_report._touched` draws each front's quad in its own box (same pixels as `providers._raster` folded, checked on 300 random quads) to keep the cost low.

T-159 r3 (2026-12-29, CTO): the render job no longer waits for the check: `cloud/jobs.py` hands it to `visibility_report.submit_report` (one background check at a time, dropped when busy, arrays freed when it ends) after the result is built. The copied block is unchanged.

T-162 (2026-12-29, **D-313**, owner on dashboard ask visibility-vs-worktop-trim: "Leave the strip out"): an **app-side input change**, not a change to the copy. `cloud/visibility_report.measure` recomputes the T-144 worktop band exactly as `providers.keep_worktop` does (same call on the same clipped map) and, on each front in its `trimmed` list only, takes the band's own pixels out of that front's mask before calling `visibility_qa`. Every other front and every pixel outside the band is measured as before. The copied block (hash `4d427047...7650`) and its numbers (98 %, 1.0 pt, 2.0 pt, 4 pt2, 100 pt) are unchanged; `tests/test_visibility_worktop_strip_t162.py` checks them against Ruler's file. Still report only.

T-162 r2 (2026-12-29, CTO): the band is no longer recomputed by the check. `providers.keep_worktop` leaves the T-144 step's own band mask on its report, the engines move it to the render info as `worktop_band_mask` (the report stays JSON), and `cloud/jobs.py` hands it with the `trimmed` ids to the check (`visibility_report.worktop_from_info`). No band in the info (old job, no worktop step, unusable mask) = nothing left out (stricter). Copied block and numbers unchanged.
