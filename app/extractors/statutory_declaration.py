"""Commonwealth / aged-care statutory declaration extractor (lightweight)."""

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
    r"[0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{2,4}|"
    r"[0-9]{4}-[0-9]{2}-[0-9]{2})"
)

_I_NAME_RE = re.compile(
    r"(?i)\bI[, ]+([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){1,5})\b"
)
_NAME_LABEL_RE = re.compile(
    rf"(?i)(?:full\s+name|name of\s+declarant|declarant){_SEP}"
    r"([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){1,5})"
)
_DECLARED_DATE_RE = re.compile(
    rf"(?i)(?:declared(?:\s+at)?.{{0,40}}?on|dated|declaration\s+date){_SEP}?{_DATE}"
)
_WITNESS_RE = re.compile(
    rf"(?i)(?:before\s+me|witness|justice\s+of\s+the\s+peace){_SEP}"
    r"([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,4})"
)


def extract_statutory_declaration_fields(
    text: str,
    source_page: int | None = 1,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    spec = get_document_type("statutory_declaration")
    keys = list(spec.fields.keys()) if spec else [
        "full_name",
        "declaration_date",
        "issue_date",
        "witness_name",
        "matters_declared",
        "purpose",
        "country",
    ]
    fields = empty_fields(keys, source_page=source_page)
    warnings: list[WarningItem] = []
    normalized = re.sub(r"\s+", " ", text).strip()

    name_m = _NAME_LABEL_RE.search(normalized) or _I_NAME_RE.search(normalized)
    if name_m:
        raw = name_m.group(1).strip()
        if len(raw.split()) >= 2:
            fields["full_name"] = field(
                normalise_person_name(raw),
                raw_text=raw,
                confidence=0.88,
                source_page=source_page,
            )

    date_m = _DECLARED_DATE_RE.search(normalized)
    if date_m:
        iso, date_warnings = normalise_date(date_m.group(1))
        for code in date_warnings:
            warnings.append(
                WarningItem(code=code, field="declaration_date", message=code)
            )
        date_field = field(
            iso,
            raw_text=date_m.group(1),
            confidence=0.85 if iso else 0.35,
            source_page=source_page,
        )
        fields["declaration_date"] = date_field
        if "issue_date" in fields:
            fields["issue_date"] = field(
                iso,
                raw_text=date_m.group(1),
                confidence=date_field.confidence,
                source_page=source_page,
                derived=True,
            )

    wit = _WITNESS_RE.search(normalized)
    if wit and "witness_name" in fields:
        raw = wit.group(1).strip()
        if len(raw) >= 3:
            fields["witness_name"] = field(
                normalise_person_name(raw) or raw,
                raw_text=raw,
                confidence=0.7,
                source_page=source_page,
            )

    # Capture a short snippet of declared matters (no offence adjudication).
    matters = None
    m = re.search(
        r"(?i)(?:solemnly and sincerely declare|declare that)\s+(.{20,240})",
        normalized,
    )
    if m:
        matters = m.group(1).strip()
        fields["matters_declared"] = field(
            matters[:240],
            raw_text=matters[:240],
            confidence=0.75,
            source_page=source_page,
        )

    purpose_bits: list[str] = []
    if re.search(r"(?i)pending|awaiting|applied for", normalized):
        purpose_bits.append("pending_check")
    if re.search(
        r"(?i)permanent\s+resident|citizen of another country|overseas",
        normalized,
    ):
        purpose_bits.append("overseas_residency")
    if purpose_bits and "purpose" in fields:
        purpose = "+".join(purpose_bits)
        fields["purpose"] = field(
            purpose, raw_text=purpose, confidence=0.7, source_page=source_page
        )

    if re.search(r"(?i)australia|commonwealth", normalized) and "country" in fields:
        fields["country"] = field(
            "Australia",
            raw_text="Australia",
            confidence=0.65,
            source_page=source_page,
        )

    return fields, warnings
