"""Australian ImmI / Home Affairs visa grant notice extractor."""

from __future__ import annotations

import re

from app.extractors.base import empty_fields, field
from app.normalisers.dates import normalise_date
from app.normalisers.names import normalise_person_name
from app.normalisers.numbers import normalise_document_number
from app.registry.loader import get_document_type
from app.schemas.common import ExtractedField, WarningItem

_SEP = r"(?:\s+is)?\s*[:\-|=]?\s*"
_DATE = (
    r"([0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{2,4}|"
    r"[0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{2,4}|"
    r"[0-9]{4}-[0-9]{2}-[0-9]{2})"
)

_DEAR_NAME_RE = re.compile(
    r"(?i:\bdear\s+(?:miss|ms|mrs|mr|mx|dr)\.?\s+)?"
    r"(?i:\bdear\s+)?"
    r"([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){1,5})",
)
# Prefer visa summary "Name …" block (more reliable than Dear line casing).
_SUMMARY_NAME_RE = re.compile(
    r"(?i:\bname\s+)"
    r"([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){1,5})"
    r"(?=\s+(?:Date\s+of\s+birth|Visa\b|DOB\b))",
)
_DOB_RE = re.compile(rf"(?i:date\s+of\s+birth|dob){_SEP}{_DATE}")
_GRANT_DATE_RE = re.compile(
    rf"(?i:date\s+of\s+grant|grant\s+date|granted\s+you\s+a\s+.+?\s+visa\s+on)"
    rf"{_SEP}?{_DATE}"
)
_ARRIVE_RE = re.compile(rf"(?i:must\s+not\s+arrive\s+after){_SEP}{_DATE}")
_STAY_RE = re.compile(rf"(?i:length\s+of\s+stay){_SEP}{_DATE}")
_GRANT_NUMBER_RE = re.compile(
    rf"(?i:visa\s+grant\s+number|grant\s+number){_SEP}([0-9]{{8,16}})"
)
_PASSPORT_NUMBER_RE = re.compile(
    r"(?i:passport\s*(?:\(or\s+other\s+travel\s*document\))?\s*number)"
    rf"{_SEP}([A-Z0-9]{{6,12}})",
)
_PASSPORT_COUNTRY_RE = re.compile(
    r"(?i:passport\s*(?:\(or\s+other\s+travel\s*document\))?\s*country)"
    rf"{_SEP}([A-Z][A-Za-z ]{{2,40}})",
)
_APPLICATION_ID_RE = re.compile(
    rf"(?i:application\s+id|application\s+number){_SEP}([0-9]{{6,16}})"
)
_TRN_RE = re.compile(
    rf"(?i:transaction\s+reference\s+number){_SEP}([A-Z0-9]{{6,20}})"
)
_TRAVEL_RE = re.compile(
    r"(?i)\btravel\s+(Multiple\s+entries|Single\s+entry)\b",
)
_SECTOR_RE = re.compile(
    rf"(?i:\bsector\b){_SEP}([A-Za-z][A-Za-z ]{{3,60}})",
)
# Canonical ImmI stream labels — never capture leading "your/this/a/the".
_SUBCLASS_PHRASE_RE = re.compile(
    r"(?i)\b("
    r"Student|Temporary\s+Skill\s+Shortage|Temporary\s+Graduate|"
    r"Visitor|Partner|Skilled|Bridging|Working\s+Holiday|"
    r"Temporary\s+Work|Training|Graduate"
    r")\s*\(\s*subclass\s*([0-9]{3})\s*\)"
)
_SUMMARY_VISA_RE = re.compile(
    r"(?i)\bVisa\s+(Student\s*\(\s*subclass\s*[0-9]{3}\s*\)|"
    r"[A-Z][A-Za-z ]{2,40}\(\s*subclass\s*[0-9]{3}\s*\))"
)
_STATUS_LINE_RE = re.compile(
    r"(?i)(?:Application\s+status\s+)?"
    r"(Student\s*\(\s*subclass\s*[0-9]{3}\s*\)|"
    r"[A-Z][A-Za-z ]{2,40}\(\s*subclass\s*[0-9]{3}\s*\))"
    r"\s*:\s*(Granted|Refused|Ceased|Cancelled|Withdrawn)"
)
_GRANTED_YOU_RE = re.compile(
    r"(?i)granted\s+you\s+a\s+"
    r"(Student\s*\(\s*subclass\s*[0-9]{3}\s*\)|"
    r"[A-Za-z][A-Za-z ]{2,40}\(\s*subclass\s*[0-9]{3}\s*\))"
)
# Condition list on page 1: "8105 - Work limitation" (not body "visa condition 8501").
_CONDITION_LIST_RE = re.compile(
    r"(?i)Visa\s+conditions\s+(.+?)\s+An\s+explanation\s+of\s+each\s+condition"
)
_CONDITION_ITEM_RE = re.compile(r"\b([0-9]{4})\s*[-–—]\s*[A-Za-z]")
_SENT_ON_RE = re.compile(rf"(?i)Sent\s+on{_SEP}{_DATE}")


