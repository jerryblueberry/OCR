"""Apply declarative per-field validation from ExtractionModelDefinition."""

from __future__ import annotations

import re
from datetime import date

from app.normalisers.dates import parse_iso_date
from app.platform.definitions import ExtractionModelDefinition, FieldDefinition
from app.schemas.common import ExtractedField, WarningItem


def apply_declarative_validation(
    definition: ExtractionModelDefinition,
    fields: dict[str, ExtractedField],
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    warnings: list[WarningItem] = []
    out = dict(fields)
    by_key = {f.key: f for f in definition.fields}

    for key, fdef in by_key.items():
        item = out.get(key)
        if item is None or item.value is None:
            continue
        err = _validate_one(fdef, item.value, out)
        if err is None:
            continue
        warnings.append(
            WarningItem(code="FIELD_INVALID", field=key, message=err)
        )
        out[key] = item.model_copy(
            update={"value": None, "confidence": min(item.confidence or 0.0, 0.3)}
        )
    return out, warnings


def _validate_one(
    fdef: FieldDefinition,
    value: object,
    fields: dict[str, ExtractedField],
) -> str | None:
    rules = fdef.validation
    text = value if isinstance(value, str) else (
        ",".join(str(v) for v in value) if isinstance(value, list) else str(value)
    )

    if rules.min_length is not None and len(text) < rules.min_length:
        return f"{fdef.key} shorter than min_length={rules.min_length}"
    if rules.max_length is not None and len(text) > rules.max_length:
        return f"{fdef.key} longer than max_length={rules.max_length}"
    if rules.enum is not None:
        allowed = {e.lower() for e in rules.enum}
        candidates = (
            [str(v) for v in value] if isinstance(value, list) else [text]
        )
        for cand in candidates:
            if cand.lower() not in allowed:
                return f"{fdef.key} value not in enum {rules.enum}"
    if rules.regex:
        if not re.search(rules.regex, text, flags=re.IGNORECASE):
            return f"{fdef.key} failed regex validation"
    if rules.date_not_future or rules.date_after_field:
        parsed = parse_iso_date(text)
        if parsed is None and fdef.type == "date":
            return f"{fdef.key} is not a valid date"
        if rules.date_not_future and parsed and parsed > date.today():
            return f"{fdef.key} must not be in the future"
        if rules.date_after_field and parsed:
            other = fields.get(rules.date_after_field)
            other_val = None if other is None else other.value
            other_date = parse_iso_date(
                str(other_val) if other_val is not None else None
            )
            if other_date and parsed < other_date:
                return (
                    f"{fdef.key} must be on or after {rules.date_after_field}"
                )
    return None
