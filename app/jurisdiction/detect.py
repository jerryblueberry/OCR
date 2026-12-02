"""Detect AU / KE / NZ / UK jurisdiction from OCR text."""

from __future__ import annotations

import re
from typing import Literal

CountryProfile = Literal["AU", "NZ", "KE", "UK", "unknown"]

_DISPLAY = {
    "AU": "Australia",
    "NZ": "New Zealand",
    "KE": "Kenya",
    "UK": "United Kingdom",
}


def country_display_name(profile: CountryProfile) -> str | None:
    return _DISPLAY.get(profile)


def profile_from_display_name(name: str | None) -> CountryProfile:
    if not name:
        return "unknown"
    lower = name.strip().lower()
    if lower in {"australia", "au"}:
        return "AU"
    if lower in {"kenya", "ke"}:
        return "KE"
    if lower in {"new zealand", "nz", "aotearoa"}:
        return "NZ"
    if lower in {"united kingdom", "uk", "great britain", "england"}:
        return "UK"
    return "unknown"


def detect_country_profile(text: str) -> CountryProfile:
    """Best-effort jurisdiction fingerprint from OCR / PDF text."""
    upper = re.sub(r"\s+", " ", (text or "")).upper()
    if not upper:
        return "unknown"

    if (
        "REPUBLIC OF KENYA" in upper
        or "JAMHURI YA KENYA" in upper
        or "AMHURI YA KENYA" in upper
        or (
            "KENYA" in upper
            and ("JAMHURI" in upper or "AMHURI" in upper or "NATIONAL ID" in upper)
        )
        or (
            "KENY" in upper
            and "NATIONAL" in upper
            and re.search(r"\bDL[-\s]?\d{5,}", upper)
        )
    ):
        return "KE"

    if (
        "UNITED KINGDOM" in upper
        or "DVLA" in upper
        or "GREAT BRITAIN" in upper
        or (
            re.search(r"\bUK\b", upper)
            and ("DRIVING" in upper or "LICENCE" in upper or "LICENSE" in upper)
        )
    ):
        return "UK"

    if (
        "NEW ZEALAND" in upper
        or "AOTEAROA" in upper
        or "NZTA" in upper
        or "WAKA KOTAHI" in upper
    ):
        return "NZ"

    if any(
        token in upper
        for token in (
            "NEW SOUTH WALES",
            "VICTORIA",
            "QUEENSLAND",
            "WESTERN AUSTRALIA",
            "SOUTH AUSTRALIA",
            "TASMANIA",
            "NORTHERN TERRITORY",
            "AUSTRALIAN CAPITAL",
            "AUSTRALIAN",
            "COMMONWEALTH OF AUSTRALIA",
        )
    ) or re.search(
        r"\b(?:NSW|VIC|QLD|WA|SA|TAS|NT|ACT)\b",
        upper,
    ):
        return "AU"

    return "unknown"
