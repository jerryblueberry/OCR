"""Builds the stable API response from pipeline + registry extractors."""

from __future__ import annotations

import hashlib
import time

from app.classifiers.rules_classifier import classify_document
from app.compliance.engine import build_compliance, fuzzy_name_match_score
from app.core.config import settings
from app.core.errors import PipelineError
from app.core.logging import field_counts, get_logger, log_extraction_audit, log_stage
from app.messaging.user_messages import enrich_extraction_response
from app.extractors.base import field as make_field
from app.extractors.dispatch import extract_for_type
from app.host_contract.projection import project_fields_for_host
from app.normalisers.names import looks_like_person_name, normalise_person_name
from app.ocr.mrz import extract_mrz_from_text, mrz_yymmdd_to_au
from app.ocr.page_layout import PageLayout
from app.platform.definitions import ExtractionModelDefinition
from app.platform.runtime import ranker_version_label, run_model
from app.schemas.common import (
    BarcodePayload,
    CandidateType,
    DocumentExtractionResponse,
    FieldCandidate,
    WarningItem,
)
from app.schemas.pipeline import PipelineResult
from app.services.document_segments import segment_document_pages
from app.services.pipeline import run_text_pipeline

logger = get_logger(__name__)


def _combined_text(pipeline: PipelineResult) -> str:
    return "\n".join(page.text for page in pipeline.pages if page.text).strip()


def _primary_source_page(pipeline: PipelineResult) -> int | None:
    for page in pipeline.pages:
        if page.text.strip():
            return page.page_number
    return 1 if pipeline.pages else None


def _build_page_layout(pipeline: PipelineResult) -> PageLayout | None:
    pages: list[tuple[int, list, tuple[float, float] | None]] = []
    for page in pipeline.pages:
        if not page.lines:
            continue
        size = None
        if page.page_width and page.page_height:
            size = (page.page_width, page.page_height)
        pages.append((page.page_number, page.lines, size))
    if not pages:
        return None
    return PageLayout.from_pages(pages)


def _collect_barcodes(pipeline: PipelineResult) -> list[BarcodePayload]:
    out: list[BarcodePayload] = []
    for page in pipeline.pages:
        for item in page.barcodes or []:
            out.append(
                BarcodePayload(
                    value=item.get("value", ""),
                    symbology=item.get("symbology", "qr"),
                    bbox=item.get("bbox"),
                    source_page=page.page_number,
                )
            )
    return [b for b in out if b.value]


def _apply_mrz_gapfill(fields: dict, text: str, extras: dict) -> None:
    mrz = extract_mrz_from_text(text)
    if mrz is None:
        return
    extras["mrz"] = {
        "document_type": mrz.document_type,
        "issuing_country": mrz.issuing_country,
        "surname": mrz.surname,
        "given_names": mrz.given_names,
        "passport_number": mrz.passport_number,
        "nationality": mrz.nationality,
        "date_of_birth": mrz_yymmdd_to_au(mrz.date_of_birth),
        "expiry_date": mrz_yymmdd_to_au(mrz.expiry_date),
        "sex": mrz.sex,
        "checksum_ok": mrz.checksum_ok,
    }
    name = " ".join(p for p in [mrz.given_names, mrz.surname] if p).strip()
    mappings = [
        ("full_name", name, 0.95 if mrz.checksum_ok else 0.7),
        ("passport_number", mrz.passport_number, 0.95 if mrz.checksum_ok else 0.7),
        (
            "date_of_birth",
            mrz_yymmdd_to_au(mrz.date_of_birth),
            0.95 if mrz.checksum_ok else 0.7,
        ),
        (
            "expiry_date",
            mrz_yymmdd_to_au(mrz.expiry_date),
            0.95 if mrz.checksum_ok else 0.7,
        ),
        ("country", mrz.issuing_country, 0.8),
    ]
    for key, value, conf in mappings:
        if not value or key not in fields:
            continue
        current = fields.get(key)
        if current is None or current.value is None:
            fields[key] = make_field(
                value,
                raw_text="|".join(mrz.raw_lines)[:120],
                confidence=conf,
                source_page=1,
                source="ocr",
            )


def _stage(timings: dict[str, float], name: str, started: float) -> None:
    timings[name] = (time.perf_counter() - started) * 1000
    log_stage(logger, name, timings[name])


