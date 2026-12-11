"""Schema-driven extraction runtime over existing specialised/generic engines."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from app.core.config import settings
from app.extractors.canonicalise import canonicalise_fields
from app.extractors.consistency import apply_consistency
from app.extractors.discovery import discover_essentials, merge_discovered_into_fields
from app.extractors.dispatch import (
    SPECIALIZED,
    _LAYOUT_AWARE,
    _dedupe_warnings,
    _post_process,
)
from app.extractors.generic import extract_with_registry
from app.extractors.grounding import apply_global_grounding
from app.extractors.label_anchored import find_label_value
from app.extractors.local_gapfill import apply_local_gapfill
from app.platform.compiler import compile_definition
from app.platform.definitions import ExtractionModelDefinition
from app.platform.field_validation import apply_declarative_validation
from app.registry.loader import DocumentTypeSpec, apply_variant, match_variant
from app.schemas.common import ExtractedField, WarningItem
from app.validators.common import decide_status, run_validators

if TYPE_CHECKING:
    from app.ocr.page_layout import PageLayout

def llm_fallback_allowed_safe(use_llm: bool) -> bool:
    from app.llm.policy import llm_fallback_allowed

    return llm_fallback_allowed(use_llm=use_llm)


def extract_with_spec(
    spec: DocumentTypeSpec,
    text: str,
    source_page: int | None,
    layout: PageLayout | None = None,
    *,
    prefer_specialised: bool = True,
    strategies: list[str] | None = None,
    use_llm: bool = False,
    use_llm_rag: bool | None = None,
    rag_candidate_types: list[str] | None = None,
) -> tuple[dict[str, ExtractedField], list[WarningItem], str, dict]:
    """
    Shared extraction path used by extract_for_type and run_model.

    When prefer_specialised is True and a specialised extractor exists for
    spec.document_type, it runs first; generic results only fill null fields.
    """
    warnings: list[WarningItem] = []
    discovered, extras = discover_essentials(text, source_page=source_page)
    strategy_set = set(strategies or ["specialised", "label_anchored", "spatial", "candidate_ranking", "discovery"])

    document_type = spec.document_type
    variant = match_variant(spec, text)
    active = apply_variant(spec, variant)
    if variant is not None:
        extras["matched_variant"] = variant.id

    fields: dict[str, ExtractedField] = {}
    used_specialised = False
    if (
        prefer_specialised
        and "specialised" in strategy_set
        and document_type in SPECIALIZED
    ):
        extractor = SPECIALIZED[document_type]
        if document_type in _LAYOUT_AWARE:
            fields, warnings = extractor(
                text, source_page=source_page, layout=layout
            )
        else:
            fields, warnings = extractor(text, source_page=source_page)
        used_specialised = True

    # Generic / label-anchored pass for configured fields (fills gaps).
    if any(
        s in strategy_set
        for s in ("label_anchored", "spatial", "candidate_ranking")
    ) or not used_specialised:
        generic_fields, generic_warnings = extract_with_registry(
            active, text, source_page=source_page, layout=layout
        )
        if used_specialised:
            fields = _merge_prefer_existing(
                fields, generic_fields, document_type=document_type
            )
            warnings = list(warnings) + list(generic_warnings)
        else:
            fields = generic_fields
            warnings = list(generic_warnings)
            _post_process(document_type, text, fields, warnings)

    if "discovery" in strategy_set or True:
        # Discovery always fills missing essentials (existing behaviour).
        fields = merge_discovered_into_fields(fields, discovered)

    # Restrict / ensure model-defined keys exist.
    model_keys = list(active.fields.keys())
    for key in model_keys:
        if key not in fields:
            from app.extractors.base import field as make_field

            fields[key] = make_field(None, source_page=source_page)

    required = [key for key, fspec in active.fields.items() if fspec.required]
    if settings.ENABLE_LOCAL_GAPFILL and any(
        fields.get(k) is None or fields[k].value is None for k in required
    ):
        fields, gap_warnings = apply_local_gapfill(
            spec=active,
            fields=fields,
            text=text,
            source_page=source_page,
            layout=layout,
            only_required=True,
        )
        warnings.extend(gap_warnings)
        if gap_warnings:
            extras["local_gapfill_fields"] = sorted(
                {w.field for w in gap_warnings if w.field}
            )

    # Canonicalise OCR/discovery/gap-fill values before LLM sees them.
    fields, canon_warnings = canonicalise_fields(active, fields, text=text)
    warnings.extend(canon_warnings)

    # Optional LLM: after deterministic gap-fill. Requires env + use_llm.
    # Grounding / validators remain authoritative.
    from app.llm.fallback_service import apply_local_llm_fallback

    fields, llm_warnings, llm_extras = apply_local_llm_fallback(
        spec=active,
        fields=fields,
        text=text,
        source_page=source_page,
        use_llm=use_llm,
        use_llm_rag=use_llm_rag,
        rag_candidate_types=rag_candidate_types,
        unseen_document=document_type in {"unknown", ""},
    )
    warnings.extend(llm_warnings)
    extras.update(llm_extras)

    # Re-canonicalise so LLM-accepted values get the same date/name treatment.
    fields, canon2 = canonicalise_fields(active, fields, text=text)
    warnings.extend(canon2)

    if settings.ENABLE_GLOBAL_GROUNDING:
        fields, ground_warnings = apply_global_grounding(fields, text)
        warnings.extend(ground_warnings)

    fields, cons_warnings = apply_consistency(active, fields, text=text)
    warnings.extend(cons_warnings)

    # Phase 4: optional repair pass for still-empty ungrounded / unparseable fields.
    if use_llm and settings.ENABLE_LLM_FIELD_REPAIR and llm_fallback_allowed_safe(use_llm):
        from copy import deepcopy

        from app.llm.repair import repair_field_keys

        repair_keys = repair_field_keys(warnings, fields)
        if repair_keys:
            prior_assist = extras.get("llm_assist")
            snapshot = {k: deepcopy(fields.get(k)) for k in repair_keys}
            fields, repair_warnings, repair_extras = apply_local_llm_fallback(
                spec=active,
                fields=fields,
                text=text,
                source_page=source_page,
                use_llm=use_llm,
                use_llm_rag=use_llm_rag,
                rag_candidate_types=rag_candidate_types,
                unseen_document=document_type in {"unknown", ""},
                force_fields=repair_keys,
                repair_mode=True,
            )
            repair_assist = (
                repair_extras.get("llm_assist")
                if isinstance(repair_extras.get("llm_assist"), dict)
                else {}
            )
            repair_failed = (not repair_assist.get("invoked")) or bool(
                repair_assist.get("skipped_reason")
            )
            if repair_failed:
                # Rate-limit / soft-fail must not wipe OCR values already recovered.
                for key, previous in snapshot.items():
                    if previous is not None:
                        fields[key] = previous
                warnings.extend(
                    w
                    for w in repair_warnings
                    if w.code
                    not in {
                        "LOCAL_LLM_CANDIDATE",
                    }
                )
                extras["llm_repair_fields"] = list(repair_keys)
                extras["llm_repair_skipped"] = repair_assist.get("skipped_reason")
                if isinstance(prior_assist, dict) and prior_assist.get("invoked"):
                    extras["llm_assist"] = prior_assist
            else:
                warnings.extend(repair_warnings)
                extras["llm_repair_fields"] = list(repair_keys)
                extras.update(
                    {
                        k: v
                        for k, v in repair_extras.items()
                        if k.startswith("llm_") or k.startswith("local_llm")
                    }
                )
            if settings.ENABLE_GLOBAL_GROUNDING:
                fields, ground2 = apply_global_grounding(fields, text)
                warnings.extend(ground2)
            fields, canon3 = canonicalise_fields(active, fields, text=text)
            warnings.extend(canon3)
            fields, cons2 = apply_consistency(active, fields, text=text)
            warnings.extend(cons2)

    if settings.LLM_SHADOW_MODEL and use_llm:
        extras["llm_shadow_model"] = settings.LLM_SHADOW_MODEL.strip()

    # Re-run qualification enrichment after gap-fill so patterned degree titles
    # win over noisy label/gap-fill spills (e.g. single-letter "S").
    if document_type == "qualification_certificate":
        from app.extractors.qualification import enrich_qualification_fields

        warnings.extend(
            enrich_qualification_fields(text, fields, source_page=source_page)
        )

    fields, pattern_warnings = _apply_field_patterns(active, fields)
    warnings.extend(pattern_warnings)

    warnings.extend(
        run_validators(
            fields,
            active.validators,
            confidence_threshold=active.confidence_threshold,
            required_keys=required,
        )
    )
    warnings = _dedupe_warnings(warnings)
    status = decide_status(
        fields,
        warnings,
        required_keys=required,
        confidence_threshold=active.confidence_threshold,
    )
    extras["used_specialised"] = used_specialised
    if variant is not None and getattr(variant, "country_profile", None):
        extras["country_profile"] = variant.country_profile
    elif getattr(active, "country_profile", None):
        extras["country_profile"] = active.country_profile
    return fields, warnings, status, extras


def _apply_field_patterns(
    spec: DocumentTypeSpec,
    fields: dict[str, ExtractedField],
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    """Null values that fail the active field/variant pattern (FIELD_INVALID)."""
    warnings: list[WarningItem] = []
    out = dict(fields)
    for key, fspec in spec.fields.items():
        pattern = getattr(fspec, "pattern", None)
        item = out.get(key)
        if not pattern or item is None or item.value is None:
            continue
        text = item.value if isinstance(item.value, str) else str(item.value)
        try:
            matched = re.search(pattern, text, flags=re.IGNORECASE)
        except re.error:
            continue
        if matched:
            continue
        warnings.append(
            WarningItem(
                code="FIELD_INVALID",
                field=key,
                message=f"{key} failed pattern validation",
            )
        )
        out[key] = item.model_copy(
            update={"value": None, "confidence": min(item.confidence or 0.0, 0.3)}
        )
    return out, warnings


def run_model(
    definition: ExtractionModelDefinition,
    text: str,
    source_page: int | None = 1,
    layout: PageLayout | None = None,
    *,
    use_llm: bool = False,
    use_llm_rag: bool | None = None,
    rag_candidate_types: list[str] | None = None,
) -> tuple[dict[str, ExtractedField], list[WarningItem], str, dict]:
    """Execute a configurable extraction model against OCR text/layout."""
    spec = compile_definition(definition)
    fields, warnings, status, extras = extract_with_spec(
        spec,
        text,
        source_page,
        layout=layout,
        prefer_specialised="specialised" in definition.strategies,
        strategies=list(definition.strategies),
        use_llm=use_llm,
        use_llm_rag=use_llm_rag,
        rag_candidate_types=rag_candidate_types,
    )

    # Keep only model-defined fields (plus any specialised extras already merged
    # that share keys — drop unknown keys not in the model).
    model_keys = {f.key for f in definition.fields}
    fields = {k: v for k, v in fields.items() if k in model_keys}

    fields, decl_warnings = apply_declarative_validation(definition, fields)
    warnings.extend(decl_warnings)
    warnings = _dedupe_warnings(warnings)

    required = [f.key for f in definition.fields if f.required]
    status = decide_status(
        fields,
        warnings,
        required_keys=required,
        confidence_threshold=definition.confidence_threshold,
    )

    candidates = collect_field_candidates(definition, text, layout=layout)
    extras["field_candidates"] = candidates
    extras["extraction_model"] = definition.key
    return fields, warnings, status, extras


def collect_field_candidates(
    definition: ExtractionModelDefinition,
    text: str,
    *,
    layout: PageLayout | None = None,
    limit: int = 3,
) -> dict[str, list[dict[str, Any]]]:
    """Top alternative candidates per field for the review UI."""
    out: dict[str, list[dict[str, Any]]] = {}
    for fdef in definition.fields:
        labels = list(fdef.aliases)
        if fdef.label and fdef.label not in labels:
            labels.insert(0, fdef.label)
        if not labels and not fdef.pattern:
            continue
        found = find_label_value(
            text,
            labels or [fdef.key.replace("_", " ")],
            value_pattern=fdef.pattern,
            layout=layout,
        )
        rows: list[dict[str, Any]] = []
        for cand in found[:limit]:
            rows.append(
                {
                    "value": cand.raw,
                    "raw_text": cand.raw,
                    "confidence": cand.score,
                    "label": cand.label,
                    "bbox": cand.bbox,
                    "page": cand.source_page,
                }
            )
        if rows:
            out[fdef.key] = rows
    return out


def _merge_prefer_existing(
    primary: dict[str, ExtractedField],
    secondary: dict[str, ExtractedField],
    *,
    document_type: str | None = None,
) -> dict[str, ExtractedField]:
    merged = dict(primary)
    for key, item in secondary.items():
        existing = merged.get(key)
        if existing is not None and existing.value is not None:
            continue
        if document_type == "cv" and not _cv_gap_fill_ok(key, item):
            continue
        merged[key] = item
    return merged


def _cv_gap_fill_ok(key: str, item: ExtractedField) -> bool:
    """Generic search must not invent a LinkedIn URL or a location from skills."""
    value = item.value
    if key == "linkedin_url":
        return isinstance(value, str) and "linkedin.com" in value.lower()
    if key == "location":
        if not isinstance(value, str):
            return False
        if len(value) > 80:
            return False
        if re.search(
            r"(?i)\b(react|node\.?js|geospatial|geofencing|tailwind|mongodb|skills)\b",
            value,
        ):
            return False
    return True


def ranker_version_label() -> str:
    import hashlib
    from pathlib import Path

    path = Path(settings.CANDIDATE_RANKER_MODEL_PATH)
    if settings.ENABLE_CANDIDATE_RANKER and path.is_file():
        sha = hashlib.sha256(path.read_bytes()).hexdigest()[:8]
        return f"lightgbm_{sha}"
    return "heuristic_v1"
