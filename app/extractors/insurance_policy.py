"""AU motor / general insurance policy schedule extractor (RAC, NRMA, etc.)."""

from __future__ import annotations

import re

from app.extractors.base import empty_fields, field
from app.normalisers.dates import normalise_date
from app.normalisers.enums import normalise_state_or_territory
from app.normalisers.names import normalise_person_name
from app.normalisers.numbers import normalise_document_number
from app.registry.loader import get_document_type
from app.schemas.common import ExtractedField, WarningItem

_SEP = r"(?:\s+is)?\s*[:\-|=]?\s*"
_DATE = (
    r"([0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{2,4}|"
    r"[A-Za-z]{3,9}\s+[0-9]{1,2},?\s+[0-9]{2,4}|"
    r"[0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{2,4}|"
    r"[0-9]{4}-[0-9]{2}-[0-9]{2})"
)

_POLICY_NUMBER_RE = re.compile(
    r"(?i)(?:your\s+)?(?:policy|certificate)\s+(?:number|no\.?|#)"
    + _SEP
    + r"([A-Z]{1,8}[A-Z0-9\-/]{4,20}|[A-Z0-9]{6,24})"
)
_PERIOD_RE = re.compile(
    r"(?i)(?:period\s+of\s+insurance|policy\s+period|cover\s+period|insured\s+period)"
    rf"{_SEP}{_DATE}\s*(?:[-–—]|to)\s*{_DATE}"
)
_COVER_TYPE_RE = re.compile(
    r"(?i)(?:type\s+of\s+cover|cover\s+type)"
    rf"{_SEP}("
    r"Third\s+party\s+property\s+damage|"
    r"Third\s+party\s+fire\s+(?:and|&)\s+theft|"
    r"Comprehensive|"
    r"CTP|"
    r"Compulsory\s+Third\s+Party|"
    r"Fire\s+(?:and|&)\s+theft|"
    r"[A-Za-z][A-Za-z0-9 /&\-]{4,60}"
    r")"
)
_COVER_HEADLINE_RE = re.compile(
    r"(?i)\b("
    r"Third\s+party\s+property\s+damage|"
    r"Third\s+party\s+fire\s+(?:and|&)\s+theft|"
    r"Compulsory\s+Third\s+Party|"
    r"Fire\s+(?:and|&)\s+theft|"
    r"Comprehensive(?:\s+car)?(?:\s+insurance)?"
    r")\b"
)
_REGO_RE = re.compile(
    r"(?i)(?:\brego\b|\bregistration\b|\bnumber\s+plate\b)"
    rf"{_SEP}([A-Z0-9]{{1,4}}(?:\s+[A-Z0-9]{{1,4}})?)"
)
_VEHICLE_YEAR_RE = re.compile(
    r"(?i)\bYear\b" + _SEP + r"(19[5-9]\d|20[0-3]\d)\b"
)
_VEHICLE_DESC_RE = re.compile(
    r"(?i)(?:\bVehicle\b|\bMake\s*/?\s*Model\b|\bMake\b)"
    + _SEP
    + r"(?!Rego\b|Year\b|Location\b|Type\b)([A-Za-z][A-Za-z0-9 \-]{2,50})"
)
_USAGE_RE = re.compile(
    r"(?i)\bUsage\b" + _SEP + r"(Private|Business|Commercial|Rideshare)\b"
)
_LIABILITY_RE = re.compile(
    r"(?i)(?:liability\s+cover|sum\s+insured|limit\s+of\s+liability)"
    rf"{_SEP}(\$?\s*[0-9]+(?:\.[0-9]+)?\s*(?:million|m|billion)?)"
)
_BASIC_EXCESS_RE = re.compile(
    r"(?i)basic\s+excess" + _SEP + r"(\$?\s*[0-9]{2,5}(?:\.[0-9]{2})?)"
)
_PREMIUM_RE = re.compile(
    r"(?i)total\s+premium" + _SEP + r"(\$?\s*[0-9]+(?:\.[0-9]{2})?)"
)
_POLICYHOLDER_RE = re.compile(
    r"(?i)policyholder" + _SEP + r"((?:Mrs|Mr|Ms|Miss|Mx|Dr)\.?\s+)?"
    r"([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){1,4})"
)
_ADDRESSEE_RE = re.compile(
    r"(?i)\b((?:Mrs|Mr|Ms|Miss|Mx|Dr)\.?\s+[A-Z]{1,3}\s+[A-Z][A-Za-z'\-]+)\b"
)
_HI_NAME_RE = re.compile(r"(?i)\bHi\s+([A-Z][A-Za-z'\-]+)\s*,")
_ADDRESS_RE = re.compile(
    r"\b(\d{1,5}\s+[A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,3}"
    r"(?:\s+(?:Street|St|Road|Rd|Drive|Dr|Avenue|Ave|Court|Ct|Place|Pl|"
    r"Way|Crescent|Cres|Lane|Ln))?)\s+"
    r"([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,2})\s+"
    r"(NSW|VIC|QLD|WA|SA|TAS|NT|ACT)\s+(\d{4})\b",
    re.IGNORECASE,
)

