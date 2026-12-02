"""Type-agnostic discovery of essential fields for any onboarding document."""

from __future__ import annotations

import re
from typing import Any

from app.extractors.base import field
from app.normalisers.dates import normalise_date
from app.normalisers.enums import normalise_state_or_territory
from app.normalisers.names import normalise_person_name
from app.schemas.common import ExtractedField

_DATE_PAT = re.compile(
    r"([0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{2,4}|"
    r"[A-Za-z]{3,9}\s+[0-9]{1,2},?\s+[0-9]{2,4}|"
    r"[0-9]{1,2}[\/\-.][0-9]{1,2}[\/\-.][0-9]{2,4}|"
    r"[0-9]{4}-[0-9]{2}-[0-9]{2})"
)

_LABEL_DATE_ROLES: list[tuple[str, str]] = [
    (r"date\s+of\s+birth|\bdob\b|born\s+on", "dob"),
    (r"date\s+of\s+expiry|expiry\s+date|expires?(?:\s+on)?|valid\s+until|valid\s+to|length\s+of\s+stay", "expiry"),
    (r"date\s+of\s+issue|issue\s+date|issued(?:\s+on)?|date\s+of\s+grant|grant\s+date|completion\s+date|date\s+of\s+completion|as\s+at", "issue"),
    (r"period\s+of\s+insurance|policy\s+period", "period"),
]

_NAME_LABEL_RE = re.compile(
    r"(?i)(?:applicant\s+name|worker\s+name|full\s+name|policyholder|insured|"
    r"this\s+certifies\s+that|awarded\s+to|presented\s+to|name\s+of)\s*[:\-]?\s*"
    r"((?:Mrs|Mr|Ms|Miss|Mx|Dr)\.?\s+)?"
    # Prefer capitalised name tokens; stop before lowercase verbs like "completed".
    r"([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){1,5})(?=\s+[a-z]|\s*$|[.,;:])"
)
_DEAR_NAME_RE = re.compile(
    r"(?i:\bdear\s+(?:miss|ms|mrs|mr|mx|dr)\.?\s+)"
    r"([A-Z]{2,}(?:\s+[A-Z]{2,}){1,5})\b"
)
_ID_LABEL_RE = re.compile(
    r"(?i)("
    r"policy\s+number|certificate\s+number|licence\s+number|license\s+number|"
    r"clearance\s+number|application\s+(?:number|id)|worker\s+screening\s+id|"
    r"afp\s+ref|visa\s+grant\s+number|reference\s+number|document\s+number|"
    r"registration\s+number|\brego\b|passport\s+number|national\s+id"
    r")\s*[:\-|=]?\s*([A-Z0-9][A-Z0-9\- ]{4,24})"
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"\b(?:\+?61|0)[\d\s\-]{8,14}\b")
_MONEY_RE = re.compile(
    r"\$\s*[0-9]{1,3}(?:,[0-9]{3})*(?:\.[0-9]{2})?(?:\s*million)?|"
    r"\$\s*[0-9]+(?:\.[0-9]{2})?\s*million",
    re.IGNORECASE,
)


