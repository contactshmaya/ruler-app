# ruler-app – Ruler pilot app (clean history)

Rules: `CLAUDE.md` (binding). Architecture: `product-governance/design/2026-11-28_architecture.md`.

## Map editor v1 (local dev mode, this PC only)
First use: the owner reviews and corrects the 12 bench maps and gets "how far off" numbers per correction.

Start: `.\start-editor.ps1` (or `-Synthetic` for a generated fake kitchen). Opens http://127.0.0.1:5173.
Map review (T-111, D-230): double-click `start-review.cmd` (= `.\start-editor.ps1 -Review`). It makes
`data\review-batch-1\set.json` on first use (`server/scripts/make_review_set.py`, preset own-kitchen: the engine's
8 T7 drafts of the owner's own kitchen, D-164, read in place; web-kitchens photos are on hold, D-269), opens that folder and the page http://127.0.0.1:5173/?review=1: one draft at a time, Map right /
Wrong (optional tap for where) / Fix. Answers go into `data\review-batch-1\edits\<k>\agent.log.jsonl` (op `review`,
with the draft's sha256); a fix is the edit copy `edits\<k>\agent.json`. The photos and drafts are never written.
- Choose a kitchen, then Hand map / Agent map / Best map. Each map has its own edited copy; reopening loads it.
- Drag a line roughly; the photo snap (engine `line_fit`, ± snap range) places it. "Move whole row" moves every line
  in line with it. Grab near a line end (outer 10 %) to tilt it instead of shifting it.
- Tap a front: set Door / Drawer / Panel / Glass, split ⇆ / ⇅, delete. Join: select a front, Join, tap its neighbour.
  Add front: drag a box. Undo / Redo (also Ctrl+Z / Ctrl+Y). Zoom: wheel or pinch; pan: drag empty space.
- Colour preview: flat neutral colour on painted fronts (glass and other parts keep the photo). Full render: later.
- Every change is saved at once to `data/edits/<kitchen>/<map>.json` and logged with a timestamp, the time since the
  previous change and how far each line moved (px) in `data/edits/<kitchen>/<map>.log.jsonl`. `data/` is git-ignored.

Photos are read in place from the Ruler repo's photo folder and are never copied, committed or sent anywhere.

## Cloud engine API v1 (branch `api-v1`, not deployed)
Separate server from the local editor: `server/cloud_app.py` (FastAPI, `server/cloud/`). Endpoints, setup and the
Railway variable names: `product-governance/handover/2026-12-13_engine-api-v1.md`. OpenAPI file: `server/openapi/v1.json`
(after any API change: `cd server; .\.venv\Scripts\python scripts\export_openapi.py`; a test fails if it is stale).
Local run (fake login, fake map, fake render, UTC; tokens are `fake:<uuid>`):
`cd server; $env:RULER_ENV="development"; $env:APP_TZ="UTC"; $env:DEFAULT_USER_TZ="UTC"; $env:AUTO_MAP_PROVIDER="fake"; $env:RENDER_ENGINE="fake"; .\.venv\Scripts\python -m uvicorn cloud_app:app --port 8790`
`RULER_ENV` has no default (T-027): missing, empty or unknown refuses to start; the fake login (`AUTH_MODE=fake`, the
default) starts only with `RULER_ENV=development` or `test` and never with a `*_MODE=supabase` adapter.
Docker (repo root): `docker build -f server/Dockerfile -t ruler-engine .` – Railway service settings live in the Railway dashboard: 1 replica; healthcheck `/api/v1/health`; restart On Failure; Dockerfile via the `RAILWAY_DOCKERFILE_PATH` variable (no config file in the repo; `server/railway.json` was never read and is gone).
Supabase: migrations in `supabase/migrations/` (owner applies; production needs the owner's tap, C3); SQL for the DEV
project only (never production) sits in `supabase/dev-only/` (see its README); after applying,
`server/scripts/rls_check.py` checks from the browser side that no user reaches another user's rows or files.

## Cloud app shell (/app, T-013)
Local work, $0, fake login: start the cloud engine on port 8766 with `RULER_ENV=development` and `AUTH_MODE=fake` (+ `AUTO_MAP_PROVIDER=fake`,
`RENDER_ENGINE=fake`, `MAX_PHOTOS_PER_PROJECT=8` for D-98), then `cd web; npx vite` and open `http://127.0.0.1:5173/app`
(`/cloud` is proxied to the engine; `RULER_CLOUD_PORT` changes the port). Any email and any 6 digits log in.
Real login: build with `AUTH_MODE=supabase` and `VITE_SUPABASE_URL` / `VITE_SUPABASE_ANON_KEY` (owner sets them; not
before Supabase is live, D-105). A production build (`npm run build`) never ships the fake login: without `AUTH_MODE` it
uses the real login and fails if the two settings are missing; `AUTH_MODE=fake` is refused. Local build with the test
login: `npm run build:local`. `ENGINE_ROOT` sets the engine path the browser uses (default `/cloud/api/v1`).
Smoke run against a real local engine: `cd web; $env:RULER_PYTHON="<server venv python>"; npm run smoke`.
Packages: `npm ci` in `web/` (lockfile versions). Every build / test / smoke script first runs `npm run check:deps`,
which fails if a locked package is missing from `web/node_modules`, has another version, or a direct dependency resolves
from a parent folder's `node_modules` (T-027).

## Layout
- `web/` Vite + React + TypeScript. `src/core/` pure TS (geometry, rows, drag, ops, view maths, store, API client;
  compiles without DOM types), `src/adapters/` browser APIs, `src/ui/` screens + canvas (drawing only).
  Strings: `web/messages/{he,en}.json` (Hebrew default).
- `server/` local FastAPI engine server bound to 127.0.0.1. Engine copies + sources: `server/engine/SOURCES.md`.
- `schema/map.schema.json` the one map schema (Zod in `core/schema.ts` mirrors it, a test keeps them in step).

## Checks
- Web: `cd web; npm run check` (native-tag check, core no-DOM compile, full type check, unit tests).
- Build: `npm run build` (production: real login only; also scans the bundle for key patterns); `npm run build:local`
  for a local build with the test login.
- Smoke: `npm run smoke` (app shell core against a local fake cloud engine, synthetic kitchen).
- Server: `cd server; .\.venv\Scripts\python -m unittest discover -s tests -v`
- Before each commit: `node scripts/privacy-check.mjs` (also run by the git pre-commit hook in `.git/hooks/`).

## Dependencies
Owner-approved list (D-54): `docs/dependency-request-2026-12-03.md`. Exact pins; lockfiles `web/package-lock.json`,
`server/requirements.lock.txt`. New packages need the owner's OK (CLAUDE.md §8).
