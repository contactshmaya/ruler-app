# CI on GitHub Actions (CTO D-302 point 5)

Workflow: `.github/workflows/ci.yml`. Runs on pull requests to `main`, pushes to `main` or to any `ci/**`
branch, and by hand (workflow_dispatch), on `ubuntu-24.04`, four jobs:

| Job | Runs | Notes |
|---|---|---|
| privacy | `node scripts/privacy-check.mjs` | the files git tracks (key patterns, photos, price lists) |
| server | `python -m unittest discover -s tests -v` in `server/` | Python 3.13.1 (the Dockerfile's), `pip install --no-deps -r requirements.lock.txt` |
| web | `npm run check` in `web/` | Node 24.21.0, `npm ci` from `web/package-lock.json` |
| e2e | `npm run e2e` in `web/` | Playwright headless Chromium, the local engine with fake login / map / render, synthetic kitchen, $0 |

Testing a stack before main: send the stack's head commit to a new `ci/` branch on the remote (for example
`ci/stack-1`); the four jobs run on it, and the stack goes to `main` once they are green. Sending the same `ci/` name
again cancels the older run (concurrency group per branch).

Rules kept: no `secrets.*`, no keys or settings set in the workflow, no photos (only `server/make_synthetic.py`
images, made during the run), recorded / fake ($0) answers only, actions pinned to full commit SHAs, packages only
from the lockfiles. The Playwright step downloads the Chromium build that the locked `@playwright/test` (1.65.1)
expects; that is a browser binary, not a new package. No screenshots, traces or other artifacts are uploaded.

Status: prepared only, not yet run on GitHub. The suites have so far run on Windows; the first Linux run may show
Windows-only assumptions in a test (paths, line endings, fonts). Fix those in the test, never by loosening it.

## What cannot run on GitHub, and why

| Test / check | Why not on GitHub | Where it runs instead |
|---|---|---|
| Real paid AI calls (map agent, renders through a provider) | need a key and money (spend guard, D-93); CI has no secrets by rule | owner-approved paid runs, locally through the provider + spend guard |
| The real render engine with the render assets (`/data/render-assets`, filled from the bucket) | the assets live in the private bucket and need its key | the engine tests use `RENDER_ENGINE=fake`; real renders on the dev machine / Railway |
| Live Supabase checks (RLS cross-user against the real project, migrations on production) | need the project's keys; production changes need the owner (C3 / C4) | CI runs the fake Supabase + fake RLS tests (`server/tests/fake_supabase*.py`); live checks by hand |
| Owner photos, Dropbox originals, Ruler `refs/` / benches on real kitchens | never in this repo (CLAUDE §1, §3) | locally, outside the repo |
| e2e owner's-eye shot tests (`scale.e2e.ts`, `zoom.e2e.ts` "shots" tests) | they need `RULER_E2E_SHOTS` (a local folder for review pictures); they skip cleanly when it is not set | locally, when shots are asked for |
| Real device checks (iPhone / iPad Safari, Android tablet Chrome, CLAUDE §7) | need the real devices; CI has desktop Chromium only | each milestone, by hand |
| Deploy checks (Railway engine, Vercel app, `check:prodbundle` with the live login settings) | need the hosts and their settings, set by the owner | the hosts' own builds |
| The git pre-commit hook | a local hook in `.git/hooks/`; CI runs the same privacy check as its own job | each local commit |
| `npm run smoke` | not asked for in D-302 point 5 (it would run like e2e, $0, no key); can be added as a fifth job | locally |