def discover_essentials(
    text: str,
    *,
    source_page: int | None = 1,
) -> tuple[dict[str, ExtractedField], dict[str, Any]]:
    """
    Scan free text for essential onboarding signals.

    Returns:
      - fields: sparse ExtractedField map (full_name, dates, document_number, …)
      - extras: richer discovery payload for UI / review
    """
    normalized = re.sub(r"\s+", " ", text).strip()
    lower = normalized.lower()
    fields: dict[str, ExtractedField] = {}
    extras: dict[str, Any] = {
        "dates": [],
        "candidate_names": [],
        "id_tokens": [],
        "emails": [],
        "phones": [],
        "amounts": [],
    }

    # --- Dates with role inference ---
    dated_spans: list[tuple[int, int]] = []
    for role_pat, role in _LABEL_DATE_ROLES:
        for match in re.finditer(
            rf"(?i)(?:{role_pat})\s*[:\-|=]?\s*{_DATE_PAT.pattern}",
            normalized,
        ):
            raw = match.group(1)
            iso, _ = normalise_date(raw)
            if not iso:
                continue
            dated_spans.append(match.span())
            mapped_role = "issue" if role == "period" else role
            extras["dates"].append(
                {
                    "value": iso,
                    "role": mapped_role,
                    "raw_text": raw,
                    "confidence": 0.8,
                }
            )
            _assign_date_field(fields, mapped_role, iso, raw, source_page)

    # Period ranges: start - end
    for match in re.finditer(
        rf"(?i)(?:period\s+of\s+insurance|policy\s+period)\s*[:\-|=]?\s*"
        rf"{_DATE_PAT.pattern}\s*(?:[-–—]|to)\s*{_DATE_PAT.pattern}",
        normalized,
    ):
        start_raw, end_raw = match.group(1), match.group(2)
        start_iso, _ = normalise_date(start_raw)
        end_iso, _ = normalise_date(end_raw)
        dated_spans.append(match.span())
        if start_iso:
            extras["dates"].append(
                {"value": start_iso, "role": "issue", "raw_text": start_raw, "confidence": 0.85}
            )
            _assign_date_field(fields, "issue", start_iso, start_raw, source_page)
        if end_iso:
            extras["dates"].append(
                {"value": end_iso, "role": "expiry", "raw_text": end_raw, "confidence": 0.85}
            )
            _assign_date_field(fields, "expiry", end_iso, end_raw, source_page)

    # Unlabelled dates → other
    for match in _DATE_PAT.finditer(normalized):
        if any(start <= match.start() < end for start, end in dated_spans):
            continue
        raw = match.group(1)
        iso, _ = normalise_date(raw)
        if not iso:
            continue
        # Skip if already captured
        if any(d["value"] == iso for d in extras["dates"]):
            continue
        extras["dates"].append(
            {"value": iso, "role": "other", "raw_text": raw, "confidence": 0.45}
        )

    # --- Names ---
    for match in _NAME_LABEL_RE.finditer(normalized):
        title = match.group(1) or ""
        raw = f"{title}{match.group(2)}".strip()
        raw = re.split(
            r"\b(?:Date|DOB|Certificate|Status|Policy|Completed|Has|Workplace)\b",
            raw,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0].strip()
        value = normalise_person_name(raw)
        if not value or not _looks_like_name(value):
            continue
        extras["candidate_names"].append(
            {"value": value, "raw_text": raw, "confidence": 0.8, "source": "label"}
        )
        if "full_name" not in fields:
            fields["full_name"] = field(
                value, raw_text=raw, confidence=0.8, source_page=source_page
            )

    dear = _DEAR_NAME_RE.search(normalized)
    if dear:
        raw = dear.group(1)
        value = normalise_person_name(raw)
        if value and _looks_like_name(value):
            extras["candidate_names"].append(
                {"value": value, "raw_text": raw, "confidence": 0.85, "source": "dear"}
            )
            if "full_name" not in fields:
                fields["full_name"] = field(
                    value, raw_text=raw, confidence=0.85, source_page=source_page
                )

    # --- ID-like tokens ---
    for match in _ID_LABEL_RE.finditer(normalized):
        label = re.sub(r"\s+", " ", match.group(1)).strip().lower()
        token = re.sub(r"\s+", " ", match.group(2)).strip()
        token = re.split(r"\b(?:Date|Period|Name|Status|Type|Year)\b", token, maxsplit=1)[0]
        token = token.strip(" :-")
        if len(re.sub(r"[^A-Za-z0-9]", "", token)) < 5:
            continue
        extras["id_tokens"].append(
            {
                "value": re.sub(r"[^A-Z0-9]", "", token.upper()) or token.upper(),
                "raw_text": token,
                "label": label,
                "confidence": 0.75,
            }
        )
        if "document_number" not in fields:
            fields["document_number"] = field(
                re.sub(r"[^A-Z0-9]", "", token.upper()) or token.upper(),
                raw_text=token,
                confidence=0.7,
                source_page=source_page,
            )

    # --- Contact / money (extras only; avoid PII amplification in fields) ---
    for email in _EMAIL_RE.findall(normalized):
        extras["emails"].append(email)
    for phone in _PHONE_RE.findall(normalized):
        cleaned = re.sub(r"\s+", " ", phone).strip()
        if cleaned not in extras["phones"]:
            extras["phones"].append(cleaned)
    for money in _MONEY_RE.findall(normalized):
        amount = re.sub(r"\s+", " ", money).strip()
        if amount not in extras["amounts"]:
            extras["amounts"].append(amount)

    state = normalise_state_or_territory(normalized)
    if state:
        fields["state_or_territory"] = field(
            state, raw_text=state, confidence=0.6, source_page=source_page
        )

    if any(
        token in lower
        for token in (
            "australia",
            "ndis",
            "afp",
            "home affairs",
            "western australia",
            "new south wales",
        )
    ):
        fields["country"] = field(
            "Australia", raw_text="Australia", confidence=0.7, source_page=source_page
        )

    # Cap list sizes for response hygiene
    extras["dates"] = extras["dates"][:12]
    extras["candidate_names"] = extras["candidate_names"][:5]
    extras["id_tokens"] = extras["id_tokens"][:10]
    extras["emails"] = extras["emails"][:5]
    extras["phones"] = extras["phones"][:5]
    extras["amounts"] = extras["amounts"][:8]

    return fields, extras


def merge_discovered_into_fields(
    primary: dict[str, ExtractedField],
    discovered: dict[str, ExtractedField],
) -> dict[str, ExtractedField]:
    """Fill gaps only — never overwrite a specialised extractor value."""
    out = dict(primary)
    for key, item in discovered.items():
        if item.value is None:
            continue
        existing = out.get(key)
        if existing is None or existing.value is None:
            # Slightly lower confidence to show it came from discovery fill.
            out[key] = field(
                item.value,
                raw_text=item.raw_text,
                confidence=min(item.confidence or 0.5, 0.72),
                source_page=item.source_page,
                derived=True,
            )
    return out


def _assign_date_field(
    fields: dict[str, ExtractedField],
    role: str,
    iso: str,
    raw: str,
    source_page: int | None,
) -> None:
    key_map = {
        "dob": "date_of_birth",
        "expiry": "expiry_date",
        "issue": "issue_date",
        "period": "issue_date",
    }
    key = key_map.get(role)
    if not key or key in fields:
        return
    fields[key] = field(iso, raw_text=raw, confidence=0.8, source_page=source_page)


def _looks_like_name(value: str) -> bool:
    tokens = value.split()
    if len(tokens) < 2 or len(tokens) > 6:
        return False
    blob = value.lower()
    blocked = (
        "certificate",
        "policy",
        "insurance",
        "orientation",
        "module",
        "australia",
        "police",
        "visa",
        "clearance",
    )
    return not any(b in blob for b in blocked)