def _build_extraction_context(
    *,
    existing: object,
    use_llm: bool,
    document_type: str,
    hinted_document_type: str | None,
    classified_document_type: str | None,
    classification_confidence: float | None,
    top_candidate_types: list,
    unseen_document: bool,
    llm_assist: dict | None,
) -> dict:
    """Stable, frontend-safe context for known + unseen docs (no OCR/PII blobs)."""
    ctx: dict = dict(existing) if isinstance(existing, dict) else {}
    hinted = hinted_document_type or None
    classified = classified_document_type or None
    # Prefer an explicit type_source from classification / confirm (rules|llm_confirm|…).
    explicit = None
    if isinstance(existing, dict):
        explicit = existing.get("type_source")
    if explicit in {"rules", "llm_confirm", "host_hint", "unknown"}:
        type_source = str(explicit)
    elif hinted and hinted not in {"unknown"} and document_type == hinted:
        type_source = "host_hint"
    elif classified and document_type == classified and document_type != "unknown":
        type_source = "rules"
    elif document_type == "unknown" or unseen_document:
        type_source = "unknown"
    else:
        type_source = "resolved"

    mode = "ocr_plus_llm" if use_llm else "ocr_only"
    if llm_assist and llm_assist.get("invoked"):
        mode = "ocr_plus_llm"
    elif use_llm and llm_assist and not llm_assist.get("invoked"):
        mode = "ocr_plus_llm_skipped"

    top_types = []
    for item in top_candidate_types or []:
        dtype = getattr(item, "document_type", None) or getattr(item, "type", None)
        if dtype is None and isinstance(item, dict):
            dtype = item.get("document_type") or item.get("type")
        if dtype:
            top_types.append(str(dtype))

    reasoning = ctx.get("reasoning")
    if not reasoning:
        if unseen_document or document_type == "unknown":
            reasoning = (
                "Document type was unclear or unseen. Discovery extracted essentials; "
                + (
                    "LLM assist was requested to fill remaining gaps."
                    if use_llm
                    else "LLM assist was not requested (use_llm=false)."
                )
            )
        else:
            reasoning = (
                "OCR and specialised extractors ran first. "
                + (
                    "LLM assist was requested for remaining gaps."
                    if use_llm
                    else "LLM assist was not requested (use_llm=false)."
                )
            )

    ctx.update(
        {
            "mode": mode,
            "document_type": document_type,
            "hinted_document_type": hinted,
            "classified_document_type": classified,
            "classification_confidence": classification_confidence,
            "type_source": type_source,
            "unseen_document": bool(unseen_document or document_type == "unknown"),
            "top_candidate_types": top_types[:5],
            "use_llm_requested": bool(use_llm),
            "reasoning": reasoning,
        }
    )
    if llm_assist:
        ctx["llm_invoked"] = bool(llm_assist.get("invoked"))
        ctx["llm_skipped_reason"] = llm_assist.get("skipped_reason")
    return ctx


