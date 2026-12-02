"""Phase 4 field-repair helpers (ungrounded / unparseable → re-ask LLM)."""

from __future__ import annotations

from app.schemas.common import ExtractedField, WarningItem

REPAIR_CODES = frozenset({"UNGROUNDED_VALUE", "DATE_UNPARSEABLE", "DATE_INVALID"})


def repair_field_keys(
    warnings: list[WarningItem],
    fields: dict[str, ExtractedField],
) -> list[str]:
    """
    Keys that still need a repair pass.

    UNGROUNDED_VALUE always queues repair (value may be wrong).
    DATE_* only queues when the field is still empty — specialised extractors
    often recover after a stale DATE_UNPARSEABLE warning was logged.
    """
    keys: list[str] = []
    for warning in warnings:
        if warning.code not in REPAIR_CODES:
            continue
        field_key = warning.field
        if not field_key or field_key not in fields:
            continue
        current = fields.get(field_key)
        if warning.code in {"DATE_UNPARSEABLE", "DATE_INVALID"}:
            if current is not None and current.value is not None:
                continue
        if field_key not in keys:
            keys.append(field_key)
    return keys
