"""The account's country and what follows from it (T-018, D-157: US first, Israel second): currency, date format, PDF
paper size, units (mm; inches in the US, T-020) and the default tax of new quote settings. The app language is separate: a US
account in Hebrew still gets US dates. Data: schema/locales.json, read the same way by the app
(web/src/core/locale.ts); both suites run the shared cases in schema/rules.cases.json "locale"."""
import json
import os
from pathlib import Path

from reportlab.lib.pagesizes import A4, landscape, letter

LOCALES_PATH = Path(os.environ.get("LOCALES_PATH", Path(__file__).resolve().parents[2] / "schema" / "locales.json"))
DATA = json.loads(LOCALES_PATH.read_text(encoding="utf-8"))
ROWS: dict[str, dict] = DATA["countries"]
COUNTRIES: tuple[str, ...] = tuple(ROWS)            # file order: US first
DEFAULT_COUNTRY: str = DATA["default"]
PAPER = {"letter": letter, "a4": A4}                 # portrait sizes; the elevation PDF is landscape


def is_country(x) -> bool:
    return isinstance(x, str) and x in ROWS


def locale_for(country: str) -> dict:
    """currency, paper, units, tax kind / rate, date order + separator of a country (unknown → the default)."""
    r = ROWS.get(country) or ROWS[DEFAULT_COUNTRY]
    return {"country": country if is_country(country) else DEFAULT_COUNTRY, "currency": r["currency"],
            "paper": r["paper"], "units": r["units"], "tax_kind": r["tax"]["kind"], "tax_rate_pct": r["tax"]["rate_pct"],
            "date_order": r["date_order"], "date_sep": r["date_sep"]}


def country_of_lang(lang: str | None) -> str:
    """A language alone (no stored country): its home country (en → US, he → IL), else the default."""
    l = (lang or "").lower().split("-")[0]
    l = "he" if l == "iw" else l
    return next((c for c in COUNTRIES if l in ROWS[c]["languages"]), DEFAULT_COUNTRY)


def resolve_country(requested: str | None, stored: str | None, lang: str | None) -> str:
    """The country a PDF is made for: the request's (display only – dates and paper), else the account's stored one,
    else the language's home country. Nothing money-related is ever taken from the request."""
    for c in (requested, stored):
        if is_country(c):
            return c
    return country_of_lang(lang)


def pdf_pagesize(country: str):
    """The elevation PDF's page: Letter landscape for the US, A4 landscape for Israel."""
    return landscape(PAPER[locale_for(country)["paper"]])
