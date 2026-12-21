# Dependency request – scaffold + map editor v1 (2026-12-03)

Rule B7 / app-CLAUDE §8: one list, owner approves once, then exactly this list is installed, pinned, with a lockfile.
Cut-off for "≥ 30 days old": published before 2026-11-03. Each version below is the newest stable release before
that date (newer releases exist for some; not taken). Sub-dependencies these pull in are pinned by the lockfiles
(`web/package-lock.json`, `server/requirements.lock.txt`), not chosen separately.

## Web (`web/`, npm) – runtime
| Package | Version | Published | Publisher | Licence | Layer | React Native twin |
|---|---|---|---|---|---|---|
| react | 19.1.10 | 2026-10-14 | Meta (react) | MIT | ui | React Native uses React itself |
| react-dom | 19.1.10 | 2026-10-14 | Meta (react) | MIT | ui (web only) | react-native (renderer) |
| zustand | 5.0.16 | 2026-10-22 | pmndrs | MIT | core state | same package works in RN |
| zod | 4.6.7 | 2026-10-12 | Colin McDonnell | MIT | core (map checks) | same package, pure TS |
| i18next | 26.7.1 | 2026-11-01 | i18next | MIT | core (strings) | same package |
| react-i18next | 17.1.11 | 2026-11-01 | i18next | MIT | ui | same package works in RN |
| lucide-react | 1.66.0 | 2026-10-31 | Lucide | ISC | ui icons | lucide-react-native |

## Web (`web/`, npm) – build and test only (not shipped to the browser)
| Package | Version | Published | Publisher | Licence |
|---|---|---|---|---|
| vite | 8.3.5 | 2026-10-21 | Vite team | MIT |
| @vitejs/plugin-react | 6.2.1 | 2026-11-02 | Vite team | MIT |
| typescript | 7.0.2 | 2026-07-08 | Microsoft | Apache-2.0 |
| tailwindcss | 4.3.4 | 2026-11-02 | Tailwind Labs | MIT (RN twin: NativeWind) |
| @tailwindcss/vite | 4.3.4 | 2026-11-02 | Tailwind Labs | MIT |
| vitest | 5.1.0 | 2026-11-02 | Vitest team | MIT |
| @types/react | 19.3.0 | 2026-09-09 | DefinitelyTyped | MIT |
| @types/react-dom | 19.3.0 | 2026-09-09 | DefinitelyTyped | MIT |

Left out for now (architecture stack, not needed for the local editor): TanStack Query, Supabase JS – requested
with login / upload.

## Local engine server (`server/`, pip, own venv `server/.venv`, Python 3.13.1)
| Package | Version | Published | Publisher | Licence | Note |
|---|---|---|---|---|---|
| fastapi | 0.162.0 | 2026-10-23 | Sebastián Ramírez (tiangolo) | MIT | brings pydantic, starlette, anyio |
| uvicorn | 0.54.0 | 2026-09-25 | Encode | BSD-3-Clause | local server, bound to 127.0.0.1 |
| numpy | 2.5.4 | – | NumPy | BSD-3-Clause | same pin as Ruler's venv |
| opencv-contrib-python-headless | 5.0.0.93 | – | OpenCV | Apache-2.0 | same pin as Ruler's venv |
| pillow | 13.0.0 | – | Pillow (python-pillow) | MIT-CMU (HPND) | same pin as Ruler (approved 2026-11-29) |
