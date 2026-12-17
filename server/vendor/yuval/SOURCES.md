# Our copies of Yuval's files (app-CLAUDE §0, D-19)

Originals are never touched. Each file here keeps its source path and the original's SHA-256; every change we make
to a copy is listed in its row (what and why).

| File here | Source (local copy of Yuval's delivery) | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `elev.py` | `Ruler/output/yuval_package/07-לבקשת-שמעיה/שרטוט-2/code/elev.py` (שרטוט 2) | `6ae37428ec7f476534746ea422f99cfb03cea19f76165d3134810da9c5f0d397` | none (copied 2026-12-13, byte for byte) |
| `server/cloud/elevation.py` (not in this folder) | `analyse`, `classify`, `number`, `find_holes`, `counts`, `units`, `base_info` and `MAX_VIEW_DEG` from `…/שרטוט-2/code/draw.py` | `7e46fe0a3effd90499285ec92d913767d9479d258ea51ecb4fcb1d9ee0c8628a` | 2026-12-13: only the analysis part is copied; the PDF / drawing part is not (needs `reportlab` + `python-bidi`, new packages awaiting the owner). In the copied functions: two no-op lines dropped (unused `Ubot` in `classify`, `d['door'] -= 0` in `counts`), Hebrew comments / docstrings put in English; maths unchanged. `elevation_json` (ours) feeds `analyse` only fronts with 4 sides and turns its result into plain JSON (relative boxes, no mm). |
| `agent/agent.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/agent.py` (the agent used by `Ruler/tests/run_t7_agent_maps.py` via `Ruler/engine/ai_provider.py` `YuvalAgentProvider`, T7) | `c6ff16f475ce089a1d2afa168a79c098dfcfd2509baa5d154a10e5e88671e72b` | 2026-12-14 (T-011): `import tools` / `from tools import …` made package-relative (`from . import tools`); `main()` and the `__main__` block removed (they need his `geom.load` + `render.py`, not copied; the server calls `run_agent` through `cloud/ai_provider.py`). `SYSTEM`, `TOOLS`, `PRICES`, `run_agent`, `light_from_box`, `prepare` unchanged. Copy SHA-256 `7051c76b…05fa902`. |
| `agent/autosnap.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/autosnap.py` | `fd127be1d599a485b3954b7cb1d998848e91bedc98b94719d9bb8cb92f1841d7` | none (byte for byte, 2026-12-14) |
| `agent/colorlib.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/colorlib.py` | `b2a451d4738b8d4e417a7eb8f5d764fd242aea056800b5524feb6a37c529e466` | 2026-12-14: `LIB` and the Formex-scrape path read from `_assets.root()` instead of the file's folder (assets not in git). Customer / lead names in comments replaced by `kitchen-H/B/E/N` (`מטבח-H/B/E/N`) – privacy (review 2026-11-29 item 5); code unchanged. |
| `agent/colorx.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/colorx.py` | `2ce640a30217128bd8ec959d80f26c82524fabcbd96d8f912a7010b528dedd27` | none (copied 2026-12-14, byte for byte) |
| `agent/evaluate.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/evaluate.py` | `dc3ba2e03ca968971d4dbb0d6f18b92eb5b337ce38a2c71d1f3366b88c9a375f` | 2026-12-14 (T-011): `from tools import quads` → `from .tools import quads` (only `iou` is used, by `tools.validate`). Copy SHA-256 `6dc6cb53…ddcb`. 2026-12-15 (merge of T-010 into api-v1): the package-relative imports fall back to plain-name imports (`try: from .x … except ImportError: from x …`), because the renderer loads `agent/` by plain name (`export_web` does `import tools`); the same file serves both. |
| `agent/geom.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/geom.py` | `84793d059355e7a71d1a977746fd1372183c45364a7625574944129446e393ab` | 2026-12-14: Customer / lead names in comments replaced by `kitchen-H/B/E/N` (`מטבח-H/B/E/N`) – privacy (review 2026-11-29 item 5); code unchanged. |
| `agent/handle_plan.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/handle_plan.py` | `521f60ca98eaa64e1cf5ae6158fc9127434acb991b6e4636e42efef8265abfc1` | 2026-12-14: Customer / lead names in comments replaced by `kitchen-H/B/E/N` (`מטבח-H/B/E/N`) – privacy (review 2026-11-29 item 5); code unchanged. |
| `agent/knob26.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/knob26.py` | `daeef63119fb72d70139e4f29a8f3d8b7dcd33a5e1f5d8275695d6dc256887ab` | none (copied 2026-12-14, byte for byte) |
| `agent/magazine.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/magazine.py` | `a0296f3dd6ebc7a924d306dad2b2b7031de850035f8b4a186fe54c5d964005d3` | none (copied 2026-12-14, byte for byte) |
| `agent/magazine_fast.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/magazine_fast.py` | `ae3a064e53f59a2ecabcda19c20a76848dd97ca11dfb6cdd6e471a97445db7d0` | none (copied 2026-12-14, byte for byte) |
| `agent/magazine_live.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/magazine_live.py` | `59deee117b4c93e8ad742aaac4702a4add4acc2bb25aa58d6989b1d3bbf65aa1` | 2026-12-14: `MAT_DIR` = `_assets.root()/materials` instead of the file's folder. Customer / lead names in comments replaced by `kitchen-H/B/E/N` (`מטבח-H/B/E/N`) – privacy (review 2026-11-29 item 5); code unchanged. |
| `agent/photo_base.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/photo_base.py` | `1f3fddf98fa3d9d8fb25f9e59377f0e84683d87c0e70db7b970451dcae7c88c7` | 2026-12-14: Customer / lead names in comments replaced by `kitchen-H/B/E/N` (`מטבח-H/B/E/N`) – privacy (review 2026-11-29 item 5); code unchanged. |
| `agent/real_look.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/real_look.py` | `ab359c9f9bb43fe8b6d684d3afd9c9c0f4bc57848adcdc62e45b4f22ec3cd159` | copied 2026-12-14 byte for byte. 2026-12-16 (T-010 follow-up, D-137 "light must make sense", hp03): in `light_field` a front whose old face is > 0.5 ln off its run ("odd") takes its neighbours' light only where they reach (`d2 > 0.01`); past that line Yuval's code put ONE constant (the run's median), a hard straight step across the front that the photo does not have (hp03 F1 above the fridge: 178 vs 193 luma light, 60 vs 65 green; photo smooth there). Now (`RULER_ODD_CONTINUOUS = True`, new helper `_odd_fill`, marked `RULER-APP`) the part past the line takes the value of the nearest reached pixel of the same front; a front not reached at all keeps the run's median as before. Why it showed only in our renders: with Yuval's exposure lift (off in ours, D-115) F1 is < 0.5 ln off its run and not "odd". `False` = Yuval's behaviour. |
| `agent/render.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/render.py` | `397b87dc22fa93df9ff0db3326e1651e63b3963a6a1c00985698f21e79d33a0d` | 2026-12-14: `_material_root()` = `_assets.root()/materials` instead of the file's folder. Customer / lead names in comments replaced by `kitchen-H/B/E/N` (`מטבח-H/B/E/N`) – privacy (review 2026-11-29 item 5); code unchanged. 2026-12-15 (T-010 fix4, owner "Yes. Build it" after review set c): `_edge_profile` draws **no line on a front's outer sides** and **no top-edge highlight** (switches `RULER_EDGE_OUTER_LINE = False`, `RULER_EDGE_HIGHLIGHT = False`, marked `RULER-APP`; Yuval's behaviour = both `True`). Why: the outer sides were darkened to ×0.71 (`0.5 × (1 + edge_gap)`) over ~2 px and the top got a light row ~2.4 px in; on the bench this drew a darker band 1–2 px inside every outer front edge that is not in the photo, and (sh08) a 1-px light streak along the photo's bright bevel; our edge fill only replaces pixels ≥ 25 luma darker than the paint, so the band survived. Joints between fronts (shared sides) keep Yuval's dark line unchanged. |
| `agent/tools.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/tools.py` | `53d519c90bf87fd8c7816803c873058ac196bc12627b517f3a5206e5a9b83604` | 2026-12-14 (T-011): `from geom import fill, intersect` → `from engine.quads import intersect` (`fill` was unused; `engine.quads.intersect` is the same maths, see `server/engine/SOURCES.md`; his 1950-line `geom.py` not copied); `from autosnap …` / `from evaluate …` made package-relative. Behaviour unchanged. Copy SHA-256 `1f3326d3…3d696a`. 2026-12-15 (merge of T-010 into api-v1): the package-relative imports fall back to plain-name imports (`try: from .x … except ImportError: from x …`), because the renderer loads `agent/` by plain name (`export_web` does `import tools`); the same file serves both. |
| `agent/switches.json` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/switches.json` | `61210794d73110a7ece7bd68a72ecbb04424c7136018b9b41e9a4849ce9a3263` | none (copied 2026-12-14, byte for byte) |
| `agent/handles.json` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/handles.json` | `d35fd247c0ea1b01392b1fdbdfdba7df29a43075805abb54cc6c2ef094c91f6b` | none (copied 2026-12-14, byte for byte) |
| `agent/export_web.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/export_web.py` (our Ruler copy: Yuval's original md5 `3da1577b5b9ebf5187ffc898d6c2cdcd` = `export_web.py.orig`, SHA-256 `34620dcdf5b42d9d8a879188216b758610e3a59255c0fb89e35232d2d590b6b7`, plus Ruler patches 1–3 of 2026-11-29, listed in `Ruler/vendor_patches/yuval_08/CHANGES.md`) | `5d49b85226e4c224687d78d6e825a243124cebaa5834574501a6bf7ba4101753` | 2026-12-14: **render part only.** Kept source lines 57–2057 (`render_job` and every helper it uses) and the RULER PATCHES section (3030–3144); removed the module docstring (web-page / price notes incl. a fixed price line) and everything from `run_jobs` on (web export, `prices_for`, price / message lines, client messages, manifests, renew, `run_all`, `main`): no price data or customer-message text in the repo. Our changes, marked `RULER-APP`: (1) `RULER_EXPOSE = False` → exposure `E = 1.0` (Yuval's `expose()` lifts every pixel of the photo, which the 0.00 % exterior-bleed rule refuses; the fronts are now coloured under the photo's own light – look needs the owner's review); (2) `render_job` also returns `after_raw` (the final array before JPEG) and `paint_mask` (`m_out`: fronts ∪ named extra areas, grown 3 px, minus `keep` elements – D-47) so the server runs `assert_no_bleed` before encoding. (3) 2026-12-14 (D-115, owner: paint one pixel out rather than leave a rim in): in Ruler patch 2 `_ruler_finish` the dark-edge fill inside a front is the front's local paint colour (was `cv2.inpaint` TELEA, which pulled the wall / old colour in and left a light rim), reaches 3 px in (`RULER_EDGE_IN_EXTRA = 1`; was 2 px), and a dark pixel in the ring 1 px outside the front gets the paint too (was: the photo; further out still the photo). Customer / lead names in comments replaced by `kitchen-H/B/E/N` (`מטבח-H/B/E/N`) – privacy (review 2026-11-29 item 5); code unchanged. |
| `agent/_assets.py` | ours (new) | – | 2026-12-14: asset folder = `RENDER_ASSETS_DIR`, else (development) the nearest `Ruler/output/yuval_08/A1-A2-מנוע/agent` above the repo. |
| `server/cloud/elevation_pdf.py` (not in this folder) | `draw_wall`, `wall_extent`, `qty_table`, `header`, `page_drawing` and the `TXT` wording from `…/שרטוט-2/code/draw.py` | `7e46fe0a3effd90499285ec92d913767d9479d258ea51ecb4fcb1d9ee0c8628a` | 2026-12-14 (T-012): drawing maths unchanged. Changed: fonts from `ELEVATION_FONT_PATH` (Helvetica for English when unset, Hebrew refused) instead of the fixed DejaVu path; wording moved to `cloud/messages/pdf/{he,en}.json` (only the keys used; wall names up to 6); every string drawn through one helper that records it (tests); partial / virtual / tambour / appliance branches in `draw_wall` dropped (our `analyse` never sets them); Hebrew header text placed left of the logo box with right alignment; page 2 (numbered photo) not built, so "Page 1/1"; date passed in (user's time zone) instead of today; new mm version: W×H per front, segment and total widths on the dimension lines, rounded to 5 mm, only with a scale; 2026-12-15 (T-012 QA): mm only on walls scaled from the typed front or a front linked to it by `size_like` (others: a note, no mm), user title stripped of sizes, a time check per front; 2026-12-15 (D-121): default font = bundled Noto Sans Hebrew Regular + Bold (`server/fonts/NotoSansHebrew/`, OFL) instead of none, still overridable by `ELEVATION_FONT_PATH`. |

## Our steps around the copy (not in a vendored file, listed so the render's look stays traceable)
- 2026-12-15 (T-010 fix4): `server/cloud/providers.py` `soften_edges` – on a front's **outer** edge the last pixel
  (centre more than 0.5 px and at most 1 px past the map line) becomes paint × c + photo × (1 − c), c = the pixel's
  coverage by the paint area (the front grown 1 px, D-115), i.e. `clip(1.5 − d, 0, 1)`. Why: our edges were 0.1–0.5 px
  soft (20–80 % width) against the photo's 0.5–0.75 px. Only pixels inside the paint mask change and only toward the
  photo (the mask never grows, bleed stays 0.00 %); joints between fronts / named areas (gaps < 7 px) are untouched.
- 2026-12-15 (T-010 fix5, owner "Yes" after review set d, D-128): `server/cloud/providers.py` `lift_light_edges` –
  on **light** paint, a pixel within 3 px inside a front's map line (up to 0.5 px past it) that is darker than the
  local paint is pulled toward the local paint colour: w = gate × min(ramp(paint − L), ramp(outside − L)) × 0.9, gate
  0 at paint luma ≤ 110 → 1 at ≥ 160 (dark paint: no change), ramp 0 at 4 → 1 at 24 luma darker. Paint = mean of the
  render 4–9 px inside; outside = mean of the photo 1.5–5 px past the line, outside the mask. Why: dark leftovers of
  the old colour along edges and under a strip show on light paint (Yuval's shrink-and-enlarge blur hides them).
  A pixel no darker than what lies beyond the edge (a joint gap, a shadow) stays; only mask pixels change, nothing
  paints outward, bleed stays 0.00 %.
- 2026-12-15 (T-010 fix5, hp15): `server/cloud/providers.py` `standing_occluders` – inside an occluder that stands
  in front of the cabinets (< 70 % of it on any one front, the rule of `render._tighten_occluders`) the output is
  the photo and the pixels leave the paint mask. Why: the engine never paints there, but Yuval's joint lines
  (`_edge_profile`) and Ruler patch 3 (`_ruler_shade_lines`) drew the drawers' joint lines across the person.
  Occluders hanging on one front (towel, traced handle) are left to the engine.
- 2026-12-16 (T-010 follow-up, speed, D-137): `standing_occluders` draws each occluder only inside its own box and
  each front only inside the occluder∩front box (was one full-size mask per occluder and per occluder-front pair);
  one `signed_dist_polys` per render (reach `EDGE_SD_REACH` = 9 px) is shared by `edge_limit`, `lift_light_edges` and
  `soften_edges` (was three). Same pixels: tested against the old code, and the 6 bench kitchens × 2 colours render
  `array_equal` (image and mask) to api-v1.
- 2026-12-16 (T-010 `t010-strip`, owner-eye review f, hp10 rule C4): `server/cloud/providers.py` `strip_edges` –
  where a front borders a narrow unpainted strip (a gap < 7 px between painted areas, so `soften_edges` skips it)
  that the photo shows at least 40 luma lighter than the old front and at least 3 px wide (a lit joint gap, ~1–2 px,
  is not a strip: hp03 / hp04 joints keep the engine's lines), the mask pixels from 4 px inside the map line to
  1 px past it are re-mixed by the photo's own coverage: c = clip((S − photo) / (S − D), 0, 1), new = photo +
  c × (P − D) (S = strip photo, lighter half of the gap pixels ≥ 1 px from every line; D = old front 3–7 px in;
  P = rendered paint 4–9 px in; 15 px boxes), weight max(1 − c, depth ramp 1 at 2.5 px in → 0 at 4 px in). Why: the
  engine fills a quad at pixel centres, so along a long, slightly slanted line (hp10: slope 0.012–0.014) its paint
  ends in 1 px stair steps every ~70–85 px; with the map line up to 1–2 px off the real edge that left old-colour
  rows that start and stop at each step and painted over the strip's own rows, and the engine's joint shading drew
  a dark band along the strip that the photo does not show (D-137). Dark joint gaps (strip darker than the front)
  and strips the photo cannot tell apart keep the engine's output. Only mask pixels change (bleed 0.00 %), nothing
  past 1 px out (D-115), a darker spot in the photo stays darker by the same amount (no brightening).
- 2026-12-17 (T-010 `t010-move2`, owner-eye review h, hp10 spots a / b green, a light): `strip_edges` also (1) on the
  front sides that run along such a strip (`_strip_sides`: strip-edge pixels along ≥ half the side), lifts the
  engine's soft dark band beside the strip (x0.73–0.83 luma 3–15 px in, against rows 16–20 px in; the photo there is
  x0.89–1.02) to the photo's own light (`_strip_relight`: per 1 px row, gain = (photo row / photo ref) ÷ (render row /
  render ref), local means over 21 px along the side, photo rows ±3 for the wood grain; target capped at the photo's
  reference level; lift only, ≤ ×1.5; full to 12 px, none at 16 px); and (2) within 3 px of a front's other sides
  (joints), re-mixes a pixel darker than the old front as paint × (photo / D) instead of photo + (P − D), so a joint
  gap that runs into the strip stays dark (it showed grey). Only mask pixels; nothing past 1 px out (D-115); never
  darker than the engine; hp03 / hp04 identical to api-v1.

## Yuval's renderer (T-010, D-105, 2026-12-14)
Source: `Ruler/output/yuval_08/A1-A2-מנוע/agent/` (our local, git-ignored copy of delivery 08; never modified).
Copied: the modules a render imports (checked by running `render_job` on the synthetic kitchen and listing the loaded
modules) plus `knob26.py` (shaker knob) and `evaluate.py` (lazy import of `tools`), and the two settings files.
Not copied: `agent.py`, `accept.py`, `bench.py`, `accuracy.py`, `calibrate_sample.py`, `process_inbox.py`
(map agent / bench / tools, not used by a render), `export_calc.py` (prices), `render_v5_backup.py` (only for maps
with `config.calib` v4 / v5, which the app never writes), `web_options.json` (prices / page settings; `render_job`
uses its built-in defaults), `auto/` (Yuval's automatic engine, keys, mail), `*.bat`, `*.orig`, `__pycache__/`,
`README-הוראות.md`. `hybrid.py` was never delivered; its path in `export_web.py` is off (`HYBRID` false) and cannot run.
**Assets** `colors/` (shade library + Formex web scrape) and `materials/` (textures) are never in git (`.gitignore`);
they are read from `RENDER_ASSETS_DIR`. Production: they will come from Supabase Storage (not built); until then
`RENDER_ENGINE=yuval` in production refuses to start without `RENDER_ASSETS_DIR`. A hex colour needs no assets.
Price check 2026-12-14: every copied file grepped for `price|מחיר|cost|₪|quote|הצעת|שקל`; hits are only the map field
`price: false` (= front not in the work), a code comment about run time ("cost"), and a docstring naming a field
("needed for the price"), no figures; the price parts of `export_web.py` were removed (above).
