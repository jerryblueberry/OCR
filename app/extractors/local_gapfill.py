"""Local constrained gap-fill — no external LLM / third-party APIs.

Fills only missing required (or explicitly requested) fields when a candidate
value is grounded in the OCR/PDF text. Marks source as local_gapfill and keeps
confidence conservative so review UI still prioritises them.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from app.extractors.base import field
from app.extractors.label_anchored import best_candidate, find_label_value
from app.normalisers.dates import normalise_date
from app.normalisers.names import normalise_person_name
from app.normalisers.numbers import normalise_document_number
from app.ocr.mrz import extract_mrz_from_text, mrz_yymmdd_to_au
from app.registry.loader import DocumentTypeSpec, FieldSpec
from app.schemas.common import ExtractedField, WarningItem

if TYPE_CHECKING:
    from app.ocr.page_layout import PageLayout

_GAPFILL_CONF = 0.62


def apply_local_gapfill(
    *,
    spec: DocumentTypeSpec,
    fields: dict[str, ExtractedField],
    text: str,
    source_page: int | None,
    layout: PageLayout | None = None,
    only_required: bool = True,
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    """
    Fill gaps using layout anchors, label search, and MRZ — all local.

    Every accepted value must appear (normalised) in the source text.
    """
    warnings: list[WarningItem] = []
    updated = dict(fields)
    flat = re.sub(r"\s+", " ", text).lower()

    keys = [
        key
        for key, fspec in spec.fields.items()
        if (fspec.required if only_required else True)
        and (updated.get(key) is None or updated[key].value is None)
    ]
    if not keys:
        return updated, warnings

    # Pass 1: MRZ grounded fills
    mrz = extract_mrz_from_text(text)
    if mrz and mrz.checksum_ok:
        mrz_map = {
            "full_name": " ".join(
                p for p in [mrz.given_names, mrz.surname] if p
            ).strip(),
            "passport_number": mrz.passport_number,
            "document_number": mrz.passport_number,
            "date_of_birth": mrz_yymmdd_to_au(mrz.date_of_birth),
            "expiry_date": mrz_yymmdd_to_au(mrz.expiry_date),
            "country": mrz.issuing_country,
            "nationality": mrz.nationality,
            "sex": mrz.sex,
            "gender": mrz.sex,
        }
        for key in keys:
            value = mrz_map.get(key)
            if not value:
                continue
            if not _grounded(value, flat):
                continue
            updated[key] = field(
                value,
                raw_text="|".join(mrz.raw_lines)[:120],
                confidence=0.9,
                source_page=source_page,
                source="local_gapfill",
            )
            warnings.append(
                WarningItem(
                    code="LOCAL_GAPFILL",
                    field=key,
                    message="Filled from MRZ (local, checksum ok)",
                )
            )

    # Pass 2: label / layout search for remaining gaps
    for key in keys:
        current = updated.get(key)
        if current is not None and current.value is not None:
            continue
        fspec = spec.fields[key]
        filled = _fill_from_labels(
            key, fspec, text, layout=layout, source_page=source_page, flat=flat
        )
        if filled is None:
            continue
        updated[key] = filled
        warnings.append(
            WarningItem(
                code="LOCAL_GAPFILL",
                field=key,
                message="Filled by local constrained gap-fill",
            )
        )

    return updated, warnings


def _fill_from_labels(
    key: str,
    fspec: FieldSpec,
    text: str,
    *,
    layout: PageLayout | None,
    source_page: int | None,
    flat: str,
) -> ExtractedField | None:
    labels = list(fspec.labels)
    if fspec.anchor:
        labels = fspec.anchor.all_labels() + labels
    if not labels and not fspec.pattern:
        return None

    cand = best_candidate(
        find_label_value(
            text,
            labels or [key.replace("_", " ")],
            value_pattern=fspec.pattern,
            layout=layout,
        ),
        field_key=key,
        field_type=fspec.type,
        known_labels=labels or [key.replace("_", " ")],
    )
    raw = cand.raw if cand else None
    if raw is None and fspec.pattern:
        match = re.search(fspec.pattern, text, flags=re.IGNORECASE)
        raw = match.group(0) if match else None
    if not raw:
        return None

    value, conf = _coerce(fspec, key, raw)
    if value is None:
        return None
    if not _grounded(str(value), flat) and not _grounded(raw, flat):
        return None
    return field(
        value,
        raw_text=raw[:160],
        confidence=min(conf, _GAPFILL_CONF) if cand is None else min(cand.score, 0.75),
        source_page=(cand.source_page if cand else None) or source_page,
        bbox=cand.bbox if cand else None,
        source="local_gapfill",
    )


def _coerce(fspec: FieldSpec, key: str, raw: str) -> tuple[object | None, float]:
    if fspec.type == "person_name" or fspec.normaliser in {"person_name", "name"}:
        return normalise_person_name(raw), 0.7
    if fspec.type == "date" or fspec.normaliser in {"date", "date_au"}:
        iso, _ = normalise_date(raw)
        return iso, 0.7 if iso else 0.0
    if key.endswith("_number") or fspec.normaliser in {"document_number", "id"}:
        return normalise_document_number(raw), 0.65
    cleaned = re.split(r"\s{2,}|\n", raw.strip())[0][:120]
    return cleaned or None, 0.6


def _grounded(value: str, flat_lower: str) -> bool:
    """Require value tokens to appear in source text (anti-hallucination)."""
    tokens = [t for t in re.findall(r"[a-z0-9]{2,}", value.lower()) if t]
    if not tokens:
        return False
    hits = sum(1 for t in tokens if t in flat_lower)
    return hits >= max(1, (len(tokens) + 1) // 2)
