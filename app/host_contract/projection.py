"""Project OCR snake_case fields → host Mongo camelCase target_fields."""

from __future__ import annotations

from copy import deepcopy

from app.host_contract.aliases import HOST_FIELD_SOURCES, sources_for_host_field
from app.schemas.common import ExtractedField, WarningItem

_VALID_STATES = {"NSW", "VIC", "QLD", "WA", "SA", "TAS", "ACT", "NT"}


def project_fields_for_host(
    *,
    document_type: str,
    internal_fields: dict[str, ExtractedField],
    target_fields: list[str],
) -> tuple[dict[str, ExtractedField], list[WarningItem], dict[str, ExtractedField]]:
    """
    Build a fields map keyed by Mongo/host names.

    Always returns every key in target_fields (null envelope when absent).
    FIELD_MISSING is only raised for keys that belong to this document_type's
    host map — kitchen-sink target_fields from Mongo \"Other\" certs no longer
    spam irrelevant missing warnings.
    Also returns a copy of internal_fields for extras.fields_internal.
    """
    warnings: list[WarningItem] = []
    projected: dict[str, ExtractedField] = {}
    internal_copy = {k: deepcopy(v) for k, v in internal_fields.items()}
    type_keys = set((HOST_FIELD_SOURCES.get(document_type) or {}).keys())

    for host_key in target_fields:
        expected_for_type = host_key in type_keys
        # Only map keys that belong to this document type. Kitchen-sink Mongo
        # target_fields must not copy document_number into WWCC/police keys.
        sources = (
            sources_for_host_field(document_type, host_key) if expected_for_type else []
        )
        chosen: ExtractedField | None = None
        for src in sources:
            item = internal_fields.get(src)
            if item is not None and item.value is not None:
                chosen = item
                break

        if chosen is None:
            projected[host_key] = ExtractedField(
                value=None,
                raw_text=None,
                confidence=0.0,
                source_page=None,
            )
            if expected_for_type:
                warnings.append(
                    WarningItem(
                        code="FIELD_MISSING",
                        field=host_key,
                        message=f"Required host field missing: {host_key}",
                    )
                )
            continue

        value = _normalise_host_value(host_key, chosen.value)
        if host_key == "degree" and value is None:
            projected[host_key] = ExtractedField(
                value=None,
                raw_text=chosen.raw_text,
                confidence=0.0,
                source_page=chosen.source_page,
            )
            if expected_for_type:
                warnings.append(
                    WarningItem(
                        code="FIELD_MISSING",
                        field=host_key,
                        message=f"Required host field missing: {host_key}",
                    )
                )
            continue
        projected[host_key] = ExtractedField(
            value=value,
            raw_text=chosen.raw_text,
            confidence=chosen.confidence,
            source_page=chosen.source_page,
            derived=chosen.derived,
            bbox=chosen.bbox,
            source=chosen.source,
        )

    return projected, warnings, internal_copy


def _normalise_host_value(host_key: str, value: object) -> object:
    if host_key == "state" and isinstance(value, str):
        upper = value.strip().upper()
        # Accept full names already normalised by OCR enums (NSW etc.)
        if upper in _VALID_STATES:
            return upper
        return upper
    if host_key in {"degree", "insuranceType"}:
        if host_key == "degree":
            cleaned = _clean_degree_value(value)
            if cleaned is None:
                return None
            return [cleaned]
        if isinstance(value, list):
            return value
        if value is None:
            return None
        return [value] if str(value).strip() else None
    return value


def _clean_degree_value(value: object) -> str | None:
    """Host degree must be a single clean title string (never junk like 'S')."""
    if value is None:
        return None
    if isinstance(value, list):
        for item in value:
            cleaned = _clean_degree_value(item)
            if cleaned:
                return cleaned
        return None
    text = str(value).strip()
    if not text:
        return None
    from app.extractors.qualification import (
        find_degree_title,
        looks_like_qualification_title,
    )

    # Prefer a patterned title if the projected value still looks noisy.
    patterned = find_degree_title(text)
    if patterned:
        return patterned
    if looks_like_qualification_title(text):
        return text
    return None
