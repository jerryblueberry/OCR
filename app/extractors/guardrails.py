"""Single checklist that keeps OCR authoritative over LLM gap-fill."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.schemas.common import ExtractedField

if TYPE_CHECKING:
    from app.registry.loader import DocumentTypeSpec

_LLM_SOURCES = frozenset({"groq", "local_llm", "llm"})
_FROZEN_SOURCES = frozenset(
    {
        "ocr",
        "discovery",
        "specialised",
        "label",
        "label_anchored",
        "mrz",
        "barcode",
        "human_correction",
    }
)


def frozen_ocr_keys(fields: dict[str, ExtractedField]) -> set[str]:
    """Keys whose values came from OCR/specialised paths and must not be repaired away."""
    out: set[str] = set()
    for key, item in fields.items():
        if item is None or item.value is None:
            continue
        source = (item.source or "").strip().lower()
        if source in _LLM_SOURCES:
            continue
        # Empty source on a filled value is treated as OCR (legacy extractors).
        if source in _FROZEN_SOURCES or source == "":
            out.add(key)
    return out


def apply_extraction_guardrails(
    *,
    spec: DocumentTypeSpec,
    before_llm: dict[str, ExtractedField],
    after_llm: dict[str, ExtractedField],
) -> dict[str, ExtractedField]:
    """
    Restore any OCR-filled field the LLM tried to overwrite.

    LLM may only fill empties; this is the hard backstop if a path forgets that.
    """
    _ = spec
    out = dict(after_llm)
    for key, prior in before_llm.items():
        if prior is None or prior.value is None:
            continue
        source = (prior.source or "").strip().lower()
        if source in _LLM_SOURCES:
            continue
        current = out.get(key)
        if current is None:
            out[key] = prior
            continue
        # Prefer prior OCR value whenever it was filled before LLM.
        if current.value != prior.value or (current.source or "") in _LLM_SOURCES:
            out[key] = prior
    return out


def llm_assist_ui_flags() -> dict[str, Any]:
    """Stable UI contract for extras.llm_assist.ui."""
    return {
        "show_ai_badge": True,
        "review_ai_fields": True,
        "ocr_first": True,
        "llm_overwrites_ocr": False,
        "rag_values_redacted": True,
    }
