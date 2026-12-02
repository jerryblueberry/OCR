"""Registry-driven generic extractor for standard label/pattern fields."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from app.extractors.base import empty_fields, field
from app.extractors.label_anchored import best_candidate, find_label_value
from app.normalisers.dates import normalise_date
from app.normalisers.enums import normalise_state_or_territory
from app.normalisers.names import normalise_person_name
from app.normalisers.numbers import normalise_document_number, normalise_unit_codes
from app.registry.loader import DocumentTypeSpec, FieldSpec
from app.schemas.common import ExtractedField, WarningItem

if TYPE_CHECKING:
    from app.ocr.page_layout import PageLayout

_DATE_IN_TEXT = re.compile(
    r"([0-9]{1,2}\s+[A-Za-z]{3,9}\s+[0-9]{2,4}|[0-9]{1,2}[/-][0-9]{1,2}[/-][0-9]{2,4}|[0-9]{4}-[0-9]{2}-[0-9]{2})"
)


def extract_with_registry(
    spec: DocumentTypeSpec,
    text: str,
    source_page: int | None = 1,
    layout: PageLayout | None = None,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    fields = empty_fields(list(spec.fields.keys()), source_page=source_page)
    warnings: list[WarningItem] = []
    default_source = "pdf_text" if layout and layout.page_lines else "ocr"

    for key, field_spec in spec.fields.items():
        value, raw, confidence, field_warnings, bbox, page = _extract_one(
            text, field_spec, key=key, layout=layout
        )
        fields[key] = field(
            value,
            raw_text=raw,
            confidence=confidence,
            source_page=page or source_page,
            bbox=bbox,
            source=default_source if value is not None else None,
        )
        warnings.extend(field_warnings)

    return fields, warnings


def _field_labels(spec: FieldSpec) -> list[str]:
    labels = list(spec.labels)
    if spec.anchor is not None:
        for lab in spec.anchor.all_labels():
            if lab not in labels:
                labels.insert(0, lab)
    for fb in spec.fallbacks:
        if fb not in labels:
            labels.append(fb)
    return labels


def _extract_one(
    text: str,
    spec: FieldSpec,
    *,
    key: str,
    layout: PageLayout | None = None,
) -> tuple[
    object | None,
    str | None,
    float,
    list[WarningItem],
    list[float] | None,
    int | None,
]:
    warnings: list[WarningItem] = []
    labels = _field_labels(spec)

    # Prefer spatial anchor direction when layout is present.
    cand = None
    if layout is not None and spec.anchor is not None and labels:
        direction = spec.anchor.direction
        if direction == "below":
            hit = layout.below(labels[0])
        else:
            hit = layout.right_of(labels[0])
        if hit is not None:
            raw = hit.value
            if spec.pattern:
                nested = re.search(spec.pattern, raw, flags=re.IGNORECASE)
                if nested:
                    raw = nested.group(0)
                elif not re.search(spec.pattern, raw, flags=re.IGNORECASE):
                    raw = ""
            if raw:
                from app.extractors.label_anchored import Candidate

                cand = Candidate(
                    raw=raw,
                    label=hit.label,
                    score=hit.score,
                    bbox=hit.bbox,
                    source_page=hit.page_number,
                )

    if cand is None:
        candidates = find_label_value(
            text,
            labels,
            value_pattern=spec.pattern,
            layout=layout,
        )
        cand = best_candidate(
            candidates,
            field_key=key,
            field_type=spec.type,
            known_labels=labels,
        )

    if spec.type == "list_unit_code":
        codes = normalise_unit_codes(
            [m.group(0) for m in re.finditer(spec.pattern or r"HLTAID0\d{2}", text, re.I)]
        )
        return (
            codes or None,
            ", ".join(codes) if codes else None,
            0.9 if codes else 0.0,
            warnings,
            None,
            None,
        )

    if spec.type == "list_string":
        found = []
        for label in labels:
            if label.lower() in text.lower():
                found.append(label.title() if label.islower() else label)
        return (
            found or None,
            "; ".join(found) if found else None,
            0.7 if found else 0.0,
            warnings,
            None,
            None,
        )

    if spec.type == "state_or_territory":
        state = normalise_state_or_territory(text)
        if not state and cand is not None:
            state = normalise_state_or_territory(cand.raw)
        return (
            state,
            state,
            (0.85 if state else 0.0),
            warnings,
            cand.bbox if cand else None,
            cand.source_page if cand else None,
        )

    if cand is None and spec.pattern:
        match = re.search(spec.pattern, text, flags=re.IGNORECASE)
        if match:
            value, raw, conf, warns = _normalise_value(
                spec, match.group(0), confidence=0.55, key=key
            )
            return value, raw, conf, warns, None, None

    if cand is None:
        return None, None, 0.0, warnings, None, None

    value, raw, conf, warns = _normalise_value(
        spec, cand.raw, confidence=cand.score, key=key
    )
    return value, raw, conf, warns, cand.bbox, cand.source_page


def _normalise_value(
    spec: FieldSpec,
    raw: str,
    *,
    confidence: float,
    key: str,
) -> tuple[object | None, str | None, float, list[WarningItem]]:
    warnings: list[WarningItem] = []
    raw = raw.strip(" :-|")
    normaliser = (spec.normaliser or "").strip().lower()

    if normaliser in {"person_name", "name"} or spec.type == "person_name":
        raw_name = re.split(
            r"\b(?:has\s+attained|has\s+been\s+awarded|been\s+awarded|completed|provide|hltaid|statement|clearance|status|certificate)\b",
            raw,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0].strip(" -")
        return normalise_person_name(raw_name), raw_name, confidence, warnings

    if normaliser in {"date", "date_au"} or spec.type == "date":
        date_match = _DATE_IN_TEXT.search(raw)
        date_raw = date_match.group(1) if date_match else raw
        iso, date_warnings = normalise_date(date_raw)
        for code in date_warnings:
            warnings.append(WarningItem(code=code, field=key, message=code))
        return iso, date_raw, (confidence if iso else 0.3), warnings

    if normaliser in {"document_number", "id"} or key in {
        "document_number",
        "worker_screening_id",
        "application_number",
        "certificate_number",
        "rto_number",
        "licence_number",
    }:
        token = re.split(
            r"\b(?:licence|license|class|date|expiry|conditions|status|result)\b",
            raw,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0]
        token_m = re.match(r"[A-Za-z0-9\-]+", token.strip())
        raw_id = token_m.group(0) if token_m else raw
        return normalise_document_number(raw_id), raw_id, confidence, warnings

    if normaliser == "upper":
        return raw.upper(), raw, confidence, warnings
    if normaliser == "lower":
        return raw.lower(), raw, confidence, warnings
    if normaliser == "state_or_territory":
        state = normalise_state_or_territory(raw)
        return state, raw, confidence if state else 0.3, warnings

    cleaned = re.split(r"\s{2,}|\n", raw)[0].strip()
    cleaned = cleaned[:120]
    return cleaned or None, raw, confidence, warnings
