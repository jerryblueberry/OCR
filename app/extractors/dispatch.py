from __future__ import annotations

import re
from typing import TYPE_CHECKING

from app.extractors.cv import extract_cv_fields
from app.extractors.discovery import discover_essentials
from app.extractors.drivers_licence import extract_drivers_licence_fields
from app.extractors.first_aid import extract_first_aid_fields
from app.extractors.insurance_policy import extract_insurance_policy_fields
from app.extractors.liability_insurance import extract_liability_insurance_fields
from app.extractors.ndis_orientation import extract_ndis_orientation_fields
from app.extractors.ndis_worker_screening import extract_ndis_worker_screening_fields
from app.extractors.police_check import extract_police_check_fields
from app.extractors.statutory_declaration import extract_statutory_declaration_fields
from app.extractors.training_certificate import extract_training_certificate_fields
from app.extractors.vaccination import extract_vaccination_fields
from app.extractors.vehicle_registration import extract_vehicle_registration_fields
from app.extractors.vevo import extract_vevo_fields
from app.extractors.visa_grant import extract_visa_grant_fields
from app.extractors.wwcc import extract_wwcc_fields
from app.registry.loader import get_document_type
from app.schemas.common import ExtractedField, WarningItem
from app.validators.common import run_validators

if TYPE_CHECKING:
    from app.ocr.page_layout import PageLayout

SPECIALIZED = {
    "first_aid_certificate": extract_first_aid_fields,
    "wwcc": extract_wwcc_fields,
    "drivers_licence": extract_drivers_licence_fields,
    "ndis_worker_screening": extract_ndis_worker_screening_fields,
    "ndis_orientation_certificate": extract_ndis_orientation_fields,
    "police_check": extract_police_check_fields,
    "statutory_declaration": extract_statutory_declaration_fields,
    "visa_grant": extract_visa_grant_fields,
    "insurance_policy": extract_insurance_policy_fields,
    "liability_insurance": extract_liability_insurance_fields,
    "training_certificate": extract_training_certificate_fields,
    "vaccination": extract_vaccination_fields,
    "vevo": extract_vevo_fields,
    "vehicle_registration": extract_vehicle_registration_fields,
    "cv": extract_cv_fields,
}

# Extractors that accept optional layout=PageLayout
_LAYOUT_AWARE = {"first_aid_certificate"}


