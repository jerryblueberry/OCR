"""Canonicalise extracted field values by registry field type.

Runs after specialised/discovery extractors and again after LLM accept so
LLM/discovery fills get the same date/name/enum treatment as specialists.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.extractors.base import field as make_field
from app.normalisers.dates import normalise_date
from app.normalisers.enums import normalise_state_or_territory
from app.normalisers.names import normalise_person_name
from app.normalisers.numbers import normalise_document_number, normalise_unit_codes
from app.schemas.common import ExtractedField, WarningItem

if TYPE_CHECKING:
    from app.registry.loader import DocumentTypeSpec, FieldSpec

# Issuing-body → country when country is empty (aliases, not invention).
_ISSUER_COUNTRY: dict[str, str] = {
    "ntsa": "Kenya",
    "national transport and safety authority": "Kenya",
    "vicroads": "Australia",
    "transport for nsw": "Australia",
    "tfnsw": "Australia",
    "tmr queensland": "Australia",
    "service sa": "Australia",
    "service tasmania": "Australia",
    "access canberra": "Australia",
    "nzta": "New Zealand",
    "waka kotahi": "New Zealand",
    "dvla": "United Kingdom",
}


def canonicalise_fields(
    spec: DocumentTypeSpec,
    fields: dict[str, ExtractedField],
    *,
    text: str | None = None,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    """
    Apply type-aware normalisers to every filled field on the spec.

    Never invents values. Unparseable dates become null + DATE_* warning.
    ``raw_text`` is preserved when the display value changes.
    """
    _ = text
    warnings: list[WarningItem] = []
    out = dict(fields)

    for key, fspec in spec.fields.items():
        item = out.get(key)
        if item is None or item.value is None:
            continue
        if item.derived:
            continue
        new_value, codes = _canonicalise_one(fspec, item.value)
        for code in codes:
            warnings.append(
                WarningItem(
                    code=code,
                    field=key,
                    message=_message_for(code, key),
                )
            )
        if new_value == item.value:
            continue
        if new_value is None:
            out[key] = item.model_copy(
                update={
                    "value": None,
                    "confidence": min(item.confidence or 0.0, 0.3),
                    "raw_text": item.raw_text or _raw_of(item.value),
                }
            )
            continue
        out[key] = item.model_copy(
            update={
                "value": new_value,
                "raw_text": item.raw_text or _raw_of(item.value),
            }
        )

    return out, warnings


def _canonicalise_one(fspec: FieldSpec, value: object) -> tuple[object | None, list[str]]:
    ftype = (fspec.type or "").strip().lower()
    normaliser = (fspec.normaliser or "").strip().lower()

    if ftype in {"date"} or normaliser in {"date", "normalise_date"}:
        if isinstance(value, list):
            return value, []
        canon, codes = normalise_date(str(value) if value is not None else None)
        return canon, list(codes)

    if ftype in {"person_name", "name"} or normaliser in {
        "person_name",
        "normalise_person_name",
    }:
        cleaned = normalise_person_name(str(value) if value is not None else None)
        return cleaned, []

    if ftype in {"state_or_territory", "state"} or normaliser in {
        "state_or_territory",
        "normalise_state_or_territory",
    }:
        state = normalise_state_or_territory(str(value) if value is not None else None)
        # Keep original when unrecognised — do not invent a state code.
        return state if state is not None else value, []

    if ftype in {"unit_code", "list_unit_code"} or normaliser in {
        "unit_code",
        "normalise_unit_code",
    }:
        if isinstance(value, list):
            return normalise_unit_codes([str(v) for v in value]), []
        codes = normalise_unit_codes([str(value)])
        return (codes[0] if codes else None), []

    if ftype in {"document_number", "id"} or normaliser in {
        "document_number",
        "normalise_document_number",
    }:
        # Keep hyphens for licence-style IDs (DL-…) when already present.
        raw = str(value)
        keep_hyphen = "-" in raw
        return normalise_document_number(raw, keep_hyphen=keep_hyphen), []

    if ftype in {"list_string", "list"} and isinstance(value, list):
        # Keep structured rows (work_experience/education dicts) intact.
        # Only trim plain string entries.
        cleaned: list[object] = []
        for item in value:
            if isinstance(item, str):
                text = item.strip()
                if text:
                    cleaned.append(text)
            elif item is not None:
                cleaned.append(item)
        return cleaned, []

    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped else None, []
    return value, []


def _raw_of(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value)


def _message_for(code: str, key: str) -> str:
    if code == "DATE_UNPARSEABLE":
        return f"Could not parse date for {key}"
    if code == "DATE_INVALID":
        return f"Invalid calendar date for {key}"
    if code == "DATE_AMBIGUOUS":
        return f"Ambiguous day/month for {key}; interpreted as AU dd/mm"
    return f"{code} on {key}"


def issuer_implies_country(issuing_body: str | None) -> str | None:
    """Map a known issuer to a country when OCR never stated the country."""
    if not issuing_body:
        return None
    key = " ".join(str(issuing_body).lower().split())
    if key in _ISSUER_COUNTRY:
        return _ISSUER_COUNTRY[key]
    for needle, country in _ISSUER_COUNTRY.items():
        if needle in key:
            return country
    return None
