"""Cross-field consistency checks after grounding.

Nulls the weaker field on contradiction (lower confidence; LLM loses to OCR).
Does not invent values — at most fills country from a known issuing_body alias.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.extractors.base import field as make_field
from app.extractors.canonicalise import issuer_implies_country
from app.normalisers.dates import parse_date_value
from app.normalisers.names import looks_like_person_name
from app.schemas.common import ExtractedField, WarningItem

if TYPE_CHECKING:
    from app.registry.loader import DocumentTypeSpec

_LLM_SOURCES = frozenset({"groq", "local_llm", "llm"})
_OCR_PREFERRED = frozenset({"ocr", "discovery", "specialised", "label", None, ""})

_DATE_ORDER = (
    ("date_of_birth", "issue_date"),
    ("date_of_birth", "grant_date"),
    ("date_of_birth", "completion_date"),
    ("date_of_birth", "expiry_date"),
    ("issue_date", "expiry_date"),
    ("grant_date", "expiry_date"),
    ("completion_date", "expiry_date"),
)


def apply_consistency(
    spec: DocumentTypeSpec,
    fields: dict[str, ExtractedField],
    *,
    text: str | None = None,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    """
    Enforce cross-field date order, person-name sanity, and issuer→country.

    Type-specific ID shape failures emit warnings only (no silent rewrite).
    """
    _ = text
    warnings: list[WarningItem] = []
    out = dict(fields)

    for earlier_key, later_key in _DATE_ORDER:
        if earlier_key not in spec.fields or later_key not in spec.fields:
            continue
        earlier = out.get(earlier_key)
        later = out.get(later_key)
        if earlier is None or later is None:
            continue
        if earlier.value is None or later.value is None:
            continue
        d_early = parse_date_value(str(earlier.value))
        d_late = parse_date_value(str(later.value))
        if d_early is None or d_late is None:
            continue
        if d_late >= d_early:
            continue
        # Contradiction: keep the stronger (OCR-preferring) field.
        drop_key = _weaker_key(earlier_key, later_key, earlier, later)
        warnings.append(
            WarningItem(
                code="DATE_INVALID",
                field=drop_key,
                message=(
                    f"{later_key} is before {earlier_key}; "
                    f"cleared weaker field {drop_key}"
                ),
            )
        )
        weak = out.get(drop_key)
        if weak is not None:
            out[drop_key] = weak.model_copy(
                update={
                    "value": None,
                    "confidence": min(weak.confidence or 0.0, 0.3),
                    "raw_text": weak.raw_text or str(weak.value),
                }
            )

    name = out.get("full_name")
    if name is not None and name.value is not None and not looks_like_person_name(
        str(name.value)
    ):
        if not any(w.code == "NAME_NOT_PERSON" and w.field == "full_name" for w in warnings):
            warnings.append(
                WarningItem(
                    code="NAME_NOT_PERSON",
                    field="full_name",
                    message=(
                        "Extracted text does not look like a personal name "
                        "(e.g. country header)."
                    ),
                )
            )

    # Fill empty country from known issuer (alias only).
    if "country" in spec.fields:
        country = out.get("country")
        body = out.get("issuing_body")
        country_empty = country is None or country.value is None
        body_val = body.value if body is not None else None
        implied = issuer_implies_country(str(body_val) if body_val else None)
        if country_empty and implied:
            out["country"] = make_field(
                implied,
                raw_text=str(body_val) if body_val else implied,
                confidence=0.7,
                source_page=body.source_page if body else None,
                source="derived",
                derived=True,
            )

    # Pattern shape checks stay in platform.runtime._apply_field_patterns
    # (handles list fields and invalid YAML patterns safely).

    return out, warnings


def _weaker_key(
    key_a: str,
    key_b: str,
    field_a: ExtractedField,
    field_b: ExtractedField,
) -> str:
    """Prefer dropping LLM / lower-confidence fields over OCR."""
    score_a = _strength(field_a)
    score_b = _strength(field_b)
    if score_a < score_b:
        return key_a
    if score_b < score_a:
        return key_b
    # Tie: drop the later chronological field (usually expiry).
    return key_b


def _strength(field: ExtractedField) -> float:
    source = (field.source or "").strip().lower()
    base = float(field.confidence or 0.0)
    if source in _LLM_SOURCES:
        return base - 0.25
    if source in _OCR_PREFERRED or source in {"ocr", "discovery"}:
        return base + 0.1
    if field.derived:
        return base - 0.05
    return base
