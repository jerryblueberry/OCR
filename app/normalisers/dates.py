"""Australian-first date normalisation → canonical dd/mm/yyyy for UI/DB."""

from __future__ import annotations

import re
from datetime import date, timedelta

_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}


def _resolve_year(year: int) -> int:
    if year < 100:
        return 2000 + year if year <= 79 else 1900 + year
    return year


def format_date_au(value: date) -> str:
    """Canonical display/storage form for all date fields: dd/mm/yyyy."""
    return value.strftime("%d/%m/%Y")


def normalise_date(raw: str | None) -> tuple[str | None, list[str]]:
    """
    Returns (dd/mm/yyyy or None, warning_codes).

    Accepts OCR variants (January 21, 2024 / 21 Jan 2024 / 21/01/2024 / ISO)
    and always emits zero-padded dd/mm/yyyy for UI and downstream DB consistency.
    Never leaves month-name forms in `value`.
    """
    warnings: list[str] = []
    parsed = parse_date_value(raw, warnings)
    if parsed is None:
        return None, warnings or ["DATE_UNPARSEABLE"]
    return format_date_au(parsed), warnings


def parse_date_value(raw: str | None, warnings: list[str] | None = None) -> date | None:
    """Parse a raw/OCR/canonical date string into a date object."""
    if warnings is None:
        warnings = []
    if raw is None:
        return None
    text = re.sub(r"\s+", " ", str(raw)).strip(" ,.")
    if not text:
        return None

    # 14 Mar 1990 / 08 January 2027
    m = re.fullmatch(
        r"([0-9]{1,2})\s+([A-Za-z]{3,9})\s+([0-9]{2,4})",
        text,
        flags=re.IGNORECASE,
    )
    if m:
        day = int(m.group(1))
        month = _MONTHS.get(m.group(2).lower())
        year = _resolve_year(int(m.group(3)))
        if month and _valid(year, month, day):
            return date(year, month, day)
        warnings.append("DATE_INVALID")
        return None

    # January 21, 2024 / January 21 2024
    m = re.fullmatch(
        r"([A-Za-z]{3,9})\s+([0-9]{1,2}),?\s+([0-9]{2,4})",
        text,
        flags=re.IGNORECASE,
    )
    if m:
        month = _MONTHS.get(m.group(1).lower())
        day = int(m.group(2))
        year = _resolve_year(int(m.group(3)))
        if month and _valid(year, month, day):
            return date(year, month, day)
        warnings.append("DATE_INVALID")
        return None

    # dd/mm/yyyy, dd-mm-yyyy, or dd.mm.yyyy (AU-first)
    m = re.fullmatch(r"([0-9]{1,2})[./\-]([0-9]{1,2})[./\-]([0-9]{2,4})", text)
    if m:
        day = int(m.group(1))
        month = int(m.group(2))
        year = _resolve_year(int(m.group(3)))
        if day > 12 and month <= 12:
            pass
        elif month > 12 and day <= 12:
            day, month = month, day
            warnings.append("DATE_AMBIGUOUS")
        elif day <= 12 and month <= 12:
            warnings.append("DATE_AMBIGUOUS")
        if _valid(year, month, day):
            return date(year, month, day)
        warnings.append("DATE_INVALID")
        return None

    # ISO YYYY-MM-DD (legacy / internal)
    m = re.fullmatch(r"([0-9]{4})-([0-9]{2})-([0-9]{2})", text)
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if _valid(year, month, day):
            return date(year, month, day)
        warnings.append("DATE_INVALID")
        return None

    warnings.append("DATE_UNPARSEABLE")
    return None


def parse_iso_date(value: str | None) -> date | None:
    """Parse canonical dd/mm/yyyy or legacy ISO into a date (validators / derived)."""
    return parse_date_value(value)


def add_years_au(value: str | None, years: int) -> str | None:
    """Add calendar years to a canonical date string; return dd/mm/yyyy."""
    parsed = parse_date_value(value)
    if parsed is None:
        return None
    try:
        derived = parsed.replace(year=parsed.year + years)
    except ValueError:
        derived = date(parsed.year + years, parsed.month, 28)
    return format_date_au(derived)


def _valid(year: int, month: int, day: int) -> bool:
    try:
        date(year, month, day)
        return True
    except ValueError:
        return False
