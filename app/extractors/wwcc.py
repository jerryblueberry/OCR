"""Working With Children Check field extractor (registry-aligned)."""

from __future__ import annotations

import re

from app.extractors.base import empty_fields, field
from app.normalisers.dates import normalise_date
from app.normalisers.enums import normalise_state_or_territory
from app.normalisers.names import normalise_person_name
from app.normalisers.numbers import normalise_document_number
from app.registry.loader import get_document_type
from app.schemas.common import ExtractedField, WarningItem

_STATE_PATTERNS: list[tuple[str, str]] = [
    (r"\bwestern\s+australia\b|\bwa\b", "WA"),
    (r"\bnew\s+south\s+wales\b|\bnsw\b", "NSW"),
    (r"\bqueensland\b|\bqld\b|\bblue\s+card\b", "QLD"),
    (r"\bvictoria\b|\bvic\b", "VIC"),
    (r"\bsouth\s+australia\b|\bsa\b", "SA"),
    (r"\btasmania\b|\btas\b", "TAS"),
    (r"\bnorthern\s+territory\b|\bnt\b|\bochre\b", "NT"),
    (r"\baustralian\s+capital\s+territory\b|\bact\b|\bvulnerable\s+people\b", "ACT"),
]

_NAME_STOPWORDS = {
    "DATE",
    "OF",
    "BIRTH",
    "DOB",
    "NOTICE",
    "NUMBER",
    "EXPIRY",
    "WESTERN",
    "AUSTRALIA",
    "SIGNATURE",
    "WORKING",
    "WITH",
    "CHILDREN",
    "CHECK",
}

_NAME_RE = re.compile(
    r"(?:^|\b)NAME\s*[:\-|]?\s*([A-Z][A-Z'\-]+(?:\s+[A-Z][A-Z'\-]+){0,5})",
    re.IGNORECASE,
)
_DOB_RE = re.compile(
    r"DATE\s+OF\s+BIRTH\s*[:\-|]?\s*"
    r"([0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{4}|[0-9]{1,2}[\/\-][0-9]{1,2}[\/\-][0-9]{2,4})",
    re.IGNORECASE,
)
_NOTICE_RE = re.compile(
    r"(?:"
    r"(?:NOTICE|CARD|REGISTRATION|WWCC|WWC|WWVP|OCHRE)\s+(?:NUMBER|NO(?![A-Za-z])\.?|#)|"
    r"(?:CHECK|REGISTRATION)\s+NUMBER|"
    r"WORKING\s+WITH\s+CHILDREN\s+CHECK\s+NUMBER"
    r")\s*[:\-|]?\s*([A-Z0-9][A-Z0-9\-]{4,})",
    re.IGNORECASE,
)
# Prefer explicit card tokens; require a digit so "Ochre"/"Northern" cannot match.
_WWC_TOKEN_RE = re.compile(
    r"\b((?:WWC|WWCT|WWVP|OC|BC)[- ]?[A-Z0-9]*\d[A-Z0-9\-]*)\b",
    re.IGNORECASE,
)
_OUTCOME_RE = re.compile(
    r"(?i)\b(?:outcome|status|result)\s*[:\-|]?\s*"
    r"(cleared|not\s+cleared|valid|expired|cancelled|barred)"
)
_ISSUED_BY_RE = re.compile(
    r"(?i)(?:issued\s+by|issuing\s+(?:body|authority))\s*[:\-|]?\s*"
    r"([A-Z][A-Za-z0-9'&\- ]{2,80}?)(?=\s+(?:Date|Expiry|Outcome|Registration)|$)"
)
_EXPIRY_RE = re.compile(
    r"(?:(?P<year_before>[0-9]{4})\s+)?EXPIRY\s+DAT[EI]?\s*[:\-|]?\s*"
    r"(?P<day_mon>[0-9]{1,2}\s+[A-Za-z]{3,9})(?:\s+(?P<year_after>[0-9]{4}))?",
    re.IGNORECASE,
)