async def process_document_from_url(
    *,
    document_id: str,
    file_url: str,
    mime_type: str | None = None,
    hinted_document_type: str | None = None,
    worker_registered_name: str | None = None,
    local_path=None,
    file_sha256: str | None = None,
    delete_local: bool = True,
    target_fields: list[str] | None = None,
    residency_status: str | None = None,
    certification_type_name: str | None = None,
    model_definition: ExtractionModelDefinition | None = None,
    model_version: int | None = None,
    ocr_engine: str | None = None,
    compliance_profile: str | None = "aged_care",
    provider_program: str | None = None,
    use_llm: bool = False,
    use_llm_rag: bool | None = None,
) -> tuple[DocumentExtractionResponse, dict]:
    _ = mime_type
    warnings: list[WarningItem] = []
    document_type = hinted_document_type or "unknown"
    total_started = time.perf_counter()
    timings: dict[str, float] = {}
    host_mode = bool(target_fields)
    field_candidates: dict[str, list[FieldCandidate]] = {}
    extraction_model_key: str | None = None
    extraction_model_version: int | None = model_version

    try:
        pipeline = await run_text_pipeline(
            file_url=file_url,
            document_id=document_id,
            local_path=local_path,
            file_sha256=file_sha256,
            delete_local=delete_local,
        )
        timings.update(pipeline.timings_ms)

        for item in pipeline.warnings:
            if ":" in item:
                code, message = item.split(":", 1)
                warnings.append(
                    WarningItem(code=code.strip(), message=message.strip(), field=None)
                )
            else:
                warnings.append(WarningItem(code=item, message=item, field=None))

        if pipeline.text_source == "none":
            warnings.append(
                WarningItem(
                    code="TEXT_EXTRACTION_FAILED",
                    message="No usable text found",
                    field=None,
                )
            )
            response = DocumentExtractionResponse(
                document_id=document_id,
                document_type=document_type,
                document_title_detected=None,
                classification_confidence=None,
                extraction_status="failed",
                fields={},
                warnings=warnings,
                file_url=file_url,
            )
            timings["total"] = (time.perf_counter() - total_started) * 1000
            pipeline.timings_ms = timings
            return response, _build_db_payload(response, pipeline)

        text = _combined_text(pipeline)
        barcodes = _collect_barcodes(pipeline)

        started = time.perf_counter()
        segments = segment_document_pages(
            pipeline.pages, hinted_document_type=hinted_document_type
        )
        _stage(timings, "segment", started)

        started = time.perf_counter()
        classification = classify_document(text, hinted_document_type)
        # Constrained LLM confirm only on close race / unknown / hint mismatch.
        # Never invents types; on failure keeps the rules winner.
        if use_llm and settings.ENABLE_LOCAL_LLM:
            try:
                from app.llm.chains.type_confirm import maybe_confirm_classification

                classification = maybe_confirm_classification(
                    text=text,
                    classification=classification,
                    hinted_document_type=hinted_document_type,
                )
            except Exception:  # noqa: BLE001 — soft-fail; keep rules result
                classification = dict(classification)
                classification.setdefault("type_source", "rules")
        _stage(timings, "classify", started)
        classified_type = classification["document_type"]
        document_type = classified_type
        # If multi-doc segments disagree, prefer first non-unknown segment type
        # when whole-doc classification is unknown.
        if document_type == "unknown" and segments:
            for seg in segments:
                if seg.document_type != "unknown":
                    document_type = seg.document_type
                    break
        for item in classification.get("warnings") or []:
            warnings.append(WarningItem(**item))

        # Host contract: prefer hint, but when the classifier is clearly more
        # confident (e.g. host "Other"/wrong cert row), extract with classified
        # type so fields are accurate; still warn HINT_MISMATCH for the UI.
        if hinted_document_type and hinted_document_type not in {None, "unknown"}:
            if classified_type != hinted_document_type:
                use_classified = _prefer_classified_over_hint(
                    hinted_document_type=hinted_document_type,
                    classified_type=classified_type,
                    classification=classification,
                )
                if not any(w.code == "HINT_MISMATCH" for w in warnings):
                    warnings.append(
                        WarningItem(
                            code="HINT_MISMATCH",
                            field=None,
                            message=(
                                "Hinted document type disagrees with content "
                                "classification — extracting with "
                                + (
                                    "classified type"
                                    if use_classified
                                    else "host hint"
                                )
                            ),
                        )
                    )
                document_type = (
                    classified_type if use_classified else hinted_document_type
                )
            else:
                document_type = hinted_document_type

        source_page = _primary_source_page(pipeline)
        layout = _build_page_layout(pipeline)
        rag_candidate_types = [
            str(item.get("document_type"))
            for item in (classification.get("top_candidate_types") or [])
            if isinstance(item, dict) and item.get("document_type")
        ]
        started = time.perf_counter()
        if model_definition is not None:
            extraction_model_key = model_definition.key
            document_type = model_definition.document_type
            if document_type == "generic":
                document_type = model_definition.key
            fields, extract_warnings, status, extras = run_model(
                model_definition,
                text,
                source_page=source_page,
                layout=layout,
                use_llm=use_llm,
                use_llm_rag=use_llm_rag,
                rag_candidate_types=rag_candidate_types or None,
            )
            raw_cands = extras.get("field_candidates") or {}
            for key, rows in raw_cands.items():
                field_candidates[key] = [
                    FieldCandidate.model_validate(row) for row in rows
                ]
        else:
            fields, extract_warnings, status, extras = extract_for_type(
                document_type,
                text,
                source_page,
                layout=layout,
                use_llm=use_llm,
                use_llm_rag=use_llm_rag,
                rag_candidate_types=rag_candidate_types or None,
            )
        _apply_mrz_gapfill(fields, text, extras)
        _stage(timings, "extract", started)
        timings["validate"] = timings.get("extract", 0) * 0.15
        warnings.extend(extract_warnings)

        top_candidates = [
            CandidateType(**item)
            for item in (classification.get("top_candidate_types") or [])
        ]

        # Same path for worker self-serve and admin host proxy: strip honorifics
        # (Mr/Mrs/Sir/Madam/…) on both sides, keep raw_text, then fuzzy-match.
        # Skip mismatch when OCR grabbed a header/motto instead of a person name.
        registered = normalise_person_name(worker_registered_name)
        extracted_name = None
        full_name_field = fields.get("full_name")
        if full_name_field is not None and full_name_field.value is not None:
            raw_name = str(full_name_field.value)
            cleaned_name = normalise_person_name(raw_name)
            if cleaned_name and cleaned_name != raw_name:
                fields["full_name"] = full_name_field.model_copy(
                    update={
                        "value": cleaned_name,
                        "raw_text": full_name_field.raw_text or raw_name,
                    }
                )
                extracted_name = cleaned_name
            else:
                extracted_name = cleaned_name or raw_name

        extracted_is_person = looks_like_person_name(extracted_name)
        match_score = (
            fuzzy_name_match_score(extracted_name, registered)
            if extracted_is_person
            else None
        )
        if extracted_name and not extracted_is_person:
            warnings.append(
                WarningItem(
                    code="NAME_NOT_PERSON",
                    field="full_name",
                    message=(
                        "Extracted text does not look like a personal name "
                        "(e.g. country header). Name match skipped — confirm manually."
                    ),
                )
            )

        matched_variant = extras.get("matched_variant")
        started = time.perf_counter()
        compliance = build_compliance(
            document_type=document_type,
            fields=fields,
            worker_registered_name=registered if extracted_is_person else None,
            name_match_score=match_score,
            validator_warnings=warnings,
            compliance_profile=compliance_profile or "aged_care",
            provider_program=provider_program,
        )
        compliance.matched_variant = matched_variant
        _stage(timings, "compliance", started)

        # Name mismatch vs worker profile always routes to review.
        if (
            registered
            and extracted_is_person
            and match_score is not None
            and match_score < 0.55
            and extracted_name
        ):
            warnings.append(
                WarningItem(
                    code="NAME_MISMATCH",
                    field="full_name",
                    message="Extracted name does not match worker registered name",
                )
            )
            status = "needs_review"

        # Photo quality / type uncertainty must never auto-complete.
        if {w.code for w in warnings} & {
            "RETAKE_PHOTO",
            "BLURRY",
            "LOW_RES",
            "GLARE",
            "CROPPED",
            "UNGROUNDED_VALUE",
            "NAME_MISMATCH",
        }:
            status = "needs_review"

        extras = dict(extras or {})
        extras["use_llm"] = bool(use_llm)
        if use_llm_rag is not None:
            extras["use_llm_rag"] = bool(use_llm_rag)
        prior_ctx = (
            dict(extras["extraction_context"])
            if isinstance(extras.get("extraction_context"), dict)
            else {}
        )
        if classification.get("type_source"):
            prior_ctx["type_source"] = classification.get("type_source")
        if classification.get("type_confirm"):
            prior_ctx["type_confirm"] = classification.get("type_confirm")
        extras["extraction_context"] = _build_extraction_context(
            existing=prior_ctx,
            use_llm=bool(use_llm),
            document_type=document_type,
            hinted_document_type=hinted_document_type,
            classified_document_type=classified_type,
            classification_confidence=classification.get("confidence"),
            top_candidate_types=top_candidates,
            unseen_document=bool(extras.get("unseen_document"))
            or document_type == "unknown",
            llm_assist=extras.get("llm_assist")
            if isinstance(extras.get("llm_assist"), dict)
            else None,
        )
        if residency_status:
            extras["residency_status"] = residency_status
        if certification_type_name:
            extras["certification_type_name"] = certification_type_name

        host_field_mode = False
        if host_mode and target_fields:
            projected, proj_warnings, internal = project_fields_for_host(
                document_type=document_type,
                internal_fields=fields,
                target_fields=target_fields,
            )
            extras["fields_internal"] = {
                k: v.model_dump(mode="json") for k, v in internal.items()
            }
            extras["target_fields"] = list(target_fields)
            fields = projected
            warnings.extend(proj_warnings)
            host_field_mode = True
            # Recompute status: missing host target fields → needs_review
            if any(w.code == "FIELD_MISSING" for w in proj_warnings):
                status = "needs_review"

        response = DocumentExtractionResponse(
            document_id=document_id,
            document_type=document_type,
            document_title_detected=classification.get("document_title_detected"),
            classification_confidence=classification.get("confidence"),
            extraction_status=status,  # type: ignore[arg-type]
            fields=fields,
            warnings=warnings,
            file_url=file_url,
            name_match_score=match_score,
            top_candidate_types=top_candidates,
            extras=extras,
            compliance=compliance,
            document_segments=segments,
            barcodes=barcodes,
            matched_variant=matched_variant,
            residency_status=residency_status,
            certification_type_name=certification_type_name,
            host_field_mode=host_field_mode,
            extraction_model=extraction_model_key,
            extraction_model_version=extraction_model_version,
            ocr_engine=ocr_engine or settings.OCR_ENGINE,
            ranker_version=ranker_version_label(),
            field_candidates=field_candidates,
            pipeline_version=settings.PIPELINE_VERSION,
        )
        response = enrich_extraction_response(response)
        timings["total"] = (time.perf_counter() - total_started) * 1000
        pipeline.timings_ms = timings
        log_extraction_audit(
            logger,
            document_id=document_id,
            document_type=document_type,
            status=status,
            text_source=pipeline.text_source,
            fields=fields,
            warnings=response.warnings,
            classification_confidence=classification.get("confidence"),
            matched_variant=matched_variant,
            compliance_overall=compliance.overall,
            timings_ms=timings,
            host_field_mode=host_field_mode,
        )
        # Stash lean-log hints for the API layer banner.
        extras = dict(response.extras or {})
        extras["_log"] = {
            "text_source": pipeline.text_source,
            "pages": len(pipeline.pages or []),
            "timings_ms": timings,
        }
        response.extras = extras
        return response, _build_db_payload(response, pipeline, classification)
    except PipelineError as exc:
        warnings.append(
            WarningItem(code=exc.code, message=exc.message, field=None)
        )
        response = enrich_extraction_response(
            DocumentExtractionResponse(
                document_id=document_id,
                document_type=document_type,
                document_title_detected=None,
                classification_confidence=None,
                extraction_status="failed",
                fields={},
                warnings=warnings,
                file_url=file_url,
            )
        )
        timings["total"] = (time.perf_counter() - total_started) * 1000
        db_payload = response.model_dump(mode="json")
        db_payload["page_texts"] = []
        db_payload["timings_ms"] = timings
        db_payload["pipeline_version"] = settings.PIPELINE_VERSION
        return response, db_payload