_INSURERS: list[tuple[str, str]] = [
    (r"\brac\s+insurance\b|\brac\.com\.au\b", "RAC Insurance"),
    (r"\bnrma\b", "NRMA Insurance"),
    (r"\ballianz\b", "Allianz"),
    (r"\baami\b", "AAMI"),
    (r"\bbudget\s+direct\b", "Budget Direct"),
    (r"\byoui\b", "Youi"),
    (r"\bgio\b", "GIO"),
    (r"\bsuncorp\b", "Suncorp"),
    (r"\braa\b", "RAA Insurance"),
    (r"\bracq\b", "RACQ Insurance"),
    (r"\bract\b", "RACT Insurance"),
    (r"\bracv\b", "RACV Insurance"),
    (r"\bshl\b|\bshannon'?s\b", "Shannons"),
    (r"\bbingle\b", "Bingle"),
    (r"\bcoles\s+insurance\b", "Coles Insurance"),
    (r"\baussie\b", "Aussie"),
    (r"\bhdi\b", "HDI"),
    (r"\bqbe\b", "QBE"),
    (r"\bcg\s*u\b|\bcgu\b", "CGU"),
]


def extract_insurance_policy_fields(
    text: str,
    source_page: int | None = 1,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    spec = get_document_type("insurance_policy")
    keys = list(spec.fields.keys()) if spec else [
        "full_name",
        "policy_number",
        "document_number",
        "cover_type",
        "issue_date",
        "expiry_date",
        "vehicle_registration",
        "vehicle_year",
        "vehicle_description",
        "vehicle_usage",
        "liability_limit",
        "basic_excess",
        "total_premium",
        "issuing_body",
        "residential_address",
        "state_or_territory",
        "country",
    ]
    fields = empty_fields(keys, source_page=source_page)
    warnings: list[WarningItem] = []
    normalized = re.sub(r"\s+", " ", text).strip()
    lower = normalized.lower()

    policy_raw = _first(_POLICY_NUMBER_RE, normalized)
    if policy_raw:
        policy_value = re.sub(r"[^A-Z0-9]", "", policy_raw.upper())
        if len(policy_value) >= 6:
            fields["policy_number"] = field(
                policy_value,
                raw_text=policy_raw.strip(),
                confidence=0.95,
                source_page=source_page,
            )
            fields["document_number"] = field(
                policy_value,
                raw_text=policy_raw.strip(),
                confidence=0.95,
                source_page=source_page,
                derived=True,
            )

    period = _PERIOD_RE.search(normalized)
    if period:
        start_iso, start_w = normalise_date(period.group(1))
        end_iso, end_w = normalise_date(period.group(2))
        for code in start_w:
            warnings.append(WarningItem(code=code, field="issue_date", message=code))
        for code in end_w:
            warnings.append(WarningItem(code=code, field="expiry_date", message=code))
        if start_iso:
            fields["issue_date"] = field(
                start_iso,
                raw_text=period.group(1),
                confidence=0.92,
                source_page=source_page,
            )
        if end_iso:
            fields["expiry_date"] = field(
                end_iso,
                raw_text=period.group(2),
                confidence=0.92,
                source_page=source_page,
            )

    cover = _COVER_TYPE_RE.search(normalized)
    cover_raw = None
    if cover:
        cover_raw = cover.group(1).strip()
        cover_raw = re.split(
            r"\b(?:Liability|Usage|Rego|Vehicle|Period|Policy|For more)\b",
            cover_raw,
            maxsplit=1,
        )[0].strip(" :-")
    if not cover_raw:
        headline = _COVER_HEADLINE_RE.search(normalized)
        if headline:
            cover_raw = re.sub(r"\s+", " ", headline.group(1)).strip()
    if cover_raw:
        fields["cover_type"] = field(
            _canonical_cover(cover_raw),
            raw_text=cover_raw,
            confidence=0.9,
            source_page=source_page,
        )

    rego = _first(_REGO_RE, normalized)
    if rego:
        rego_value = re.sub(r"\s+", " ", rego.upper()).strip()
        fields["vehicle_registration"] = field(
            rego_value,
            raw_text=rego,
            confidence=0.92,
            source_page=source_page,
        )

    year = _first(_VEHICLE_YEAR_RE, normalized)
    if year:
        fields["vehicle_year"] = field(
            year,
            raw_text=year,
            confidence=0.9,
            source_page=source_page,
        )

    vehicle = _first(_VEHICLE_DESC_RE, normalized)
    if vehicle:
        vehicle_clean = re.split(
            r"\b(?:Location|Rego|Year|Usage|Type|Your|Cover)\b",
            vehicle,
            maxsplit=1,
        )[0].strip(" :-")
        if vehicle_clean and vehicle_clean.lower() not in {"year", "rego"}:
            fields["vehicle_description"] = field(
                vehicle_clean,
                raw_text=vehicle_clean,
                confidence=0.88,
                source_page=source_page,
            )

    usage = _first(_USAGE_RE, normalized)
    if usage:
        fields["vehicle_usage"] = field(
            usage.title(),
            raw_text=usage,
            confidence=0.9,
            source_page=source_page,
        )

    liability = _first(_LIABILITY_RE, normalized)
    if liability:
        fields["liability_limit"] = field(
            _canonical_money(liability),
            raw_text=liability,
            confidence=0.85,
            source_page=source_page,
        )

    excess = _first(_BASIC_EXCESS_RE, normalized)
    if excess:
        fields["basic_excess"] = field(
            _canonical_money(excess),
            raw_text=excess,
            confidence=0.85,
            source_page=source_page,
        )

    premium = _first(_PREMIUM_RE, normalized)
    if premium:
        fields["total_premium"] = field(
            _canonical_money(premium),
            raw_text=premium,
            confidence=0.85,
            source_page=source_page,
        )

    name = _extract_name(normalized)
    if name:
        fields["full_name"] = field(
            normalise_person_name(name),
            raw_text=name,
            confidence=0.88,
            source_page=source_page,
        )

    addr = _ADDRESS_RE.search(normalized)
    if addr:
        street, suburb, state, postcode = (
            addr.group(1).strip(),
            addr.group(2).strip(),
            addr.group(3).upper(),
            addr.group(4),
        )
        fields["residential_address"] = field(
            f"{street.title()}, {suburb.title()} {state} {postcode}",
            raw_text=addr.group(0),
            confidence=0.85,
            source_page=source_page,
        )
        fields["state_or_territory"] = field(
            normalise_state_or_territory(state),
            raw_text=state,
            confidence=0.9,
            source_page=source_page,
        )

    insurer_hit = None
    for pattern, insurer in _INSURERS:
        if re.search(pattern, lower):
            insurer_hit = insurer
            fields["issuing_body"] = field(
                insurer,
                raw_text=insurer,
                confidence=0.9,
                source_page=source_page,
            )
            break

    # Only set Australia when grounded by AU insurer, address/state, or AU rego cues.
    au_grounded = bool(
        insurer_hit
        or fields.get("state_or_territory") and fields["state_or_territory"].value
        or fields.get("residential_address") and fields["residential_address"].value
        or re.search(
            r"(?i)\b(?:nsw|vic|qld|wa|sa|tas|nt|act)\b|\baustralian?\b",
            normalized,
        )
    )
    if au_grounded:
        fields["country"] = field(
            "Australia",
            raw_text="Australia",
            confidence=0.85 if insurer_hit else 0.7,
            source_page=source_page,
        )

    return fields, warnings


def _extract_name(normalized: str) -> str | None:
    holder = _POLICYHOLDER_RE.search(normalized)
    if holder:
        title = holder.group(1) or ""
        name = holder.group(2).strip()
        name = re.split(
            r"\b(?:Your|Basic|Excess|Direct|Period|Policy|Hi)\b",
            name,
            maxsplit=1,
        )[0].strip()
        if _looks_like_name(name):
            return f"{title}{name}".strip()

    # "Mrs SC Kalui" addressee — expand initials poorly; prefer policyholder.
    addressee = _ADDRESSEE_RE.search(normalized)
    if addressee and _looks_like_name(addressee.group(1)):
        # Skip very short initial forms if we only have Hi first-name later.
        tokens = addressee.group(1).split()
        if len(tokens) >= 3:
            return addressee.group(1)

    hi = _HI_NAME_RE.search(normalized)
    # Only use greeting if nothing else — often first name only.
    if hi and len(hi.group(1)) > 2:
        return None
    return None


def _looks_like_name(raw: str) -> bool:
    blob = raw.lower()
    if any(
        x in blob
        for x in (
            "policy",
            "insurance",
            "excess",
            "debit",
            "vehicle",
            "cover",
            "period",
        )
    ):
        return False
    return len(raw.split()) >= 2


def _canonical_cover(raw: str) -> str:
    lower = raw.lower()
    if "third party property" in lower:
        return "Third party property damage"
    if "third party" in lower and "fire" in lower and "theft" in lower:
        return "Third party fire and theft"
    if "fire" in lower and "theft" in lower and "third" not in lower:
        return "Fire and theft"
    if "comprehensive" in lower:
        return "Comprehensive"
    if "ctp" in lower or "compulsory third party" in lower:
        return "Compulsory Third Party"
    return re.sub(r"\s+", " ", raw).strip().title()


def _canonical_money(raw: str) -> str:
    text = re.sub(r"\s+", " ", raw).strip()
    lower = text.lower()
    if "million" in lower or re.search(r"\bm\b", lower):
        digits = re.search(r"([0-9]+(?:\.[0-9]+)?)", text)
        if digits:
            return f"${digits.group(1)} million"
    amount = re.search(r"\$?\s*([0-9]+(?:\.[0-9]{2})?)", text)
    if amount:
        return f"${amount.group(1)}"
    return text


def _first(pattern: re.Pattern[str], text: str) -> str | None:
    match = pattern.search(text)
    if not match:
        return None
    return match.group(1).strip()
