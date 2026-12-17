"""One date format for the app and the PDF (CTO 2026-12-18, owner's eye F16): en → 12/18/2026 (en-US), he → 18.12.2026
(he-IL), as Intl gives them in web/src/core/dates.ts. Both sides run the shared cases in schema/rules.cases.json."""
from datetime import date


def format_day(d: date, lang: str) -> str:
    """The day only, no leading zeros (Intl's numeric day / month)."""
    return f"{d.month}/{d.day}/{d.year}" if lang == "en" else f"{d.day}.{d.month}.{d.year}"
