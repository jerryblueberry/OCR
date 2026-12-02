"""Prompt builder for schema-constrained candidate extraction."""

from __future__ import annotations

import json
import re
from typing import Any


SYSTEM_RULES = """You extract field candidates from OCR text for Australian worker onboarding.
Rules:
- Pipeline order is fixed: OCR/specialised extractors first, then you only fill gaps.
- Respect already_extracted (do not change those values).
- Only propose candidates for allowed_fields (still-empty gaps).
- Only use facts explicitly present in the OCR text for THIS document.
- Few-shot examples are scrubbed patterns (values redacted). Never copy example text or invent from them.
- Never invent document numbers, dates, employers, qualifications, or authorities.
- Never decide compliance, clearance, or verification status.
- Every candidate must include an evidence_quote copied verbatim from the OCR text.
- evidence_quote must contain the proposed value (or a clear substring of it).
- If a field is not clearly present, omit it (do not guess).
- Return JSON only matching the requested schema.
"""

# Type-aware hints keep the model oriented without inventing values.
_TYPE_HINTS: dict[str, str] = {
    "insurance_policy": (
        "AU motor/insurance schedule: look for policyholder, policy number, "
        "type of cover, period of insurance (start/end), rego, insurer name, excess, premium."
    ),
    "liability_insurance": (
        "Certificate of currency / public liability: insured name, policy number, "
        "cover type, period, limit of indemnity, insurer."
    ),
    "wwcc": (
        "Working with Children Check: full name, card/WWC number, state/territory, "
        "expiry or clearance date. Keep state card formats (e.g. WWC)."
    ),
    "drivers_licence": (
        "Driver licence: full name, licence number, class/card type, state, "
        "date of birth, expiry. Prefer values next to labels."
    ),
    "first_aid_certificate": (
        "First aid / CPR: full name, unit codes (HLTAID*), issue date, RTO/issuer, "
        "statement of attainment phrasing."
    ),
    "police_check": (
        "National police check: full name, reference/certificate number, issue date, "
        "result/category if explicitly stated."
    ),
    "cv": (
        "CV/resume: full name, email, phone, skills, recent role titles, locations. "
        "Do not invent employers."
    ),
    "unknown": (
        "Unseen document: extract only clearly labelled essentials — name, dates, "
        "reference/document numbers, state/country when explicit."
    ),
    "training_certificate": (
        "Training certificate: participant name, course title, completion/issue date, "
        "provider, certificate/reference id."
    ),
    "ndis_worker_screening": (
        "NDIS worker screening: name, clearance/application number, status, "
        "state, expiry if present."
    ),
    "visa_grant": (
        "Visa grant: name, visa class/subclass, grant date, expiry/stay period, "
        "passport number if shown."
    ),
    "passport": (
        "Passport: surname/given names, passport number, nationality, DOB, expiry."
    ),
}


def type_hint_for(document_type: str) -> str | None:
    return _TYPE_HINTS.get((document_type or "").strip().lower())


_TOKEN_RE = re.compile(r"[a-z0-9]{2,}", re.I)


def evidence_supports_value(value: object, evidence: str) -> bool:
    """
    Phase 4: reject weak evidence_quote (must overlap the proposed value).
    """
    quote = re.sub(r"\s+", " ", (evidence or "").strip().lower())
    if len(quote) < 3:
        return False
    if value is None:
        return False
    if isinstance(value, list):
        return all(evidence_supports_value(v, evidence) for v in value if v is not None)
    text = str(value).strip().lower()
    if not text:
        return False
    if text in quote:
        return True
    compact_v = re.sub(r"[\s\-/\.]", "", text)
    compact_q = re.sub(r"[\s\-/\.]", "", quote)
    if len(compact_v) >= 4 and compact_v in compact_q:
        return True
    tokens = _TOKEN_RE.findall(text)
    if not tokens:
        return False
    hits = sum(1 for t in tokens if t in quote)
    return hits >= max(1, (len(tokens) + 1) // 2)


def build_candidate_prompt(
    *,
    document_id: str,
    document_type: str,
    ocr_text: str,
    allowed_fields: list[str],
    max_input_chars: int,
    few_shot: list[dict[str, Any]] | None = None,
    already_extracted: dict[str, Any] | None = None,
    repair_mode: bool = False,
) -> str:
    truncated = (ocr_text or "")[: max(0, max_input_chars)]
    prior: dict[str, Any] = {}
    for key, value in (already_extracted or {}).items():
        if isinstance(value, list):
            prior[key] = [str(v)[:80] for v in value[:12]]
        else:
            prior[key] = str(value)[:120] if value is not None else None
    hint = type_hint_for(document_type)
    payload: dict[str, Any] = {
        "document_id": document_id,
        "document_type": document_type,
        "ocr_text": truncated,
        "already_extracted": prior,
        "allowed_fields": allowed_fields,
        "type_hint": hint,
        "instructions": {
            "allow_inference": False,
            "require_evidence": True,
            "missing_value": None,
            "do_not_overwrite_already_extracted": True,
            "repair_mode": bool(repair_mode),
        },
    }
    examples_block = ""
    if few_shot:
        from app.llm.scrub import few_shot_for_prompt

        slim = few_shot_for_prompt(few_shot)
        examples_block = (
            "\n\nFew-shot examples (SCRUBBED patterns only — field values are "
            "redacted. Never copy example text; use only facts in this OCR):\n"
            f"{json.dumps(slim, ensure_ascii=False)}\n"
        )
    hint_block = f"\nDocument-type guidance:\n{hint}\n" if hint else ""
    repair_block = ""
    if repair_mode:
        repair_block = (
            "\nRepair mode: previous values for allowed_fields were ungrounded "
            "or unparseable. Propose better grounded candidates only.\n"
        )
    return (
        f"{SYSTEM_RULES}\n"
        f"{hint_block}"
        f"{repair_block}"
        f"{examples_block}\n"
        f"Input JSON:\n{json.dumps(payload, ensure_ascii=False)}\n\n"
        "Respond with JSON only: "
        '{"document_type":"...","candidates":[{"field":"...","value":"...","evidence_quote":"..."}],'
        '"missing_fields":[],"warnings":[]}'
    )
