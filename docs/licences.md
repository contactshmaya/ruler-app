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

## Fonts for the elevation PDF (T-012) – waiting for the owner
No font file is in the repo. The engine reads the font from `ELEVATION_FONT_PATH` (and optionally
`ELEVATION_FONT_BOLD_PATH`). Without it, the English PDF uses reportlab's built-in Helvetica (a standard PDF font, not
embedded, no licence question) and the Hebrew PDF is refused with `ELEVATION_FONT_MISSING`.

The dev PC (checked 2026-12-14) has no Hebrew font whose licence allows embedding and redistribution: the Windows fonts
(Arial, David, Miriam, Gisha, Tahoma, …) are licensed with Windows only, the Guttman and other Hebrew fonts carry no
licence, and the Alef MultiGndr file says "All rights reserved". So either option below needs a download, and the
owner decides:

| Option | Font | Licence | How it gets onto the server | Notes |
|---|---|---|---|---|
| 1 | DejaVu Sans + Bold (Hebrew included) | Bitstream Vera licence + public domain changes (permissive, embedding allowed) | Dockerfile: `apt-get install fonts-dejavu-core` (Debian package), then `ELEVATION_FONT_PATH=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf`, `ELEVATION_FONT_BOLD_PATH=…/DejaVuSans-Bold.ttf` | What Yuval's `draw.py` uses; nothing in the repo |
| 2 | Noto Sans Hebrew or Alef (Regular + Bold) | SIL Open Font License 1.1 (embedding allowed; ship the licence text with the font) | Font files in `server/fonts/` with `OFL.txt`, or the Debian package `fonts-noto-core` | Looks closer to the app's Hebrew UI |

Whichever is chosen goes into the exceptions list only if its licence is not permissive (neither is: both allow
embedding in PDFs without obligations on the PDF).
