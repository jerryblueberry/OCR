"""National / AFP Digital Police Certificate extractor."""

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
_DATE_BODY = (
    r"[0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{2,4}|"
    r"[A-Za-z]{3,9}\s+[0-9]{1,2},?\s+[0-9]{2,4}|"
    r"[0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{2,4}|"
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
)
_DATE = rf"({_DATE_BODY})"
_DATE_NC = rf"(?:{_DATE_BODY})"

_AFP_REF_RE = re.compile(
    rf"(?i)(?:AFP\s+Ref|AFP\s+Reference){_SEP}([A-Z0-9\-]+)"
)
_CLIENT_REF_RE = re.compile(
    r"(?i)(?:Client\s+Ref|Client\s+Reference)\s*[:\-|=]?\s*"
    r"(?!([0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{2,4}))"  # not a date
    r"([A-Z0-9\-]{3,24})?"
)
_CERT_NUMBER_RE = re.compile(
    r"(?i)(?:certificate\s+(?:number|no\.?|#)|application\s+(?:number|no\.?|#)|"
    r"reference\s+(?:number|no\.?|#)|check\s+(?:number|no\.?|#))"
    rf"{_SEP}([A-Z0-9\-]+)"
)
_LABEL_NAME_RE = re.compile(
    r"(?i)(?:applicant\s+name|subject\s+name|full\s+name|\bname)\s*[:\-|]?\s*"
    r"([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){1,5})"
)
# "KALUI, Grace Mwangi born on 14 March 1990"
_SURNAME_FIRST_RE = re.compile(
    r"\b([A-Z][A-Za-z'\-]{1,40}),\s*"
    r"([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,4})\s+"
    rf"(?:born\s+on|dob|date\s+of\s+birth){_SEP}?{_DATE}",
    re.IGNORECASE,
)
_HEADER_NAME_RE = re.compile(
    r"(?i)(?:AFP\s+Ref\s*:\s*[A-Z0-9\-]+\s+|Client\s+Ref\s*:\s*)?"
    + _DATE_NC
    + r"\s+([A-Z]{2,}(?:\s+[A-Z]{2,}){1,5})\s+"
    r"(?:\d{1,4}\s+[A-Z]|\d{1,4}\s+[A-Za-z])",  # followed by street address
)
_SIMPLE_HEADER_NAME_RE = re.compile(
    r"(?i)" + _DATE_NC + r"\s+([A-Z]{2,}(?:\s+[A-Z]{2,}){1,5})\s+\d{1,4}\s+"
)
_DOB_RE = re.compile(
    rf"(?i)(?:date\s+of\s+birth|\bdob\b|born\s+on){_SEP}{_DATE}"
)
_ISSUE_RE = re.compile(
    rf"(?i)(?:date\s+of\s+issue|issue\s+date|issued(?:\s+on)?){_SEP}{_DATE}"
)
_AS_AT_RE = re.compile(rf"(?i)as\s+at{_SEP}{_DATE}")
_STREET_TYPE = (
    r"(?:Street|St|Road|Rd|Drive|Dr|Avenue|Ave|Court|Ct|Place|Pl|"
    r"Way|Crescent|Cres|Parade|Pde|Close|Cl|Lane|Ln|Terrace|Tce|"
    r"Boulevard|Blvd|Highway|Hwy|Circuit|Cct)"
)
_ADDRESS_RE = re.compile(
    r"\b(\d{1,5}\s+[A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,3}\s+"
    + _STREET_TYPE
    + r")\s+"
    r"([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,2})\s+"
    r"(NSW|VIC|QLD|WA|SA|TAS|NT|ACT)\s+"
    r"(\d{4})\b",
    re.IGNORECASE,
)
_PURPOSE_RE = re.compile(
    r"(?i)("
    r"Care\s+of\s+Intellectually\s+Disabled\s+Persons|"
    r"Aged\s+Care|"
    r"Child\s*[-\s]*Related\s+Employment|"
    r"Employment|"
    r"Visa\s*/?\s*Immigration|"
    r"Probity|"
    r"Volunteer"
    r")"
)
_CHECK_TYPE_RE = re.compile(
    r"(?i)\b(Name\s+Check\s+Only|Fingerprint\s+Check|Standard\s+Check)\b"
)


