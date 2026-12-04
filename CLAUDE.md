# CLAUDE.md – ruler-app (pilot web app) – APPROVED 2026-11-29

Copy into the root of the new clean repo (`C:\DIR\AIDIR\ruler-app`) once approved. Binding for every change.
Architecture: `product-governance/design/2026-11-28_architecture.md`.
Rev 2 (2026-11-29): owner's ForClaude spec folded in (`2026-11-29_ForClaude-review.md`): §2, §5, §6, §6a, §7, §10.
Rev 3 (2026-11-30): native end state + billing (`2026-11-30_project-plan-docs-review.md`): §5, §6a, §6b, §7, §10.

## 0. Inherited from Ruler (`Ruler/CLAUDE.md`), unchanged
- **Strict stopping rule:** never relax a threshold, assertion, tolerance or test to make something pass. On failure:
  stop, report with numbers, propose options, wait for the owner.
- **0.00 % exterior bleed** on every render (`assert_no_bleed`) and the on-screen visibility rule; the engine copy here
  must keep both, and the server must refuse to return a render that fails the bleed assert.
- Kitchens only. Rule packs, not `if vertical == …`. All AI calls through `ai_provider.py`, each through the spend guard.
- PASS on visual quality = metrics + the owner's review, never Claude's look alone.
- Yuval's originals (Dropbox) are never touched. **Our copies are ours to change** (owner, 2026-11-29: no approval from
  Yuval needed): they live under `server/vendor/yuval/`, `SOURCES.md` keeps each file's source path and original
  hash, and every change we make to a copy is listed there (what and why), so his original stays traceable.

## 1. Repo hygiene (clean history)
- This repo must never contain customer photos, `images/`, `refs/`, `output/`, Yuval's cost sheet or any price list.
- `.gitignore` excludes `.env*`, `*.jpg *.jpeg *.png *.heic *.webp` (except `web/public/` icons and
  `tests/fixtures/synthetic/`, which hold **generated** images only), `output/`, `node_modules/`, `venv/`.
- Before each commit: `git ls-files` + `git check-ignore` privacy check; a pre-commit secret scan.
- Branches only; `main` changes by merge after tests pass and the owner taps (rule B9). Push only to the one remote the
  owner added (`allowed_git_remotes`). Never add a remote.

## 2. Secrets
- Never print, log, read or commit keys; never open `.env` files. Error messages name the variable, never its value.
- **No secret in `web/`, ever.** Only `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` may appear there
  (every `VITE_` variable ends up in the public files, so nothing else may carry that prefix).
  A build check scans the built bundle for key patterns and fails the build.
- Railway / Vercel variables are set by the owner only.

## 3. Customer data
- Photos live only in the private Supabase buckets (`photos/`, `training/`). No public bucket, no public URLs; signed
  URLs ≤ 10 min.
- EXIF / GPS removed by re-encoding on the server before storage.
- A photo enters the training library **only** with the training-consent flag; withdrawing consent or deleting a job
  deletes the training copy. The training library holds no user, job or address fields.
- Logs, error messages, analytics: ids and timings only. No image bytes, no signed URLs, no names or addresses.
- Tests and previews use synthetic or owner-approved test photos only.

