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
