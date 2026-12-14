# Dependency request – cloud engine API (2026-12-14)

Rule B7 / app-CLAUDE §8. Owner approved the list in the engine-API handover (§5) on 2026-12-14 ("approve the
packages", D-95). Cut-off for "≥ 30 days old": published before 2026-11-14; each version is the newest stable release
before that date. Sub-dependencies are pinned in `server/requirements.lock.txt`; the ones whose newest release was too
new were pinned back to the newest before the cut-off (certifi, charset-normalizer, httpx2, httpcore2).

| Package | Version | Published | Publisher | Licence | Why |
|---|---|---|---|---|---|
| httpx | 0.28.1 | 2024-12-06 | Encode | BSD-3-Clause | Supabase REST / Storage / RPC calls from the engine; FastAPI test client |
| PyJWT[crypto] | 2.15.1 | 2026-09-28 | José Padilla (jpadilla) | MIT | verify Supabase login tokens signed with asymmetric keys (JWKS, ES256 / RS256) |
| cryptography | 50.0.2 | 2026-09-30 | Python Cryptographic Authority | Apache-2.0 OR BSD-3-Clause | needed by PyJWT[crypto] |
| anthropic | 2.8.0 | 2026-11-10 | Anthropic | Apache-2.0 | the real automatic map (agent) through `ai_provider.py` |
| pillow-heif | 1.8.1 | 2026-10-11 | Alexander Piskun | BSD-3-Clause | HEIC photos from iPhones (same version as Yuval) |
| reportlab | 5.1.0 | 2026-10-22 | ReportLab | BSD | elevation PDF (and probably the quote PDF) |
| tzdata | 2026.6 | 2026-10-28 | Python Software Foundation | Apache-2.0 | time-zone database (Windows development; Docker also has the OS one) |

Sub-dependencies new to the lock: cffi 2.1.1 (MIT-0), pycparser 3.12 (BSD), httpcore 1.0.9 (BSD), sniffio 1.3.1,
certifi 2026.10.23 (MPL-2.0), charset-normalizer 3.5.2 (MIT), docstring-parser 0.18.0 (MIT), jiter 0.19.0 (MIT),
httpx2 2.16.0 + httpcore2 2.16.0 (pydantic, BSD-3-Clause; anthropic 2.x uses them), truststore 0.10.5 (MIT).

## Not installed – held for the owner
| Package | Why held |
|---|---|
| python-bidi 0.6.12 | **LGPL** licence, not permissive (app-CLAUDE §8 requires permissive), even though it was on the approved list. Only needed for Hebrew in the elevation PDF (Yuval's `draw.py`). Options: (a) owner accepts LGPL for this one server-side library (used unmodified, as a separate package); (b) do the right-to-left reordering ourselves for the short labels the PDF prints; (c) render Hebrew text through Pillow (already installed; needs the raqm layout library in the image). **Decided 2026-12-14 (D-103): (a), LGPL accepted; installed and pinned. Before any sale or handover, see `docs/licences.md`.** |
| supabase (supabase-py) | not needed: httpx alone covers REST, Storage and RPC |
