# Our copies of Yuval's files (app-CLAUDE §0, D-19)

Originals are never touched. Each file here keeps its source path and the original's SHA-256; every change we make
to a copy is listed in its row (what and why).

| File here | Source (local copy of Yuval's delivery) | Source SHA-256 at copy | Changes in this copy |
|---|---|---|---|
| `elev.py` | `Ruler/output/yuval_package/07-לבקשת-שמעיה/שרטוט-2/code/elev.py` (שרטוט 2) | `6ae37428ec7f476534746ea422f99cfb03cea19f76165d3134810da9c5f0d397` | none (copied 2026-12-13, byte for byte) |
| `server/cloud/elevation.py` (not in this folder) | `analyse`, `classify`, `number`, `find_holes`, `counts`, `units`, `base_info` and `MAX_VIEW_DEG` from `…/שרטוט-2/code/draw.py` | `7e46fe0a3effd90499285ec92d913767d9479d258ea51ecb4fcb1d9ee0c8628a` | 2026-12-13: only the analysis part is copied; the PDF / drawing part is not (needs `reportlab` + `python-bidi`, new packages awaiting the owner). In the copied functions: two no-op lines dropped (unused `Ubot` in `classify`, `d['door'] -= 0` in `counts`), Hebrew comments / docstrings put in English; maths unchanged. `elevation_json` (ours) feeds `analyse` only fronts with 4 sides and turns its result into plain JSON (relative boxes, no mm). |
| `agent/autosnap.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/autosnap.py` | `fd127be1d599a485b3954b7cb1d998848e91bedc98b94719d9bb8cb92f1841d7` | none (copied 2026-12-14, byte for byte) |
| `agent/colorlib.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/colorlib.py` | `b2a451d4738b8d4e417a7eb8f5d764fd242aea056800b5524feb6a37c529e466` | 2026-12-14: `LIB` and the Formex-scrape path read from `_assets.root()` instead of the file's folder (assets not in git). Customer / lead names in comments replaced by `kitchen-H/B/E/N` (`מטבח-H/B/E/N`) – privacy (review 2026-11-29 item 5); code unchanged. |
| `agent/colorx.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/colorx.py` | `2ce640a30217128bd8ec959d80f26c82524fabcbd96d8f912a7010b528dedd27` | none (copied 2026-12-14, byte for byte) |
| `agent/evaluate.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/evaluate.py` | `dc3ba2e03ca968971d4dbb0d6f18b92eb5b337ce38a2c71d1f3366b88c9a375f` | none (copied 2026-12-14, byte for byte) |
| `agent/geom.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/geom.py` | `84793d059355e7a71d1a977746fd1372183c45364a7625574944129446e393ab` | 2026-12-14: Customer / lead names in comments replaced by `kitchen-H/B/E/N` (`מטבח-H/B/E/N`) – privacy (review 2026-11-29 item 5); code unchanged. |
| `agent/handle_plan.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/handle_plan.py` | `521f60ca98eaa64e1cf5ae6158fc9127434acb991b6e4636e42efef8265abfc1` | 2026-12-14: Customer / lead names in comments replaced by `kitchen-H/B/E/N` (`מטבח-H/B/E/N`) – privacy (review 2026-11-29 item 5); code unchanged. |
| `agent/knob26.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/knob26.py` | `daeef63119fb72d70139e4f29a8f3d8b7dcd33a5e1f5d8275695d6dc256887ab` | none (copied 2026-12-14, byte for byte) |
| `agent/magazine.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/magazine.py` | `a0296f3dd6ebc7a924d306dad2b2b7031de850035f8b4a186fe54c5d964005d3` | none (copied 2026-12-14, byte for byte) |
| `agent/magazine_fast.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/magazine_fast.py` | `ae3a064e53f59a2ecabcda19c20a76848dd97ca11dfb6cdd6e471a97445db7d0` | none (copied 2026-12-14, byte for byte) |
| `agent/magazine_live.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/magazine_live.py` | `59deee117b4c93e8ad742aaac4702a4add4acc2bb25aa58d6989b1d3bbf65aa1` | 2026-12-14: `MAT_DIR` = `_assets.root()/materials` instead of the file's folder. Customer / lead names in comments replaced by `kitchen-H/B/E/N` (`מטבח-H/B/E/N`) – privacy (review 2026-11-29 item 5); code unchanged. |
| `agent/photo_base.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/photo_base.py` | `1f3fddf98fa3d9d8fb25f9e59377f0e84683d87c0e70db7b970451dcae7c88c7` | 2026-12-14: Customer / lead names in comments replaced by `kitchen-H/B/E/N` (`מטבח-H/B/E/N`) – privacy (review 2026-11-29 item 5); code unchanged. |
| `agent/real_look.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/real_look.py` | `ab359c9f9bb43fe8b6d684d3afd9c9c0f4bc57848adcdc62e45b4f22ec3cd159` | none (copied 2026-12-14, byte for byte) |
| `agent/render.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/render.py` | `397b87dc22fa93df9ff0db3326e1651e63b3963a6a1c00985698f21e79d33a0d` | 2026-12-14: `_material_root()` = `_assets.root()/materials` instead of the file's folder. Customer / lead names in comments replaced by `kitchen-H/B/E/N` (`מטבח-H/B/E/N`) – privacy (review 2026-11-29 item 5); code unchanged. |
| `agent/tools.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/tools.py` | `53d519c90bf87fd8c7816803c873058ac196bc12627b517f3a5206e5a9b83604` | none (copied 2026-12-14, byte for byte) |
| `agent/switches.json` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/switches.json` | `61210794d73110a7ece7bd68a72ecbb04424c7136018b9b41e9a4849ce9a3263` | none (copied 2026-12-14, byte for byte) |
| `agent/handles.json` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/handles.json` | `d35fd247c0ea1b01392b1fdbdfdba7df29a43075805abb54cc6c2ef094c91f6b` | none (copied 2026-12-14, byte for byte) |
| `agent/export_web.py` | `Ruler/output/yuval_08/A1-A2-מנוע/agent/export_web.py` (our Ruler copy: Yuval's original md5 `3da1577b5b9ebf5187ffc898d6c2cdcd` = `export_web.py.orig`, SHA-256 `34620dcdf5b42d9d8a879188216b758610e3a59255c0fb89e35232d2d590b6b7`, plus Ruler patches 1–3 of 2026-11-29, listed in `Ruler/vendor_patches/yuval_08/CHANGES.md`) | `5d49b85226e4c224687d78d6e825a243124cebaa5834574501a6bf7ba4101753` | 2026-12-14: **render part only.** Kept source lines 57–2057 (`render_job` and every helper it uses) and the RULER PATCHES section (3030–3144); removed the module docstring (web-page / price notes incl. a fixed price line) and everything from `run_jobs` on (web export, `prices_for`, price / message lines, client messages, manifests, renew, `run_all`, `main`): no price data or customer-message text in the repo. Our changes, marked `RULER-APP`: (1) `RULER_EXPOSE = False` → exposure `E = 1.0` (Yuval's `expose()` lifts every pixel of the photo, which the 0.00 % exterior-bleed rule refuses; the fronts are now coloured under the photo's own light – look needs the owner's review); (2) `render_job` also returns `after_raw` (the final array before JPEG) and `paint_mask` (`m_out`: fronts ∪ named extra areas, grown 3 px, minus `keep` elements – D-47) so the server runs `assert_no_bleed` before encoding. Customer / lead names in comments replaced by `kitchen-H/B/E/N` (`מטבח-H/B/E/N`) – privacy (review 2026-11-29 item 5); code unchanged. |
| `agent/_assets.py` | ours (new) | – | 2026-12-14: asset folder = `RENDER_ASSETS_DIR`, else (development) the nearest `Ruler/output/yuval_08/A1-A2-מנוע/agent` above the repo. |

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
