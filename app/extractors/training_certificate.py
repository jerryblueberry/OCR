"""Short-course / training certificate extractor (manual handling, meds, etc.)."""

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
    r"[A-Za-z]{3,9}\s+[0-9]{1,2},?\s+[0-9]{2,4}|"
    r"[0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{2,4})"
)

_PARTICIPANT_RE = re.compile(
    r"(?i)(?:participant|awarded\s+to|this\s+is\s+to\s+certify\s+that|\bname)"
    rf"{_SEP}([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){{1,5}})"
)
_NAME_TRAILING_STOP = re.compile(
    r"(?i)\s+\b(?:Completed|Completion|Date|Issued|Certificate|Course|Provider|Cert)\b.*$"
)
_COURSE_RE = re.compile(
    r"(?i)(?:course(?:\s+title)?|module|unit|training)"
    rf"{_SEP}([A-Za-z][A-Za-z0-9 &/\-]{{3,80}}?)(?=\s+(?:Participant|Name|Date|Issued|Certificate|RTO|Provider|Cert)\b|$)"
)
_COURSE_HEADLINE_RE = re.compile(
    r"(?i)Certificate\s+of\s+Completion\s+([A-Za-z][A-Za-z0-9 &/\-]{3,80}?)(?=\s+Participant|\s+Name|$)"
)
_KNOWN_COURSES = [
    "Manual Handling",
    "Medication Administration",
    "Infection Control",
    "Mental Health First Aid",
    "Food Safety",
    "Hand Hygiene",
    "Fire Safety",
    "CPR",
]
_DATE_COMPLETION_RE = re.compile(
    rf"(?i)(?:date\s+of\s+completion|completion\s+date|date\s+completed|completed\s+on)"
    rf"{_SEP}{_DATE}"
)
_ISSUE_RE = re.compile(
    rf"(?i)(?:date\s+of\s+issue|issue\s+date|issued\s+on)"
    rf"{_SEP}{_DATE}"
)
_EXPIRY_RE = re.compile(
    rf"(?i)(?:expiry\s+date|valid\s+until|expires)"
    rf"{_SEP}{_DATE}"
)
_CERT_NO_RE = re.compile(
    r"(?i)(?:certificate\s+(?:number|no\.?|#)|cert(?:ificate)?\s+no\.?)"
    rf"{_SEP}([A-Z0-9][A-Z0-9\-/]{{3,24}})"
)
_ISSUED_BY_RE = re.compile(
    r"(?i)(?:issued\s+by|provider|organisation|organization|rto)"
    rf"{_SEP}([A-Z][A-Za-z0-9'&\- ]{{2,60}}?)(?=\s+(?:Certificate|Cert|RTO|Date|Participant|Expiry)|$)"
)


def extract_training_certificate_fields(
    text: str,
    source_page: int | None = 1,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    spec = get_document_type("training_certificate")
    keys = list(spec.fields.keys()) if spec else [
        "full_name",
        "qualification_title",
        "issue_date",
        "expiry_date",
        "issuing_body",
        "certificate_number",
        "document_number",
    ]
    fields = empty_fields(keys, source_page=source_page)
    warnings: list[WarningItem] = []
    normalized = re.sub(r"\s+", " ", text).strip()

    name_m = _PARTICIPANT_RE.search(normalized)
    if name_m:
        name = re.split(
            r"(?i)\b(?:Date|Issued|Certificate|Course|Participant|Completed|Provider|Cert)\b",
            name_m.group(1),
            maxsplit=1,
        )[0].strip(" -")
        name = _NAME_TRAILING_STOP.sub("", name).strip(" -")
        if len(name.split()) >= 2:
            fields["full_name"] = field(
                normalise_person_name(name),
                raw_text=name,
                confidence=0.9,
                source_page=source_page,
            )

    course = None
    # Prefer known course catalogue before free-text "Training …" spill.
    for known in _KNOWN_COURSES:
        if re.search(rf"(?i)\b{re.escape(known)}\b", normalized):
            course = known
            break
    if not course:
        course_m = _COURSE_RE.search(normalized)
        if course_m:
            course = course_m.group(1).strip(" -:")
    if not course:
        head = _COURSE_HEADLINE_RE.search(normalized)
        if head:
            course = head.group(1).strip(" -:")
    if course:
        course = re.sub(r"\s+", " ", course).strip()
        course = re.split(
            r"(?i)\b(?:Participant|Name|Date|Issued|Certificate|Provider|Cert)\b",
            course,
            maxsplit=1,
        )[0].strip(" -:")
        if len(course) >= 3:
            fields["qualification_title"] = field(
                course,
                raw_text=course,
                confidence=0.9,
                source_page=source_page,
            )

    for key, regex in (
        ("issue_date", _DATE_COMPLETION_RE),
        ("issue_date", _ISSUE_RE),
        ("expiry_date", _EXPIRY_RE),
    ):
        if fields.get(key) and fields[key].value is not None:
            continue
        match = regex.search(normalized)
        if not match:
            continue
        iso, date_warnings = normalise_date(match.group(1))
        for code in date_warnings:
            warnings.append(WarningItem(code=code, field=key, message=code))
        if iso:
            fields[key] = field(
                iso,
                raw_text=match.group(1),
                confidence=0.9,
                source_page=source_page,
            )

    cert = _CERT_NO_RE.search(normalized)
    if cert:
        value = normalise_document_number(cert.group(1)) or re.sub(
            r"[^A-Z0-9\-]", "", cert.group(1).upper()
        )
        fields["certificate_number"] = field(
            value,
            raw_text=cert.group(1),
            confidence=0.9,
            source_page=source_page,
        )
        fields["document_number"] = field(
            value,
            raw_text=cert.group(1),
            confidence=0.9,
            source_page=source_page,
            derived=True,
        )

    issued = _ISSUED_BY_RE.search(normalized)
    if issued:
        body = re.split(
            r"\b(?:Certificate|Date|Participant|RTO\s+Code)\b",
            issued.group(1),
            maxsplit=1,
        )[0].strip(" -")
        if len(body) >= 3:
            fields["issuing_body"] = field(
                body,
                raw_text=body,
                confidence=0.85,
                source_page=source_page,
            )

    return fields, warnings
