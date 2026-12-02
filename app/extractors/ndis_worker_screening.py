"""NDIS Worker Screening Check field extractor (registry-aligned)."""

from __future__ import annotations

import re

from app.extractors.base import empty_fields, field
from app.normalisers.dates import normalise_date
from app.normalisers.enums import normalise_state_or_territory
from app.normalisers.names import normalise_person_name
from app.normalisers.numbers import normalise_document_number
from app.registry.loader import get_document_type
from app.schemas.common import ExtractedField, WarningItem

# Optional "is" / "=" / ":" between label and value (letter style: "ID is: 71142831").
_SEP = r"(?:\s+is)?\s*[:\-|=]?\s*"

_DATE = (
    r"([0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{2,4}|"
    r"[0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{2,4}|"
    r"[0-9]{4}-[0-9]{2}-[0-9]{2})"
)

_ID_TOKEN = r"([A-Z]{0,6}[- ]?\d{6,12}|[A-Z0-9]{6,16})"

_STATE_PATTERNS: list[tuple[str, str]] = [
    (r"\bdotdirect\b|\bwestern\s+australia\b|\bwa\b", "WA"),
    (r"\bnew\s+south\s+wales\b|\bnsw\b", "NSW"),
    (r"\bvictoria\b|\bvic\b", "VIC"),
    (r"\bqueensland\b|\bqld\b", "QLD"),
    (r"\bsouth\s+australia\b|\bsa\b", "SA"),
    (r"\btasmania\b|\btas\b", "TAS"),
    (r"\bnorthern\s+territory\b|\bnt\b", "NT"),
    # Avoid matching legislation "Act 2020" — require full ACT name or "A.C.T."
    (r"\baustralian\s+capital\s+territory\b|\ba\.c\.t\.\b", "ACT"),
]

_NAME_STOPWORDS = {
    "DATE",
    "OF",
    "BIRTH",
    "DOB",
    "CLEARANCE",
    "NUMBER",
    "APPLICATION",
    "STATUS",
    "OUTCOME",
    "EXPIRY",
    "VALID",
    "UNTIL",
    "ISSUED",
    "ISSUE",
    "CHECK",
    "ID",
    "ELIGIBLE",
    "YOUR",
    "HAS",
    "BEEN",
    "APPROVED",
}

# Salutation is case-insensitive; name tokens stay ALL-CAPS (letter style).
_DEAR_NAME_RE = re.compile(
    r"(?i:\bdear\s+(?:miss|ms|mrs|mr|mx|dr)\.?\s+)"
    r"([A-Z]{2,}(?:\s+[A-Z]{2,}){1,5})\b"
)
_LABEL_NAME_RE = re.compile(
    r"(?:applicant\s+name|worker\s+name|full\s+name|\bname)\s*[:\-|]?\s*"
    r"([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,5})",
    re.IGNORECASE,
)
_DOB_RE = re.compile(
    rf"(?:date\s+of\s+birth|\bdob\b){_SEP}{_DATE}",
    re.IGNORECASE,
)
_SCREENING_ID_RE = re.compile(
    r"(?:"
    r"your\s*worker\s+screening\s+(?:check\s+)?(?:id|number|no\.?|#)|"
    r"worker\s+screening\s+(?:check\s+)?(?:id|number|no\.?|#)|"
    r"screening\s+(?:check\s+)?(?:id|number|no\.?|#)|"
    r"clearance\s+(?:number|no\.?|#|id)|"
    r"check\s+(?:number|no\.?|#)"
    rf"){_SEP}{_ID_TOKEN}",
    re.IGNORECASE,
)
_APPLICATION_ID_RE = re.compile(
    r"(?:"
    r"your\s*application\s+(?:id|number|no\.?|#)|"
    r"application\s+(?:id|number|no\.?|#)|"
    r"applicant\s+(?:id|number|no\.?|#)|"
    r"app(?:lication)?\s*(?:id|no\.?|#)"
    rf"){_SEP}{_ID_TOKEN}",
    re.IGNORECASE,
)
_NDIS_TOKEN_RE = re.compile(r"\b(NDIS[- ]?[A-Z0-9]*\d[A-Z0-9]*)\b", re.IGNORECASE)
_EIGHT_DIGIT_RE = re.compile(r"\b(\d{8})\b")
_ISSUE_RE = re.compile(
    rf"(?:date\s+of\s+issue|issue\s+date|issued(?:\s+on)?|decision\s+date){_SEP}{_DATE}",
    re.IGNORECASE,
)
_LETTER_DATE_RE = re.compile(rf"^{_DATE}\b", re.IGNORECASE)
_EXPIRY_RE = re.compile(
    r"(?:"
    r"your\s*expiry\s+date|"
    r"outcome\s+expiry\s+date|"
    r"expiry\s+date|"
    r"expires?(?:\s+on)?|"
    r"valid\s+until|"
    r"valid\s+to|"
    r"valid\s+through"
    rf"){_SEP}{_DATE}",
    re.IGNORECASE,
)
_ISSUED_BY_RE = re.compile(
    r"(?:issued\s+by|issuing\s+(?:body|authority))\s*[:\-|]?\s*"
    r"([A-Za-z0-9 ,&\-]{8,80})",
    re.IGNORECASE,
)
_ELIGIBLE_RE = re.compile(
    rf"eligible\s+to\s+work{_SEP}(yes|no|y|n)\b",
    re.IGNORECASE,
)


