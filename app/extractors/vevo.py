"""VEVO (Visa Entitlement Verification Online) extractor."""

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

_FAMILY_RE = re.compile(
    rf"(?i)family\s+name{_SEP}([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){{0,2}})"
)
_GIVEN_RE = re.compile(
    rf"(?i)given\s+names?{_SEP}([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){{0,4}})"
)
_DOB_RE = re.compile(rf"(?i)(?:date\s+of\s+birth|\bdob\b){_SEP}{_DATE}")
_SUBCLASS_RE = re.compile(
    r"(?i)visa\s+subclass\s*[:\-]?\s*(\d{3})\b"
)
_GRANT_RE = re.compile(
    rf"(?i)(?:visa\s+grant\s+number|grant\s+number){_SEP}([0-9]{{8,16}})"
)
_STATUS_RE = re.compile(
    rf"(?i)visa\s+status{_SEP}([A-Za-z][A-Za-z ]{{2,40}}?)(?=\s+(?:Work|Visa|Family|Given)|$)"
)
_WORK_RE = re.compile(
    rf"(?i)work\s+entitlements{_SEP}([A-Za-z][A-Za-z ]{{2,40}}?)(?=\s+(?:Visa|Family|Given|Date)|$)"
)
_EXPIRY_RE = re.compile(
    rf"(?i)(?:visa\s+expiry|expiry(?:\s+date)?|must\s+leave\s+by){_SEP}{_DATE}"
)
_PASSPORT_RE = re.compile(
    rf"(?i)passport(?:\s+number)?{_SEP}([A-Z0-9]{{6,12}})"
)


def extract_vevo_fields(
    text: str,
    source_page: int | None = 1,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    spec = get_document_type("vevo")
    keys = list(spec.fields.keys()) if spec else [
        "full_name",
        "date_of_birth",
        "visa_subclass",
        "visa_grant_number",
        "document_number",
        "expiry_date",
        "visa_status",
        "status_outcome",
        "work_entitlements",
        "visa_conditions",
        "passport_number",
        "country",
    ]
    fields = empty_fields(keys, source_page=source_page)
    warnings: list[WarningItem] = []
    normalized = re.sub(r"\s+", " ", text).strip()

    family = _FAMILY_RE.search(normalized)
    given = _GIVEN_RE.search(normalized)
    name_parts: list[str] = []
    if given:
        name_parts.append(given.group(1).strip())
    if family:
        name_parts.append(family.group(1).strip())
    if len(name_parts) >= 1:
        raw_name = " ".join(name_parts)
        # Prefer Given + Family order for person_name normaliser.
        if len(name_parts) == 2:
            raw_name = f"{name_parts[0]} {name_parts[1]}"
        fields["full_name"] = field(
            normalise_person_name(raw_name),
            raw_text=raw_name,
            confidence=0.9,
            source_page=source_page,
        )

    dob = _DOB_RE.search(normalized)
    if dob:
        iso, date_warnings = normalise_date(dob.group(1))
        for code in date_warnings:
            warnings.append(WarningItem(code=code, field="date_of_birth", message=code))
        fields["date_of_birth"] = field(
            iso, raw_text=dob.group(1), confidence=0.88 if iso else 0.3, source_page=source_page
        )

    sub = _SUBCLASS_RE.search(normalized)
    if sub:
        fields["visa_subclass"] = field(
            sub.group(1), raw_text=sub.group(1), confidence=0.95, source_page=source_page
        )

    grant = _GRANT_RE.search(normalized)
    if grant:
        value = normalise_document_number(grant.group(1)) or grant.group(1)
        if "visa_grant_number" in fields:
            fields["visa_grant_number"] = field(
                value, raw_text=grant.group(1), confidence=0.92, source_page=source_page
            )
        if "document_number" in fields:
            fields["document_number"] = field(
                value,
                raw_text=grant.group(1),
                confidence=0.92,
                source_page=source_page,
                derived=True,
            )

    status = _STATUS_RE.search(normalized)
    if status:
        raw = status.group(1).strip()
        if "visa_status" in fields:
            fields["visa_status"] = field(
                raw, raw_text=raw, confidence=0.85, source_page=source_page
            )
        if "status_outcome" in fields:
            fields["status_outcome"] = field(
                raw, raw_text=raw, confidence=0.85, source_page=source_page
            )

    work = _WORK_RE.search(normalized)
    if work:
        raw = work.group(1).strip()
        if "work_entitlements" in fields:
            fields["work_entitlements"] = field(
                raw, raw_text=raw, confidence=0.85, source_page=source_page
            )
        if "visa_conditions" in fields and fields["visa_conditions"].value is None:
            fields["visa_conditions"] = field(
                raw, raw_text=raw, confidence=0.8, source_page=source_page, derived=True
            )

    exp = _EXPIRY_RE.search(normalized)
    if exp:
        iso, date_warnings = normalise_date(exp.group(1))
        for code in date_warnings:
            warnings.append(WarningItem(code=code, field="expiry_date", message=code))
        fields["expiry_date"] = field(
            iso, raw_text=exp.group(1), confidence=0.9 if iso else 0.35, source_page=source_page
        )

    pp = _PASSPORT_RE.search(normalized)
    if pp and "passport_number" in fields:
        fields["passport_number"] = field(
            pp.group(1).upper(),
            raw_text=pp.group(1),
            confidence=0.85,
            source_page=source_page,
        )

    if re.search(r"(?i)\bvevo\b|visa\s+entitlement", normalized) and "country" in fields:
        fields["country"] = field(
            "Australia", raw_text="Australia", confidence=0.7, source_page=source_page
        )

    return fields, warnings