def extract_visa_grant_fields(
    text: str,
    source_page: int | None = 1,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    spec = get_document_type("visa_grant")
    keys = list(spec.fields.keys()) if spec else [
        "full_name",
        "date_of_birth",
        "visa_subclass",
        "status_outcome",
        "grant_date",
        "expiry_date",
        "must_not_arrive_after",
        "visa_grant_number",
        "document_number",
        "passport_number",
        "passport_country",
        "application_id",
        "transaction_reference",
        "travel_facility",
        "sector",
        "visa_conditions",
        "issuing_body",
        "country",
        "sent_on",
    ]
    fields = empty_fields(keys, source_page=source_page)
    warnings: list[WarningItem] = []
    normalized = re.sub(r"\s+", " ", text).strip()
    lower = normalized.lower()

    raw_name = _extract_name(normalized)
    if raw_name:
        fields["full_name"] = field(
            normalise_person_name(raw_name),
            raw_text=raw_name,
            confidence=0.9,
            source_page=source_page,
        )

    _set_date(fields, warnings, _DOB_RE, normalized, "date_of_birth", source_page)
    _set_date(fields, warnings, _GRANT_DATE_RE, normalized, "grant_date", source_page)
    _set_date(fields, warnings, _ARRIVE_RE, normalized, "must_not_arrive_after", source_page)
    _set_date(fields, warnings, _STAY_RE, normalized, "expiry_date", source_page, conf=0.88)
    if fields["expiry_date"].value is None and fields["must_not_arrive_after"].value:
        # Length of stay often equals must-not-arrive-after on subclass 500.
        fields["expiry_date"] = field(
            fields["must_not_arrive_after"].value,
            raw_text=fields["must_not_arrive_after"].raw_text,
            confidence=0.7,
            source_page=source_page,
            derived=True,
        )

    grant_raw = _first(_GRANT_NUMBER_RE, normalized)
    if grant_raw:
        grant_value = normalise_document_number(grant_raw) or grant_raw
        fields["visa_grant_number"] = field(
            grant_value,
            raw_text=grant_raw,
            confidence=0.95,
            source_page=source_page,
        )
        fields["document_number"] = field(
            grant_value,
            raw_text=grant_raw,
            confidence=0.95,
            source_page=source_page,
            derived=True,
        )

    passport_raw = _first(_PASSPORT_NUMBER_RE, normalized)
    if passport_raw:
        fields["passport_number"] = field(
            normalise_document_number(passport_raw) or passport_raw.upper(),
            raw_text=passport_raw,
            confidence=0.9,
            source_page=source_page,
        )

    country_raw = _first(_PASSPORT_COUNTRY_RE, normalized)
    if country_raw:
        country_clean = re.split(
            r"\b(?:Application|Transaction|Visa|Date|Why)\b",
            country_raw,
            maxsplit=1,
        )[0].strip(" :-")
        if country_clean:
            fields["passport_country"] = field(
                country_clean.title() if country_clean.isupper() else country_clean,
                raw_text=country_clean,
                confidence=0.88,
                source_page=source_page,
            )

    app_raw = _first(_APPLICATION_ID_RE, normalized)
    if app_raw:
        fields["application_id"] = field(
            app_raw,
            raw_text=app_raw,
            confidence=0.9,
            source_page=source_page,
        )

    trn_raw = _first(_TRN_RE, normalized)
    if trn_raw:
        fields["transaction_reference"] = field(
            trn_raw.upper(),
            raw_text=trn_raw,
            confidence=0.9,
            source_page=source_page,
        )

    travel_raw = _first(_TRAVEL_RE, normalized)
    if travel_raw:
        fields["travel_facility"] = field(
            travel_raw,
            raw_text=travel_raw,
            confidence=0.9,
            source_page=source_page,
        )

    sector_raw = _first(_SECTOR_RE, normalized)
    if sector_raw:
        sector = sector_raw.strip()
        sector = re.split(
            r"\b(?:Date of grant|Visa grant|Passport|Application|- \d+ -)\b",
            sector,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0].strip(" -")
        if sector:
            fields["sector"] = field(
                sector,
                raw_text=sector,
                confidence=0.85,
                source_page=source_page,
            )

    subclass = _extract_subclass(normalized)
    if subclass:
        fields["visa_subclass"] = field(
            subclass,
            raw_text=subclass,
            confidence=0.92,
            source_page=source_page,
        )

    status = _extract_status(normalized, lower)
    fields["status_outcome"] = field(
        status,
        raw_text=status,
        confidence=0.9 if status != "unknown" else 0.4,
        source_page=source_page,
    )

    conditions = _extract_conditions(normalized)
    if conditions:
        fields["visa_conditions"] = field(
            conditions,
            raw_text=", ".join(conditions),
            confidence=0.9,
            source_page=source_page,
        )

    if "department of home affairs" in lower or "home affairs" in lower:
        fields["issuing_body"] = field(
            "Department of Home Affairs",
            raw_text="Department of Home Affairs",
            confidence=0.9,
            source_page=source_page,
        )
    fields["country"] = field(
        "Australia",
        raw_text="Australia",
        confidence=0.9,
        source_page=source_page,
    )

    _set_date(fields, warnings, _SENT_ON_RE, normalized, "sent_on", source_page, conf=0.85)

    return fields, warnings


def _extract_name(normalized: str) -> str | None:
    summary = _SUMMARY_NAME_RE.search(normalized)
    if summary:
        return summary.group(1).strip()

    # "Dear Grace Mwangi KALUI" — mixed case allowed.
    dear = re.search(
        r"(?i)\bdear\s+(?:miss|ms|mrs|mr|mx|dr)?\.?\s*"
        r"([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){1,5})\b",
        normalized,
    )
    if dear:
        name = dear.group(1).strip()
        # Stop before boilerplate if captured.
        if name.lower().startswith("we "):
            return None
        return name
    return None


def _canonical_subclass(raw: str | None) -> str | None:
    if not raw:
        return None
    match = _SUBCLASS_PHRASE_RE.search(raw)
    if not match:
        return None
    stream = re.sub(r"\s+", " ", match.group(1)).strip().title()
    # Keep ImmI casing for known multi-word streams.
    fixes = {
        "Temporary Skill Shortage": "Temporary Skill Shortage",
        "Temporary Graduate": "Temporary Graduate",
        "Working Holiday": "Working Holiday",
        "Temporary Work": "Temporary Work",
    }
    stream = fixes.get(stream, stream)
    if stream.lower() == "student":
        stream = "Student"
    code = match.group(2)
    return f"{stream} (subclass {code})"


def _extract_subclass(normalized: str) -> str | None:
    # Priority: visa summary label → status line → "granted you a …" → any clean phrase.
    for pattern in (_SUMMARY_VISA_RE, _STATUS_LINE_RE, _GRANTED_YOU_RE):
        match = pattern.search(normalized)
        if not match:
            continue
        canonical = _canonical_subclass(match.group(1))
        if canonical:
            return canonical
    return _canonical_subclass(normalized)


def _extract_status(normalized: str, lower: str) -> str:
    status_match = _STATUS_LINE_RE.search(normalized)
    if status_match:
        return status_match.group(2).lower()
    if re.search(r"\bhas\s+been\s+granted\b|\bwe\s+have\s+granted\s+you\b|\bgranted\b", lower):
        return "granted"
    if "refused" in lower:
        return "refused"
    if "cancelled" in lower:
        return "cancelled"
    return "unknown"


def _extract_conditions(normalized: str) -> list[str]:
    block = _CONDITION_LIST_RE.search(normalized)
    source = block.group(1) if block else normalized
    # Prefer the short page-1 list; fall back to first unique 8xxx codes with dash labels.
    found = _CONDITION_ITEM_RE.findall(source)
    if found:
        # Preserve document order, unique.
        out: list[str] = []
        for code in found:
            if code not in out:
                out.append(code)
        return out
    return []


def _set_date(
    fields: dict[str, ExtractedField],
    warnings: list[WarningItem],
    pattern: re.Pattern[str],
    text: str,
    key: str,
    source_page: int | None,
    *,
    conf: float = 0.9,
) -> None:
    match = pattern.search(text)
    if not match:
        return
    raw = match.group(1)
    iso, date_warnings = normalise_date(raw)
    for code in date_warnings:
        warnings.append(WarningItem(code=code, field=key, message=code))
    fields[key] = field(
        iso,
        raw_text=raw,
        confidence=conf if iso else 0.35,
        source_page=source_page,
    )


def _first(pattern: re.Pattern[str], text: str) -> str | None:
    match = pattern.search(text)
    if not match:
        return None
    return match.group(1).strip()