def extract_ndis_worker_screening_fields(
    text: str,
    source_page: int | None = 1,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    spec = get_document_type("ndis_worker_screening")
    keys = list(spec.fields.keys()) if spec else [
        "full_name",
        "date_of_birth",
        "worker_screening_id",
        "document_number",
        "application_number",
        "status_outcome",
        "issue_date",
        "expiry_date",
        "issuing_body",
        "state_or_territory",
        "country",
        "eligible_to_work",
    ]
    fields = empty_fields(keys, source_page=source_page)
    warnings: list[WarningItem] = []
    # Glue common PDF/OCR joins: "YourWorker", "YourApplication".
    cleaned = re.sub(
        r"(?i)\b(your)(worker|application|expiry)\b",
        r"\1 \2",
        text,
    )
    normalized = re.sub(r"\s+", " ", cleaned).strip()
    lower = normalized.lower()

    raw_name = _extract_name(normalized)
    if raw_name:
        fields["full_name"] = field(
            normalise_person_name(raw_name),
            raw_text=raw_name,
            confidence=0.9,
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

    screening_raw = _first_group(_SCREENING_ID_RE, normalized)
    application_raw = _first_group(_APPLICATION_ID_RE, normalized)

    if (
        screening_raw
        and application_raw
        and normalise_document_number(screening_raw)
        == normalise_document_number(application_raw)
    ):
        application_raw = None

    if screening_raw is None:
        ndis_token = _NDIS_TOKEN_RE.search(normalized)
        if ndis_token:
            screening_raw = ndis_token.group(1)
        elif application_raw is None:
            eight = _EIGHT_DIGIT_RE.search(normalized)
            if eight and ("clear" in lower or "screening" in lower or "approved" in lower):
                screening_raw = eight.group(1)

    if screening_raw:
        screening_value = normalise_document_number(screening_raw)
        fields["worker_screening_id"] = field(
            screening_value,
            raw_text=screening_raw,
            confidence=0.92,
            source_page=source_page,
        )
        # Mirror for generic clients; not the semantic NDIS field name.
        fields["document_number"] = field(
            screening_value,
            raw_text=screening_raw,
            confidence=0.92,
            source_page=source_page,
            derived=True,
        )

    if application_raw:
        fields["application_number"] = field(
            normalise_document_number(application_raw),
            raw_text=application_raw,
            confidence=0.9,
            source_page=source_page,
        )

    issue_match = _ISSUE_RE.search(normalized)
    if not issue_match:
        issue_match = _LETTER_DATE_RE.search(normalized)
    if issue_match:
        iso, date_warnings = normalise_date(issue_match.group(1))
        for code in date_warnings:
            warnings.append(WarningItem(code=code, field="issue_date", message=code))
        fields["issue_date"] = field(
            iso,
            raw_text=issue_match.group(1),
            confidence=0.85 if iso else 0.35,
            source_page=source_page,
        )

    expiry_match = _EXPIRY_RE.search(normalized)
    if expiry_match:
        iso, date_warnings = normalise_date(expiry_match.group(1))
        for code in date_warnings:
            warnings.append(WarningItem(code=code, field="expiry_date", message=code))
        fields["expiry_date"] = field(
            iso,
            raw_text=expiry_match.group(1),
            confidence=0.9 if iso else 0.35,
            source_page=source_page,
        )

    status_value, status_raw, status_conf = _normalise_status(lower)
    fields["status_outcome"] = field(
        status_value,
        raw_text=status_raw,
        confidence=status_conf,
        source_page=source_page,
    )
    if status_value == "excluded":
        warnings.append(
            WarningItem(
                code="EXCLUDED_OR_ADVERSE_OUTCOME",
                field="status_outcome",
                message="Adverse screening outcome — manual review required",
            )
        )

    body = _extract_issuing_body(lower, normalized)
    if body:
        fields["issuing_body"] = field(
            body,
            raw_text=body,
            confidence=0.85,
            source_page=source_page,
        )

    for pattern, state_code in _STATE_PATTERNS:
        if re.search(pattern, lower, flags=re.IGNORECASE):
            fields["state_or_territory"] = field(
                normalise_state_or_territory(state_code),
                raw_text=state_code,
                confidence=0.85,
                source_page=source_page,
            )
            break

    if "ndis" in lower or "worker screening" in lower:
        fields["country"] = field(
            "Australia",
            raw_text="Australia",
            confidence=0.9,
            source_page=source_page,
            derived=True,  # inferred from NDIS AU scheme, not OCR span
        )

    eligible_match = _ELIGIBLE_RE.search(normalized)
    if eligible_match:
        yes = eligible_match.group(1).lower() in {"yes", "y"}
        value = "yes" if yes else "no"
        fields["eligible_to_work"] = field(
            value,
            raw_text=eligible_match.group(1),
            confidence=0.85,
            source_page=source_page,
        )

    return fields, warnings


def _extract_name(normalized: str) -> str | None:
    dear = _DEAR_NAME_RE.search(normalized)
    if dear:
        return dear.group(1).strip()

    label = _LABEL_NAME_RE.search(normalized)
    if not label:
        return None
    parts: list[str] = []
    for part in label.group(1).split():
        if part.upper() in _NAME_STOPWORDS:
            break
        parts.append(part)
    return " ".join(parts) or None


def _extract_issuing_body(lower: str, normalized: str) -> str | None:
    if "ndis worker screening unit" in lower:
        return "NDIS Worker Screening Unit"
    if "ndis quality and safeguards commission" in lower:
        return "NDIS Quality and Safeguards Commission"
    issued = _ISSUED_BY_RE.search(normalized)
    if not issued:
        return None
    body = issued.group(1).strip(" :-|,")
    body = re.split(
        r"\b(?:new south wales|victoria|queensland|western australia|"
        r"date|status|expiry|under the|you are)\b",
        body,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0].strip(" ,-")
    if len(body) < 8 or "criminal record" in body.lower():
        return None
    return body


def _first_group(pattern: re.Pattern[str], text: str) -> str | None:
    match = pattern.search(text)
    if not match:
        return None
    return match.group(1).strip()


def _normalise_status(lower: str) -> tuple[str, str | None, float]:
    if re.search(r"\b(excluded|exclusion|barred|interim\s+bar)\b", lower):
        return "excluded", "excluded", 0.9
    if re.search(r"\binterim\b", lower):
        return "interim", "interim", 0.85
    if re.search(r"\b(pending|in\s+progress|under\s+assessment)\b", lower):
        return "pending", "pending", 0.85
    if re.search(
        r"\b(cleared|clearance|clear|has\s+been\s+approved|approved)\b",
        lower,
    ):
        return "cleared", "cleared", 0.9
    return "unknown", None, 0.4
