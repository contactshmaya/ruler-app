"""One date format for the app and the PDF (CTO 2026-12-18, owner's eye F16). T-018: dates follow the ACCOUNT'S
COUNTRY (cloud/locale.py, schema/locales.json): US → 12/18/2026, IL → 18.12.2026, whatever the language; as Intl gives
them in web/src/core/dates.ts. Passing a language instead (no stored country) uses its home country: en → US, he → IL.
Both sides run the shared cases in schema/rules.cases.json ("dates", "locale")."""
from datetime import date

from .locale import country_of_lang, is_country, locale_for


def format_day(d: date, who: str) -> str:
    """The day only, no leading zeros (Intl's numeric day / month). `who`: a country (US, IL) or a language (en, he)."""
    loc = locale_for(who if is_country(who) else country_of_lang(who))
    parts = {"D": d.day, "M": d.month, "Y": d.year}
    return loc["date_sep"].join(str(parts[k]) for k in loc["date_order"])