## 4. Database
- Every table: RLS on, policies written in the same migration as the table. Spend / limits tables: no client policy.
- The **cross-user test** (user A tries to read / write user B's rows, files and signed URLs) runs on every push and
  must fail to access anything. A new table is not done until it is in that test.
- Migrations are files in `supabase/migrations/`; applying to production needs the owner's tap (rule C3). No
  destructive SQL on production (rule C4).

## 5. Money
- Every paid call: `reserve` → call → `settle` (server spend guard). Fail closed. Budget "no" → HTTP 429 with a reason
  code → the UI shows that reason's text from the i18n files (§6). Never retry a paid call in a loop.
- Paid work runs as a background job with a client `request_id`; the engine and `reserve` treat a repeated id as the
  same job, so a double tap or retry is charged once.
- Paid calls in development or tests need the owner's go-ahead for that run; tests use recorded ($0) responses.
- Payments: only the server decides who has paid (signed provider webhook → engine → `subscriptions` table, no client
  write policy). Screens read the plan from `core/` state, never from a payment provider. Provider sandbox only in
  development; live payment keys are set by the owner.

## 6. Web app
- Hebrew is the default language (Israel is the first pilot), English second.
- Every refusal or outage tells the user the exact reason, when it ends, and what still works – never a bare "try
  again later" (architecture §4).
- Every user-facing string comes from `web/messages/{he,en}.json`; a test fails on a missing key. Layout uses logical CSS
  properties (`ms-`, `me-`, `start`, `end`) so Hebrew RTL works; each screen is checked in both languages.
- Tablet first (1366 × 1024 landscape and 1024 × 1366 portrait), usable on a 390 pt phone.
- Map and quote figures are labelled **preview / estimate**; no screen claims measurement accuracy.
- Feedback button on every screen; feedback stored with screen id, never with a photo unless the user attaches one.
- Delete account and data in settings from day one (also deletes any training copy).

## 6a. Web structure and touch (owner's frontend spec, 2026-11-29)
- **Vite + React + TypeScript single-page app**, static files only: no server code in `web/`, no remote-loaded scripts.
- Three layers in `web/src/`:
  - `core/` (api clients, state, logic, types): **no React, DOM, `window`, `document`, `localStorage` or
    `navigator`**. It must compile with `lib: ["ES2022"]` and no DOM types (checked on every push).
  - `adapters/` (storage, camera/photo, file export/share, billing, navigation/links): every browser API lives here
    behind an interface.
  - `ui/` (screens, components, canvas): no quote formulas, no map or snapping maths, no direct `fetch`.
- Browser-only code in `adapters/` or `ui/` carries a `// @NATIVE_MIGRATION` comment (category, what it uses now, what
  replaces it in a native app). `web/src/NATIVE_MIGRATION_LOG.md` is **generated by a script** from these tags, never
  hand-edited; the check fails if a browser API is used outside `adapters/` or `ui/`, or a tag is missing.
- Map JSON is checked with Zod against the repo's single JSON Schema (the engine is tested against the same schema).
- Touch: Pointer Events only; `touch-action: none` on the editor canvas and `overscroll-behavior: none` on the page;
  zoom and pan inside the canvas, never the page; targets ≥ 44 pt; nothing behind `:hover`; `100dvh` and safe-area
  insets; `user-select: none` only on the editor and buttons.
- Minimum photo size (D-37): long side < 1600 px → ask for a bigger photo; allow "use it anyway" with a warning
  (possible visual mistakes, 1600 px+ recommended) and log the override on the job. No maximum: scale to ≤ 2016 px.
- Straight-on photos (D-43, TENTATIVE): the capture screen tells the carpenter to photograph each run of cabinets
  from the front, not from the side; angled photos are accepted but the app says the result will probably be less
  accurate. Message wording not yet set; may be relaxed if the engine improves on angled runs.
- Photos on the phone: only the reduced work image (upright, ≤ 2016 px, no EXIF) is ever decoded or drawn. Full
  originals (training consent only) are sent as files, never opened, one at a time in resumable chunks, after the map
  is done and paused while editing.
- Every touch-fix change is saved on the device at once (IndexedDB via the storage adapter) and synced. Device copies
  (work image + map only) are deleted once synced and at logout.

## 6b. Native-ready (end state = true native app, decided 2026-11-30)
- The web app is the first client, not the last. Every feature goes through the versioned engine API (`/api/v1`,
  OpenAPI file in the repo) or Supabase with RLS; nothing exists only inside a web screen.
- A new library goes into `core/` only if it runs unchanged in React Native; into `ui/` only if it has a native twin or
  is cheap to replace (note the twin in the dependency request). No web-only heavy libraries (fabric.js, konva, …).
- Canvas code is drawing only; all geometry (corners, hit tests, zoom maths) lives in `core/`.
- No wrapped-website store app (Apple rejects those; owner wants the native experience).
- Render / map quality tests belong to the engine (Python), not to browser tests.

## 7. Tests and checks
- Every push: Python unit tests (engine + API), web unit tests, i18n key check, bundle secret scan, RLS cross-user test,
  `core/` no-DOM compile check, map JSON Schema check on both sides, `@NATIVE_MIGRATION` tag check, OpenAPI file
  matches the engine.
- Every milestone: tested on a **real iPhone or iPad in Safari and a real Android tablet in Chrome**, not only in
  desktop browser emulation; the owner's review of those runs decides.
- Results come from real logs; never "should pass".

## 8. Dependencies
- New pip / npm package = owner tap (rule B7). Pinned versions and a lockfile; package older than 30 days, known
  publisher, permissive licence.

## 9. Versioning
- App releases are `A#` tags (A1, A2 …, decided 2026-11-29) after the owner's review; engine changes copied in from Ruler keep their `T#`.
  One `CHANGELOG.md` entry per release.

## 10. Working with agents
- Start a fresh session at every milestone; end each work block by updating the dated handover in
  `product-governance/handover/`, **your rows in `product-governance/STATUS.md`** (state, last done, next, blocker,
  date) and, for every owner decision, a new line in `product-governance/DECISIONS.md` (decided 2026-12-01).
- Every owner decision goes into a file (decisions doc / memory) at once, never only in chat.
- Exact major versions pinned in `package.json` / `requirements.txt`; don't mix library generations.
- Documents from the owner's offline work (ForClaude, Downloads) are input, **not binding** until decided in a session
  and written into these files.
- Known mistakes: `product-governance/design/pitfalls-registry.md` (living file, decided 2026-12-01). Check it before
  starting a feature; add an entry for every real problem or near-miss (template at its end).
- (Earlier rule, kept for the owner's own copy:) lessons can also go into the owner's pitfalls registry (Drive `ForClaude`) as new entries; the owner
  copies them there (the Drive folder is read-only for agents).