def extract_wwcc_fields(
    text: str,
    source_page: int | None = 1,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    spec = get_document_type("wwcc")
    keys = list(spec.fields.keys()) if spec else [
        "full_name",
        "date_of_birth",
        "document_number",
        "issue_date",
        "expiry_date",
        "state_or_territory",
        "country",
        "status_outcome",
        "issuing_body",
    ]
    fields = empty_fields(keys, source_page=source_page)
    warnings: list[WarningItem] = []
    normalized = re.sub(r"\s+", " ", text).strip()

    name_match = _NAME_RE.search(normalized)
    if name_match:
        raw = name_match.group(1)
        parts = []
        for part in raw.split():
            if part.upper() in _NAME_STOPWORDS:
                break
            parts.append(part)
        raw_name = " ".join(parts)
        fields["full_name"] = field(
            normalise_person_name(raw_name),
            raw_text=raw_name,
            confidence=0.85,
            source_page=source_page,
        )

    dob_match = _DOB_RE.search(normalized)
    if dob_match:
        iso, date_warnings = normalise_date(dob_match.group(1))
        for code in date_warnings:
            warnings.append(
                WarningItem(code=code, field="date_of_birth", message=code)
            )
        fields["date_of_birth"] = field(
            iso,
            raw_text=dob_match.group(1),
            confidence=0.85 if iso else 0.3,
            source_page=source_page,
        )

    notice_match = _NOTICE_RE.search(normalized)
    token_match = _WWC_TOKEN_RE.search(normalized)
    raw_number = notice_match.group(1) if notice_match else None
    token_number = token_match.group(1) if token_match else None
    # Prefer digit-bearing card tokens over label spills (e.g. "Northern").
    if token_number and (
        not raw_number
        or not any(ch.isdigit() for ch in raw_number)
        or (any(ch.isdigit() for ch in token_number) and len(token_number) >= 6)
    ):
        raw_number = token_number
    if raw_number and not re.fullmatch(
        r"(?i)tasmania|victoria|queensland|australia|northern|nsw|vic|qld|wa|sa|nt|act",
        raw_number,
    ):
        fields["document_number"] = field(
            normalise_document_number(raw_number),
            raw_text=raw_number,
            confidence=0.9,
            source_page=source_page,
        )

    expiry_match = _EXPIRY_RE.search(normalized)
    if expiry_match:
        day_mon = expiry_match.group("day_mon").strip()
        year = expiry_match.group("year_after") or expiry_match.group("year_before")
        raw = f"{day_mon} {year}".strip() if year else day_mon
        iso, date_warnings = normalise_date(raw)
        for code in date_warnings:
            warnings.append(WarningItem(code=code, field="expiry_date", message=code))
        fields["expiry_date"] = field(
            iso,
            raw_text=raw,
            confidence=0.85 if iso else 0.4,
            source_page=source_page,
        )

    lower = normalized.lower()
    for pattern, state_code in _STATE_PATTERNS:
        if re.search(pattern, lower, flags=re.IGNORECASE):
            fields["state_or_territory"] = field(
                normalise_state_or_territory(state_code),
                raw_text=state_code,
                confidence=0.8,
                source_page=source_page,
            )
            fields["country"] = field(
                "Australia",
                raw_text="Australia",
                confidence=0.9,
                source_page=source_page,
            )
            break

    if fields["country"].value is None and "working with children" in lower:
        fields["country"] = field(
            "Australia",
            raw_text="Australia",
            confidence=0.7,
            source_page=source_page,
        )

    outcome = _OUTCOME_RE.search(normalized)
    if outcome and "status_outcome" in fields:
        raw_out = outcome.group(1).strip()
        fields["status_outcome"] = field(
            raw_out.lower().replace(" ", "_"),
            raw_text=raw_out,
            confidence=0.85,
            source_page=source_page,
        )
        if "outcome" in fields:
            fields["outcome"] = field(
                raw_out.title() if raw_out.lower() == "cleared" else raw_out,
                raw_text=raw_out,
                confidence=0.85,
                source_page=source_page,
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


def missing_field_warnings(fields: dict[str, ExtractedField]) -> list[WarningItem]:
    required = ["full_name", "document_number", "expiry_date"]
    out: list[WarningItem] = []
    for key in required:
        item = fields.get(key)
        if item is None or item.value is None:
            out.append(
                WarningItem(
                    code="FIELD_MISSING",
                    field=key,
                    message=f"Required field missing: {key}",
                )
            )
    return out