def extract_for_type(
    document_type: str,
    text: str,
    source_page: int | None,
    layout: PageLayout | None = None,
    *,
    use_llm: bool = False,
    use_llm_rag: bool | None = None,
    rag_candidate_types: list[str] | None = None,
) -> tuple[dict[str, ExtractedField], list[WarningItem], str, dict]:
    """
    Extract fields for a document type.

    Always runs universal discovery and:
      - uses it as the primary extractor for `unknown`
      - fills missing fields for known types
    Returns (fields, warnings, status, extras).
    extras may include matched_variant id.
    """
    warnings: list[WarningItem] = []
    discovered, extras = discover_essentials(text, source_page=source_page)

    if document_type == "unknown":
        fields = dict(discovered)
        extras["unseen_document"] = True
        warnings.append(
            WarningItem(
                code="UNKNOWN_DOCUMENT_TYPE",
                field=None,
                message="Document type unclear — returned discovery fields for review",
            )
        )
        base_unknown = get_document_type("unknown")
        if base_unknown is not None:
            fields, warnings = _apply_gapfill_before_llm(
                spec=base_unknown,
                fields=fields,
                text=text,
                source_page=source_page,
                warnings=warnings,
            )
            from app.llm.fallback_service import apply_local_llm_fallback

            from app.extractors.canonicalise import canonicalise_fields
            from app.extractors.consistency import apply_consistency

            fields, canon_w = canonicalise_fields(base_unknown, fields, text=text)
            warnings.extend(canon_w)
            fields, llm_warnings, llm_extras = apply_local_llm_fallback(
                spec=base_unknown,
                fields=fields,
                text=text,
                source_page=source_page,
                use_llm=use_llm,
                use_llm_rag=use_llm_rag,
                rag_candidate_types=rag_candidate_types,
                unseen_document=True,
            )
            warnings.extend(llm_warnings)
            extras.update(llm_extras)
            fields, canon2 = canonicalise_fields(base_unknown, fields, text=text)
            warnings.extend(canon2)
            if settings_enable_grounding():
                from app.extractors.grounding import apply_global_grounding

                fields, ground_warnings = apply_global_grounding(fields, text)
                warnings.extend(ground_warnings)
            fields, cons_w = apply_consistency(base_unknown, fields, text=text)
            warnings.extend(cons_w)
            fields, warnings, extras = _maybe_llm_repair(
                spec=base_unknown,
                fields=fields,
                text=text,
                source_page=source_page,
                use_llm=use_llm,
                use_llm_rag=use_llm_rag,
                rag_candidate_types=rag_candidate_types,
                unseen_document=True,
                warnings=warnings,
                extras=extras,
            )
        warnings.extend(
            run_validators(
                fields,
                [],
                confidence_threshold=0.7,
                required_keys=[],
            )
        )
        warnings = _dedupe_warnings(warnings)
        return fields, warnings, "needs_review", extras

    base_spec = get_document_type(document_type)
    if base_spec is None:
        # Unseen / not-yet-registered type: discovery + optional LLM on unknown schema.
        warnings.append(
            WarningItem(
                code="UNSUPPORTED_DOCUMENT_TYPE",
                field=None,
                message=f"Unknown document type: {document_type}",
            )
        )
        fields = dict(discovered)
        extras["unseen_document"] = True
        extras["requested_document_type"] = document_type
        fallback_spec = get_document_type("unknown")
        if fallback_spec is not None:
            fields, warnings = _apply_gapfill_before_llm(
                spec=fallback_spec,
                fields=fields,
                text=text,
                source_page=source_page,
                warnings=warnings,
            )
            from app.llm.fallback_service import apply_local_llm_fallback

            from app.extractors.canonicalise import canonicalise_fields
            from app.extractors.consistency import apply_consistency

            fields, canon_w = canonicalise_fields(fallback_spec, fields, text=text)
            warnings.extend(canon_w)
            fields, llm_warnings, llm_extras = apply_local_llm_fallback(
                spec=fallback_spec,
                fields=fields,
                text=text,
                source_page=source_page,
                use_llm=use_llm,
                use_llm_rag=use_llm_rag,
                rag_candidate_types=rag_candidate_types,
                unseen_document=True,
            )
            warnings.extend(llm_warnings)
            extras.update(llm_extras)
            fields, canon2 = canonicalise_fields(fallback_spec, fields, text=text)
            warnings.extend(canon2)
            if settings_enable_grounding():
                from app.extractors.grounding import apply_global_grounding

                fields, ground_warnings = apply_global_grounding(fields, text)
                warnings.extend(ground_warnings)
            fields, cons_w = apply_consistency(fallback_spec, fields, text=text)
            warnings.extend(cons_w)
            fields, warnings, extras = _maybe_llm_repair(
                spec=fallback_spec,
                fields=fields,
                text=text,
                source_page=source_page,
                use_llm=use_llm,
                use_llm_rag=use_llm_rag,
                rag_candidate_types=rag_candidate_types,
                unseen_document=True,
                warnings=warnings,
                extras=extras,
            )
        warnings = _dedupe_warnings(warnings)
        return fields, warnings, "needs_review", extras

    # Shared schema-driven path (specialised-first for known types).
    from app.platform.runtime import extract_with_spec

    return extract_with_spec(
        base_spec,
        text,
        source_page,
        layout=layout,
        prefer_specialised=True,
        use_llm=use_llm,
        use_llm_rag=use_llm_rag,
        rag_candidate_types=rag_candidate_types,
    )


def settings_enable_grounding() -> bool:
    from app.core.config import settings

    return bool(settings.ENABLE_GLOBAL_GROUNDING)