def _prefer_classified_over_hint(
    *,
    hinted_document_type: str,
    classified_type: str,
    classification: dict,
) -> bool:
    """
    When host hint is wrong (common for Mongo \"Other\" rows), trust a clear
    classifier winner so specialised extractors run on the real document type.
    """
    if not classified_type or classified_type in {"unknown", ""}:
        return False
    if classified_type == hinted_document_type:
        return False
    classified_conf = float(classification.get("confidence") or 0.0)
    if classified_conf < 0.75:
        return False
    hint_conf = 0.0
    for item in classification.get("top_candidate_types") or []:
        if not isinstance(item, dict):
            continue
        if item.get("document_type") == hinted_document_type:
            hint_conf = float(item.get("confidence") or 0.0)
            break
    # Require a clear margin so we do not flip on near-ties.
    return classified_conf >= hint_conf + 0.15


def _build_db_payload(
    response: DocumentExtractionResponse,
    pipeline: PipelineResult,
    classification: dict | None = None,
) -> dict:
    payload = response.model_dump(mode="json")
    payload["page_texts"] = [page.to_dict() for page in pipeline.pages]
    payload["timings_ms"] = pipeline.timings_ms
    payload["media_type"] = pipeline.media_type
    payload["text_source"] = pipeline.text_source
    payload["pipeline_version"] = settings.PIPELINE_VERSION
    payload["file_sha256"] = pipeline.file_sha256
    extras = payload.get("extras") if isinstance(payload.get("extras"), dict) else {}
    if "_log" in extras:
        extras = {k: v for k, v in extras.items() if k != "_log"}
        payload["extras"] = extras
    payload["use_llm"] = bool(extras.get("use_llm"))
    if settings.ENABLE_PAGE_HASH_CACHE_META:
        # Lightweight per-page hashes for future page-level cache / re-upload reuse.
        payload["page_hashes"] = [
            {
                "page_number": page.page_number,
                "sha256": hashlib.sha256(
                    (page.text or "").encode("utf-8")
                ).hexdigest(),
            }
            for page in pipeline.pages
        ]
    if classification:
        payload["classification_score"] = classification.get("score")
    return payload
