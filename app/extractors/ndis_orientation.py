"""NDIS Worker Orientation Module certificate extractor."""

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
    r"[0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{2,4}|"
    r"[0-9]{4}-[0-9]{2}-[0-9]{2})"
)

_NAME_STOPWORDS = {
    "CERTIFICATE",
    "COMPLETION",
    "IN",
    "RECOGNITION",
    "OF",
    "YOUR",
    "DATE",
    "NDIS",
    "WORKER",
    "ORIENTATION",
    "MODULE",
    "QUALITY",
    "SAFETY",
    "AND",
    "YOU",
    "COMPLETED",
    "COMPLETION",
    "HAS",
    "THE",
    "MODULE",
    "AWARDED",
    "PRESENTED",
    "TO",
    "THIS",
    "CERTIFIES",
    "THAT",
}

_CERTIFIES_NAME_RE = re.compile(
    r"(?i)(?:this\s+certifies\s+(?:that|completion\s+by)|certifies\s+completion\s+by|"
    r"completed\s+by|awarded\s+to|presented\s+to|issued\s+to|"
    r"congratulations\s+to)\s+"
    r"([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){1,5})"
)
_ISSUED_BY_RE = re.compile(
    r"(?i)(?:certificate\s+issued\s+by|issued\s+by|issuing\s+(?:body|authority))"
    rf"{_SEP}([A-Z][A-Za-z0-9'&\- ]{{2,80}}?)(?=\s+(?:Certificate|Date|Module)|$)"
)
_COMPLETED_BY_RE = re.compile(
    r"(?i)\b([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){1,5})\s+"
    r"(?:has\s+)?completed\b"
)
# Name line between title and "In recognition..." / module quote (ALL CAPS common).
_STANDALONE_NAME_RE = re.compile(
    r"(?i)certificate\s+of\s+completion\s+"
    r"([A-Z][A-Z'\-]+(?:\s+[A-Z][A-Z'\-]+){1,5})\s+"
    r"(?:in\s+recognition|for\s+completion|quality|ndis|this\s+certifies|'|\")"
)
_COMPLETION_DATE_RE = re.compile(
    r"(?i)(?:date\s+of\s+completion|completion\s+date|date\s+completed|"
    r"completed\s+on|completed)\s*"
    rf"{_SEP}{_DATE}"
)
_CERT_NUMBER_RE = re.compile(
    r"(?i)(?:certificate\s+(?:number|no\.?|#)|reference(?:\s+number)?)"
    rf"{_SEP}([A-Z0-9\-]{{4,24}})"
)
_MODULE_QUALITY_RE = re.compile(
    r"(?i)quality\s*,?\s*safety\s+and\s+you"
)
_MODULE_COMM_RE = re.compile(
    r"(?i)supporting\s+effective\s+communication"
)


def extract_ndis_orientation_fields(
    text: str,
    source_page: int | None = 1,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    spec = get_document_type("ndis_orientation_certificate")
    keys = list(spec.fields.keys()) if spec else [
        "full_name",
        "module_name",
        "completion_date",
        "issue_date",
        "certificate_number",
        "expiry_date",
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

    module_value, module_raw, module_conf = _extract_module(lower)
    if module_value:
        fields["module_name"] = field(
            module_value,
            raw_text=module_raw,
            confidence=module_conf,
            source_page=source_page,
        )

    date_match = _COMPLETION_DATE_RE.search(normalized)
    if date_match:
        raw = date_match.group(1)
        iso, date_warnings = normalise_date(raw)
        for code in date_warnings:
            warnings.append(
                WarningItem(code=code, field="completion_date", message=code)
            )
        date_field = field(
            iso,
            raw_text=raw,
            confidence=0.92 if iso else 0.35,
            source_page=source_page,
        )
        fields["completion_date"] = date_field
        fields["issue_date"] = field(
            iso,
            raw_text=raw,
            confidence=date_field.confidence,
            source_page=source_page,
            derived=True,
        )

    cert_raw = _first(_CERT_NUMBER_RE, normalized)
    if cert_raw:
        cert_value = normalise_document_number(cert_raw) or re.sub(
            r"[^A-Z0-9\-]", "", cert_raw.upper()
        )
        fields["certificate_number"] = field(
            cert_value,
            raw_text=cert_raw,
            confidence=0.85,
            source_page=source_page,
        )
        fields["document_number"] = field(
            cert_value,
            raw_text=cert_raw,
            confidence=0.85,
            source_page=source_page,
            derived=True,
        )

    issued = _ISSUED_BY_RE.search(normalized)
    if issued and "issuing_body" in fields:
        body = issued.group(1).strip(" -")
        if len(body) >= 3:
            fields["issuing_body"] = field(
                body,
                raw_text=body,
                confidence=0.85,
                source_page=source_page,
            )

    return fields, warnings


def _extract_name(normalized: str) -> str | None:
    for pattern in (_CERTIFIES_NAME_RE, _COMPLETED_BY_RE, _STANDALONE_NAME_RE):
        match = pattern.search(normalized)
        if not match:
            continue
        raw = _clean_name_parts(match.group(1))
        if raw and _looks_like_person_name(raw):
            return raw
    return None


def _clean_name_parts(raw: str) -> str | None:
    parts: list[str] = []
    for part in raw.split():
        upper = part.upper()
        if upper in _NAME_STOPWORDS:
            break
        if upper in {"HAS", "HAVE", "COMPLETED", "MODULE"}:
            break
        parts.append(part)
    cleaned = " ".join(parts).strip(" -,'\"")
    return cleaned or None


def _looks_like_person_name(raw: str) -> bool:
    tokens = raw.split()
    if len(tokens) < 2 or len(tokens) > 6:
        return False
    # Reject module/title fragments.
    blob = raw.lower()
    if any(
        phrase in blob
        for phrase in (
            "orientation",
            "quality",
            "certificate",
            "completion",
            "module",
            "ndis",
        )
    ):
        return False
    return True


def _extract_module(lower: str) -> tuple[str | None, str | None, float]:
    if _MODULE_QUALITY_RE.search(lower):
        return (
            "NDIS Worker Orientation Module – Quality, Safety and You",
            "Quality, Safety and You",
            0.95,
        )
    if _MODULE_COMM_RE.search(lower):
        return (
            "Supporting Effective Communication",
            "Supporting Effective Communication",
            0.9,
        )
    if "ndis worker orientation" in lower or "orientation module" in lower:
        return (
            "NDIS Worker Orientation Module",
            "NDIS Worker Orientation Module",
            0.7,
        )
    return None, None, 0.0


def _first(pattern: re.Pattern[str], text: str) -> str | None:
    match = pattern.search(text)
    if not match:
        return None
    return match.group(1).strip()
