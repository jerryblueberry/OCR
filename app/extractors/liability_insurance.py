"""Certificate of Currency / public liability / professional indemnity extractor."""

from __future__ import annotations

import re

from app.extractors.base import empty_fields, field
from app.extractors.insurance_policy import (
    _INSURERS,
    _PERIOD_RE,
    _canonical_money,
    _first,
)
from app.normalisers.dates import normalise_date
from app.normalisers.names import normalise_person_name
from app.registry.loader import get_document_type
from app.schemas.common import ExtractedField, WarningItem

_SEP = r"(?:\s+is)?\s*[:\-|=]?\s*"

_POLICY_NUMBER_RE = re.compile(
    r"(?i)(?:policy|certificate)\s+(?:number|no\.?|#)"
    + _SEP
    + r"([A-Z]{1,8}[A-Z0-9\-/]{3,20}|[A-Z0-9]{5,24})"
)
_LIMIT_RE = re.compile(
    r"(?i)(?:limit\s+of\s+indemnity|limit\s+of\s+liability|sum\s+insured|"
    r"public\s+liability\s+limit|indemnity\s+limit)"
    rf"{_SEP}(\$?\s*[0-9]+(?:,[0-9]{{3}})*(?:\.[0-9]+)?\s*(?:million|m|billion)?)"
)
_INSURED_RE = re.compile(
    r"(?i)(?:insured|named\s+insured|policyholder|insured\s+name)"
    rf"{_SEP}((?:Mrs|Mr|Ms|Miss|Mx|Dr)\.?\s+)?"
    r"([A-Z][A-Za-z0-9'\-]+(?:\s+[A-Z][A-Za-z0-9'\-&]+){0,6})"
)
_COVER_HINTS: list[tuple[str, str]] = [
    (r"(?i)\bcombined\s+liability\b", "Combined liability"),
    (
        r"(?i)(?:\bpublic\s+liability\b.*\bprofessional\s+indemnity\b|"
        r"\bprofessional\s+indemnity\b.*\bpublic\s+liability\b)",
        "Public liability and professional indemnity",
    ),
    (r"(?i)\bpublic\s+liability\b", "Public liability"),
    (r"(?i)\bprofessional\s+indemnity\b", "Professional indemnity"),
]
_ISSUER_LABEL_RE = re.compile(
    r"(?i)(?:insurer|underwriter|issued\s+by|underwritten\s+by)"
    rf"{_SEP}([A-Z][A-Za-z0-9'&\- ]{{2,60}})"
)


def extract_liability_insurance_fields(
    text: str,
    source_page: int | None = 1,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    spec = get_document_type("liability_insurance")
    keys = list(spec.fields.keys()) if spec else [
        "full_name",
        "policy_number",
        "document_number",
        "cover_type",
        "liability_limit",
        "issue_date",
        "expiry_date",
        "issuing_body",
        "country",
    ]
    fields = empty_fields(keys, source_page=source_page)
    warnings: list[WarningItem] = []
    normalized = re.sub(r"\s+", " ", text).strip()
    lower = normalized.lower()

    policy_raw = _first(_POLICY_NUMBER_RE, normalized)
    if policy_raw:
        policy_value = re.sub(r"[^A-Z0-9]", "", policy_raw.upper())
        if len(policy_value) >= 5:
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
    else:
        # "From … To …" without a period label.
        from_to = re.search(
            r"(?i)\bfrom\b\s+"
            r"([0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{2,4}|[0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{2,4})"
            r"\s+(?:to|-|–|—)\s+"
            r"([0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{2,4}|[0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{2,4})",
            normalized,
        )
        if from_to:
            start_iso, start_w = normalise_date(from_to.group(1))
            end_iso, end_w = normalise_date(from_to.group(2))
            for code in start_w:
                warnings.append(
                    WarningItem(code=code, field="issue_date", message=code)
                )
            for code in end_w:
                warnings.append(
                    WarningItem(code=code, field="expiry_date", message=code)
                )
            if start_iso:
                fields["issue_date"] = field(
                    start_iso,
                    raw_text=from_to.group(1),
                    confidence=0.9,
                    source_page=source_page,
                )
            if end_iso:
                fields["expiry_date"] = field(
                    end_iso,
                    raw_text=from_to.group(2),
                    confidence=0.9,
                    source_page=source_page,
                )

    for pattern, label in _COVER_HINTS:
        if re.search(pattern, normalized):
            fields["cover_type"] = field(
                label,
                raw_text=label,
                confidence=0.9,
                source_page=source_page,
            )
            break

    limit = _first(_LIMIT_RE, normalized)
    if limit:
        fields["liability_limit"] = field(
            _canonical_money(limit.replace(",", "")),
            raw_text=limit,
            confidence=0.9,
            source_page=source_page,
        )

    insured = _INSURED_RE.search(normalized)
    if insured:
        title = insured.group(1) or ""
        name = insured.group(2).strip()
        name = re.split(
            r"\b(?:Policy|Period|Limit|Insurer|Certificate|Trading)\b",
            name,
            maxsplit=1,
        )[0].strip(" -")
        if len(name.split()) >= 1:
            fields["full_name"] = field(
                normalise_person_name(f"{title}{name}".strip()),
                raw_text=f"{title}{name}".strip(),
                confidence=0.85,
                source_page=source_page,
            )

    issuer_hit = None
    for pattern, insurer in _INSURERS:
        if re.search(pattern, lower):
            issuer_hit = insurer
            break
    if issuer_hit is None:
        labelled = _first(_ISSUER_LABEL_RE, normalized)
        if labelled:
            clean = re.split(
                r"\b(?:Policy|Period|Limit|ABN|AFS)\b",
                labelled,
                maxsplit=1,
            )[0].strip(" -")
            if len(clean) >= 3:
                issuer_hit = re.sub(r"\s+", " ", clean)

    if issuer_hit:
        fields["issuing_body"] = field(
            issuer_hit,
            raw_text=issuer_hit,
            confidence=0.88,
            source_page=source_page,
        )

    if (
        issuer_hit
        or re.search(r"(?i)\b(?:nsw|vic|qld|wa|sa|tas|nt|act|australian?)\b", normalized)
        or "certificate of currency" in lower
    ):
        fields["country"] = field(
            "Australia",
            raw_text="Australia",
            confidence=0.75,
            source_page=source_page,
        )

    return fields, warnings