def _apply_gapfill_before_llm(
    *,
    spec,
    fields: dict[str, ExtractedField],
    text: str,
    source_page: int | None,
    warnings: list[WarningItem],
) -> tuple[dict[str, ExtractedField], list[WarningItem]]:
    """Deterministic local gap-fill before LLM (same order as known-type path)."""
    from app.core.config import settings
    from app.extractors.local_gapfill import apply_local_gapfill

    if not settings.ENABLE_LOCAL_GAPFILL:
        return fields, warnings
    required = [key for key, fspec in spec.fields.items() if fspec.required]
    if not any(
        fields.get(k) is None or fields[k].value is None for k in (required or spec.fields)
    ):
        return fields, warnings
    fields, gap_warnings = apply_local_gapfill(
        spec=spec,
        fields=fields,
        text=text,
        source_page=source_page,
        layout=None,
        only_required=bool(required),
    )
    warnings.extend(gap_warnings)
    return fields, warnings


def _maybe_llm_repair(
    *,
    spec,
    fields: dict[str, ExtractedField],
    text: str,
    source_page: int | None,
    use_llm: bool,
    use_llm_rag: bool | None,
    rag_candidate_types: list[str] | None,
    unseen_document: bool,
    warnings: list[WarningItem],
    extras: dict,
) -> tuple[dict[str, ExtractedField], list[WarningItem], dict]:
    from app.core.config import settings
    from app.llm.fallback_service import apply_local_llm_fallback
    from app.llm.policy import llm_fallback_allowed
    from app.llm.repair import repair_field_keys

    if not (
        use_llm
        and settings.ENABLE_LLM_FIELD_REPAIR
        and llm_fallback_allowed(use_llm=use_llm)
    ):
        return fields, warnings, extras
    repair_keys = repair_field_keys(warnings, fields)
    if not repair_keys:
        return fields, warnings, extras
    from copy import deepcopy

    prior_assist = extras.get("llm_assist")
    snapshot = {k: deepcopy(fields.get(k)) for k in repair_keys}
    fields, repair_warnings, repair_extras = apply_local_llm_fallback(
        spec=spec,
        fields=fields,
        text=text,
        source_page=source_page,
        use_llm=use_llm,
        use_llm_rag=use_llm_rag,
        rag_candidate_types=rag_candidate_types,
        unseen_document=unseen_document,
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
    extras["llm_repair_fields"] = list(repair_keys)
    if repair_failed:
        for key, previous in snapshot.items():
            if previous is not None:
                fields[key] = previous
        extras["llm_repair_skipped"] = repair_assist.get("skipped_reason")
        if isinstance(prior_assist, dict) and prior_assist.get("invoked"):
            extras["llm_assist"] = prior_assist
        warnings.extend(
            w for w in repair_warnings if w.code != "LOCAL_LLM_CANDIDATE"
        )
    else:
        warnings.extend(repair_warnings)
        extras.update(
            {
                k: v
                for k, v in repair_extras.items()
                if k.startswith("llm_") or k.startswith("local_llm")
            }
        )
    if settings_enable_grounding():
        from app.extractors.grounding import apply_global_grounding

        fields, ground2 = apply_global_grounding(fields, text)
        warnings.extend(ground2)
    from app.extractors.canonicalise import canonicalise_fields
    from app.extractors.consistency import apply_consistency

    fields, canon_r = canonicalise_fields(spec, fields, text=text)
    warnings.extend(canon_r)
    fields, cons_r = apply_consistency(spec, fields, text=text)
    warnings.extend(cons_r)
    return fields, warnings, extras


def _post_process(
    document_type: str,
    text: str,
    fields: dict[str, ExtractedField],
    warnings: list[WarningItem],
) -> None:
    if document_type == "qualification_certificate":
        code_field = fields.get("qualification_code")
        if code_field and code_field.value is None:
            match = re.search(r"\bCHC\d{5}\b", text, flags=re.IGNORECASE)
            if match:
                code_field.value = match.group(0).upper()
                code_field.raw_text = match.group(0)
                code_field.confidence = 0.8
        from app.extractors.qualification import enrich_qualification_fields

        warnings.extend(enrich_qualification_fields(text, fields))


def _dedupe_warnings(warnings: list[WarningItem]) -> list[WarningItem]:
    seen: set[tuple[str, str | None]] = set()
    out: list[WarningItem] = []
    for warning in warnings:
        key = (warning.code, warning.field)
        if key in seen:
            continue
        seen.add(key)
        out.append(warning)
    return out
