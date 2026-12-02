"""Australian Immunisation Register / vaccination history extractor."""

from __future__ import annotations

import re

from app.extractors.base import empty_fields, field
from app.normalisers.dates import normalise_date
from app.normalisers.names import normalise_person_name
from app.registry.loader import get_document_type
from app.schemas.common import ExtractedField, WarningItem

_SEP = r"(?:\s+is)?\s*[:\-|=]?\s*"
_DATE = (
    r"([0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{2,4}|"
    r"[A-Za-z]{3,9}\s+[0-9]{1,2},?\s+[0-9]{2,4}|"
    r"[0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{2,4})"
)

_NAME_RE = re.compile(
    rf"(?i)(?:^|\b)(?:name|individual){_SEP}"
    r"([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){1,5})"
)
_DOB_RE = re.compile(rf"(?i)(?:date\s+of\s+birth|\bdob\b){_SEP}{_DATE}")
_DOSE_RE = re.compile(r"(?i)\bdose\s*(?:number)?\s*[:\-]?\s*(\d{1,2})\b")
_VACCINE_RE = re.compile(
    r"(?i)(?:vaccine(?:\s+brand)?|brand){_SEP}"
    r"([A-Z][A-Za-z0-9\- ]{2,40}?)(?=\s+(?:Date|Dose|Issued|Name)|$)"
)
_KNOWN_VACCINES = (
    "COMIRNATY",
    "SPIKEVAX",
    "VAXZEVRIA",
    "NUVAXOVID",
    "AFLURIA",
    "AFLURIA QUAD",
    "ENGERIX-B",
    "ENGERIX B",
    "PRIORIX",
    "GARDASIL",
    "FLUQUADRI",
)
_DATE_GIVEN_RE = re.compile(
    rf"(?i)(?:date\s+given|vaccination\s+date|immunisation\s+date){_SEP}{_DATE}"
)
_ISSUED_BY_RE = re.compile(
    r"(?i)(?:issued\s+by|issuing\s+(?:body|authority))"
    rf"{_SEP}([A-Z][A-Za-z0-9'&\- ]{{2,60}}?)(?=\s+(?:Name|Date|Vaccine|Dose)|$)"
)


def extract_vaccination_fields(
    text: str,
    source_page: int | None = 1,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    spec = get_document_type("vaccination")
    keys = list(spec.fields.keys()) if spec else [
        "full_name",
        "date_of_birth",
        "vaccine_name",
        "dose_number",
        "vaccination_date",
        "issue_date",
        "issuing_body",
        "country",
    ]
    fields = empty_fields(keys, source_page=source_page)
    warnings: list[WarningItem] = []
    normalized = re.sub(r"\s+", " ", text).strip()

    name_m = _NAME_RE.search(normalized)
    if name_m:
        raw = re.split(
            r"(?i)\b(?:Date|DOB|Vaccine|Dose|Issued)\b",
            name_m.group(1),
            maxsplit=1,
        )[0].strip(" -")
        if len(raw.split()) >= 2:
            fields["full_name"] = field(
                normalise_person_name(raw),
                raw_text=raw,
                confidence=0.9,
                source_page=source_page,
            )

    dob_m = _DOB_RE.search(normalized)
    if dob_m:
        iso, date_warnings = normalise_date(dob_m.group(1))
        for code in date_warnings:
            warnings.append(WarningItem(code=code, field="date_of_birth", message=code))
        fields["date_of_birth"] = field(
            iso, raw_text=dob_m.group(1), confidence=0.88 if iso else 0.3, source_page=source_page
        )

    dose_m = _DOSE_RE.search(normalized)
    if dose_m and "dose_number" in fields:
        fields["dose_number"] = field(
            dose_m.group(1),
            raw_text=dose_m.group(0),
            confidence=0.9,
            source_page=source_page,
        )

    vaccine = None
    vac_m = _VACCINE_RE.search(normalized)
    if vac_m:
        vaccine = vac_m.group(1).strip(" -:")
    if not vaccine:
        for known in _KNOWN_VACCINES:
            if re.search(rf"(?i)\b{re.escape(known)}\b", normalized):
                vaccine = known
                break
    if vaccine and "vaccine_name" in fields:
        vaccine = re.sub(r"\s+", " ", vaccine).strip()
        fields["vaccine_name"] = field(
            vaccine, raw_text=vaccine, confidence=0.9, source_page=source_page
        )

    given = _DATE_GIVEN_RE.search(normalized)
    if given:
        iso, date_warnings = normalise_date(given.group(1))
        for code in date_warnings:
            warnings.append(
                WarningItem(code=code, field="vaccination_date", message=code)
            )
        date_field = field(
            iso,
            raw_text=given.group(1),
            confidence=0.9 if iso else 0.35,
            source_page=source_page,
        )
        if "vaccination_date" in fields:
            fields["vaccination_date"] = date_field
        if "issue_date" in fields and fields["issue_date"].value is None:
            fields["issue_date"] = field(
                iso,
                raw_text=given.group(1),
                confidence=date_field.confidence,
                source_page=source_page,
                derived=True,
            )

    issued = _ISSUED_BY_RE.search(normalized)
    if issued and "issuing_body" in fields:
        body = issued.group(1).strip(" -")
        if len(body) >= 3:
            fields["issuing_body"] = field(
                body, raw_text=body, confidence=0.85, source_page=source_page
            )
    elif re.search(r"(?i)services\s+australia", normalized) and "issuing_body" in fields:
        fields["issuing_body"] = field(
            "Services Australia",
            raw_text="Services Australia",
            confidence=0.8,
            source_page=source_page,
        )

    if re.search(r"(?i)australia|immunisation\s+register", normalized):
        if "country" in fields:
            fields["country"] = field(
                "Australia",
                raw_text="Australia",
                confidence=0.75,
                source_page=source_page,
            )

    return fields, warnings
