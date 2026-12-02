from __future__ import annotations

from typing import Any

from app.schemas.common import ExtractedField, FieldSource


def field(
    value: Any = None,
    *,
    raw_text: str | None = None,
    confidence: float | None = None,
    source_page: int | None = None,
    derived: bool = False,
    bbox: list[float] | None = None,
    source: FieldSource | None = None,
) -> ExtractedField:
    if value is None and confidence is None:
        confidence = 0.0
    if source is None and derived:
        source = "derived"
    return ExtractedField(
        value=value,
        raw_text=raw_text,
        confidence=confidence,
        source_page=source_page,
        derived=derived,
        bbox=bbox,
        source=source,
    )


def empty_fields(keys: list[str], source_page: int | None = None) -> dict[str, ExtractedField]:
    return {
        key: field(None, confidence=0.0, source_page=source_page) for key in keys
    }
