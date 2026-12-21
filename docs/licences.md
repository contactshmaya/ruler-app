# Third-party licences – what to do before selling or handing over the code

**Rule (CLAUDE.md §8):** packages must have a permissive licence (MIT, BSD, Apache, …).
**One exception, approved by the owner (D-103, 2026-12-14): `python-bidi` (LGPL-3.0).**
It rearranges Hebrew text into display order for the elevation PDF.

## Today (no obligations in practice)
We run the engine on our own server, and nobody receives a copy of the code, so LGPL asks nothing of us. Keep it that way:
- Use python-bidi **unmodified**, installed from PyPI as a separate package. Never copy its code into ours.
- Server only. Never ship it in the web app or the native app.
- Keep it behind one function (`get_display`), so it can be swapped out without touching anything else.

## Before ANY sale, licence or handover of the code (e.g. Formex, D-92)
1. List every dependency with its licence. Run `pip-licenses` in `server/` and `npm ls` / `license-checker` in `web/`.
   Anything that is not permissive goes to the owner and a lawyer.
2. For python-bidi, a buyer or receiver of the code must get:
   - the LGPL-3.0 and GPL-3.0 licence texts, plus a notice that the product uses python-bidi under LGPL;
   - the library as a separate, replaceable package (it is: a pip dependency), with the version used;
   - its source, or a written offer of it, if we ever changed it (we don't: keep it unmodified).
3. Our own code stays ours. LGPL does not require releasing it, as long as the points above hold.
4. Optional, if the buyer wants no LGPL at all: replace python-bidi with our own reordering of the short PDF labels
   (about half a day of work; it sits behind one function).

## Exceptions list
| Package | Licence | Where | Approved | Notes |
|---|---|---|---|---|
| python-bidi 0.6.12 | LGPL-3.0 | server (elevation PDF) | D-103, 2026-12-14 | unmodified, separate package |

## Fonts for the elevation PDF (T-012) – Noto Sans Hebrew, bundled (D-121, 2026-12-15)
The owner chose Noto Sans Hebrew (D-121). Regular and Bold are in `server/fonts/NotoSansHebrew/` with the licence text
`OFL.txt`; the Docker image copies them with `server/`. `ELEVATION_FONT_PATH` / `ELEVATION_FONT_BOLD_PATH` default to
these files and can still point elsewhere (a custom regular font without a bold one draws bold with the regular one).

| File | SHA-256 |
|---|---|
| `NotoSansHebrew-Regular.ttf` | `671951828bd5c95db818e5bb12dcea2d0c0dda00311888522be061ee6835125e` |
| `NotoSansHebrew-Bold.ttf` | `96f88305d31a8432f0fe6648c853cb9ef77db8e52ada8948ed0c577037d45423` |
| `OFL.txt` | `9b9fe028b5ba74d231659a1bbaf0ed09b11e759d1ca6a070999e16d151616b47` |

- **Source:** the official Noto release `NotoSansHebrew-v3.001`,
  <https://github.com/notofonts/hebrew/releases/download/NotoSansHebrew-v3.001/NotoSansHebrew-v3.001.zip>
  (downloaded 2026-12-15), files `NotoSansHebrew/full/ttf/NotoSansHebrew-{Regular,Bold}.ttf` and `OFL.txt`, unmodified.
  The `full` build is used because it also holds Latin letters and digits (the `hinted` / `unhinted` builds are
  Hebrew-only, so English text and numbers would be missing).
- **Version:** 3.001. Copyright 2022 The Noto Project Authors.
- **Licence:** SIL Open Font License 1.1. Embedding in PDFs is allowed with no obligation on the PDF. Redistributing the
  font files (in the repo, the Docker image, or a code handover) needs `OFL.txt` next to them, and the files may not be
  sold on their own. If we ever change the font files, the changed font must not be called "Noto". We don't change them.
- Permissive, so it is not on the exceptions list.
- **Before a sale or handover:** keep `OFL.txt` beside the fonts and list this row with the dependencies.

## Web: Supabase browser library (T-013, approved D-138, 2026-12-16)
- `@supabase/supabase-js` **2.119.0**, exact pin, MIT, publisher Supabase (official). Published 2026-11-04 (42 days
  before install; the newer 2.119.1 / 2.120.x were under 30 days old). Pulls in its own packages at the same version
  (`@supabase/auth-js`, `postgrest-js`, `realtime-js`, `storage-js`, `functions-js` 2.119.0, all MIT),
  `@supabase/phoenix` 0.4.5 (MIT), `iceberg-js` 0.8.1 (MIT), `tslib` 2.8.1 (0BSD).
- Used only in `web/src/adapters/auth.ts` (email-code login), loaded only when the build asks for Supabase login; a
  test keeps it out of every other file. Native twin: the same library runs in React Native (with AsyncStorage).
- Permissive, so it is not on the exceptions list.