def extract_police_check_fields(
    text: str,
    source_page: int | None = 1,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    spec = get_document_type("police_check")
    keys = list(spec.fields.keys()) if spec else [
        "full_name",
        "date_of_birth",
        "document_number",
        "afp_reference",
        "client_reference",
        "issue_date",
        "as_at_date",
        "issuing_body",
        "result_summary",
        "check_purpose",
        "check_type",
        "residential_address",
        "state_or_territory",
        "country",
    ]
    fields = empty_fields(keys, source_page=source_page)
    warnings: list[WarningItem] = []
    normalized = re.sub(r"\s+", " ", text).strip()
    lower = normalized.lower()

    # --- References ---
    afp_raw = _first(_AFP_REF_RE, normalized)
    if afp_raw:
        # Keep alphanumeric including trailing letters (e.g. 12082702PC).
        afp_value = re.sub(r"[^A-Z0-9]", "", afp_raw.upper())
        fields["afp_reference"] = field(
            afp_value,
            raw_text=afp_raw,
            confidence=0.95,
            source_page=source_page,
        )
        fields["document_number"] = field(
            afp_value,
            raw_text=afp_raw,
            confidence=0.95,
            source_page=source_page,
            derived=True,
        )

    client_match = _CLIENT_REF_RE.search(normalized)
    client_raw = client_match.group(2) if client_match else None
    if client_raw:
        client_raw = client_raw.strip()
        if client_raw.lower() not in {"name", "this", "care"} and not client_raw.isdigit():
            fields["client_reference"] = field(
                normalise_document_number(client_raw) or client_raw.upper(),
                raw_text=client_raw,
                confidence=0.8,
                source_page=source_page,
            )

    if fields["document_number"].value is None:
        cert_raw = _first(_CERT_NUMBER_RE, normalized)
        if cert_raw:
            fields["document_number"] = field(
                normalise_document_number(cert_raw) or cert_raw.upper(),
                raw_text=cert_raw,
                confidence=0.9,
                source_page=source_page,
            )

    # --- Name + DOB (AFP body line is most reliable) ---
    surname_first = _SURNAME_FIRST_RE.search(normalized)
    if surname_first:
        surname = surname_first.group(1).strip()
        given = surname_first.group(2).strip()
        raw_name = f"{given} {surname}"
        fields["full_name"] = field(
            normalise_person_name(raw_name),
            raw_text=f"{surname}, {given}",
            confidence=0.95,
            source_page=source_page,
        )
        iso, date_warnings = normalise_date(surname_first.group(3))
        for code in date_warnings:
            warnings.append(
                WarningItem(code=code, field="date_of_birth", message=code)
            )
        fields["date_of_birth"] = field(
            iso,
            raw_text=surname_first.group(3),
            confidence=0.95 if iso else 0.35,
            source_page=source_page,
        )

    if fields["full_name"].value is None:
        header = _SIMPLE_HEADER_NAME_RE.search(normalized) or _HEADER_NAME_RE.search(
            normalized
        )
        if header:
            raw_name = header.group(1).strip()
            if _looks_like_person_name(raw_name):
                fields["full_name"] = field(
                    normalise_person_name(raw_name),
                    raw_text=raw_name,
                    confidence=0.85,
                    source_page=source_page,
                )
        else:
            label = _LABEL_NAME_RE.search(normalized)
            if label:
                raw_name = label.group(1).strip()
                # Stop before common trailing words.
                raw_name = re.split(
                    r"\b(?:Date|DOB|Certificate|Result|Born)\b",
                    raw_name,
                    maxsplit=1,
                )[0].strip()
                if _looks_like_person_name(raw_name):
                    fields["full_name"] = field(
                        normalise_person_name(raw_name),
                        raw_text=raw_name,
                        confidence=0.85,
                        source_page=source_page,
                    )

    if fields["date_of_birth"].value is None:
        dob = _DOB_RE.search(normalized)
        if dob:
            iso, date_warnings = normalise_date(dob.group(1))
            for code in date_warnings:
                warnings.append(
                    WarningItem(code=code, field="date_of_birth", message=code)
                )
            fields["date_of_birth"] = field(
                iso,
                raw_text=dob.group(1),
                confidence=0.9 if iso else 0.35,
                source_page=source_page,
            )

    # --- Dates ---
    as_at = _AS_AT_RE.search(normalized)
    if as_at:
        iso, date_warnings = normalise_date(as_at.group(1))
        for code in date_warnings:
            warnings.append(WarningItem(code=code, field="as_at_date", message=code))
        fields["as_at_date"] = field(
            iso,
            raw_text=as_at.group(1),
            confidence=0.92 if iso else 0.35,
            source_page=source_page,
        )
        fields["issue_date"] = field(
            iso,
            raw_text=as_at.group(1),
            confidence=0.9 if iso else 0.35,
            source_page=source_page,
            derived=True,
        )

    if fields["issue_date"].value is None:
        issue = _ISSUE_RE.search(normalized)
        if issue:
            iso, date_warnings = normalise_date(issue.group(1))
            for code in date_warnings:
                warnings.append(
                    WarningItem(code=code, field="issue_date", message=code)
                )
            fields["issue_date"] = field(
                iso,
                raw_text=issue.group(1),
                confidence=0.9 if iso else 0.35,
                source_page=source_page,
            )
        else:
            # Letter-style date near top after AFP Ref (first date on certificate).
            top_date = re.search(
                rf"(?i)AFP\s+Ref[^\n]{{0,80}}?{_DATE}",
                normalized,
            )
            if not top_date:
                top_date = re.search(_DATE, normalized)
            if top_date:
                iso, date_warnings = normalise_date(top_date.group(1))
                for code in date_warnings:
                    warnings.append(
                        WarningItem(code=code, field="issue_date", message=code)
                    )
                fields["issue_date"] = field(
                    iso,
                    raw_text=top_date.group(1),
                    confidence=0.75 if iso else 0.3,
                    source_page=source_page,
                )

    # --- Result ---
    result_value, result_raw, result_conf = _normalise_result(lower)
    fields["result_summary"] = field(
        result_value,
        raw_text=result_raw,
        confidence=result_conf,
        source_page=source_page,
    )
    if result_value == "disclosable_outcomes":
        warnings.append(
            WarningItem(
                code="EXCLUDED_OR_ADVERSE_OUTCOME",
                field="result_summary",
                message="Disclosable outcomes present — manual review required",
            )
        )

    purpose = _PURPOSE_RE.search(normalized)
    if purpose:
        fields["check_purpose"] = field(
            re.sub(r"\s+", " ", purpose.group(1)).strip(),
            raw_text=purpose.group(1),
            confidence=0.9,
            source_page=source_page,
        )

    check_type = _CHECK_TYPE_RE.search(normalized)
    if check_type:
        raw_ct = re.sub(r"\s+", " ", check_type.group(1)).strip()
        value_ct = (
            "Name Check Only"
            if "name check" in raw_ct.lower()
            else raw_ct
        )
        fields["check_type"] = field(
            value_ct,
            raw_text=raw_ct,
            confidence=0.9,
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
        full_addr = f"{street.title()}, {suburb.title()} {state} {postcode}"
        fields["residential_address"] = field(
            full_addr,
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

    if "australian federal police" in lower or re.search(r"\bafp\b", lower):
        fields["issuing_body"] = field(
            "Australian Federal Police",
            raw_text="Australian Federal Police",
            confidence=0.95,
            source_page=source_page,
        )
    elif "australian criminal intelligence commission" in lower or "acic" in lower:
        fields["issuing_body"] = field(
            "Australian Criminal Intelligence Commission",
            raw_text="Australian Criminal Intelligence Commission",
            confidence=0.9,
            source_page=source_page,
        )

    if "police" in lower or "afp" in lower:
        fields["country"] = field(
            "Australia",
            raw_text="Australia",
            confidence=0.9,
            source_page=source_page,
        )

    return fields, warnings


def _normalise_result(lower: str) -> tuple[str, str | None, float]:
    if re.search(r"no\s+disclosable\s+court\s+outcomes|no\s+disclosable", lower):
        return "no_disclosable_court_outcomes", "no disclosable court outcomes", 0.95
    if re.search(r"disclosable\s+court\s+outcomes|\bdisclosable\b", lower):
        return "disclosable_outcomes", "disclosable court outcomes", 0.9
    return "unknown", None, 0.4


def _looks_like_person_name(raw: str) -> bool:
    tokens = raw.split()
    if len(tokens) < 2 or len(tokens) > 6:
        return False
    blob = raw.lower()
    blocked = (
        "police",
        "certificate",
        "federal",
        "australia",
        "criminal",
        "records",
        "name check",
        "care of",
        "disclosable",
        "canberra",
    )
    return not any(b in blob for b in blocked)


def _first(pattern: re.Pattern[str], text: str) -> str | None:
    match = pattern.search(text)
    if not match:
        return None
    return match.group(1).strip()
