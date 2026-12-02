import time
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import PipelineError
from app.core.logging import field_counts, get_logger, log_stage, safe_url_ref
from app.core.request_log import (
    RequestTrace,
    apply_result_to_trace,
    strip_internal_log_extras,
)
from app.core.security import require_internal_api_key
from app.db.session import get_db
from app.models.document_extraction import DocumentExtraction, ProcessingStatus
from app.platform.registry import ModelNotFound, RegistryError, resolve
from app.schemas.common import (
    DocumentExtractionResponse,
    PatchDocumentFieldsRequest,
    ProcessDocumentRequest,
    WarningItem,
)
from app.messaging.user_messages import enrich_extraction_response
from app.observability.metrics import get_metrics
from app.services.corrections import apply_field_corrections, response_from_db_payload
from app.services.document_processor import process_document_from_url
from app.services.downloader import download_to_tempfile, validate_file_url
from app.services.host_response import apply_host_projection

router = APIRouter()
logger = get_logger(__name__)

_FAIL_CODES = {
    "DOWNLOAD_FAILED",
    "DISALLOWED_HOST",
    "FILE_TOO_LARGE",
    "UNSUPPORTED_FILE_TYPE",
    "TEXT_EXTRACTION_FAILED",
}

_CACHEABLE = {ProcessingStatus.EXTRACTED, ProcessingStatus.NEEDS_REVIEW}


@router.post(
    "/process",
    response_model=DocumentExtractionResponse,
    dependencies=[Depends(require_internal_api_key)],
)
async def process_document(
    payload: ProcessDocumentRequest,
    db: AsyncSession = Depends(get_db),
) -> DocumentExtractionResponse:
    file_url = str(payload.file_url)
    hinted_type = payload.resolved_document_type_hint()
    worker_name = payload.resolved_worker_name()
    mime_type = payload.resolved_mime_type()

    model_definition = None
    model_version = payload.model_version
    if payload.model_id:
        try:
            resolved = await resolve(
                db,
                payload.model_id,
                payload.model_version,
                workspace_id=payload.workspace_id or "default",
            )
            model_definition = resolved.definition
            model_version = resolved.version
        except ModelNotFound as exc:
            raise HTTPException(
                status_code=404,
                detail={"error_code": exc.code, "message": exc.message},
            ) from exc
        except RegistryError as exc:
            raise HTTPException(
                status_code=409,
                detail={"error_code": exc.code, "message": exc.message},
            ) from exc

    url_ref = safe_url_ref(file_url)
    caller_role = (payload.caller_role or "").strip() or None
    caller_user_id = (payload.caller_user_id or "").strip() or None
    caller_ref = _short_id(caller_user_id)
    if not settings.LOG_LEAN or settings.LOG_VERBOSE:
        logger.info(
            "process_start external_document_id=%s worker_id=%s hinted_type=%s "
            "residency=%s host_mode=%s force=%s use_llm=%s model_id=%s "
            "model_version=%s caller_role=%s caller_user=%s %s",
            payload.external_document_id,
            payload.worker_id or "-",
            hinted_type,
            payload.residency_status,
            bool(payload.target_fields),
            payload.force,
            payload.use_llm,
            payload.model_id,
            model_version,
            caller_role or "-",
            caller_ref,
            url_ref,
        )
    elif caller_role or caller_user_id:
        logger.info(
            "process_caller worker_id=%s caller_role=%s caller_user=%s",
            payload.worker_id or "-",
            caller_role or "-",
            caller_ref,
        )

    trace = RequestTrace(
        hinted_type=hinted_type,
        use_llm=bool(payload.use_llm),
        use_llm_rag=payload.use_llm_rag,
        force=bool(payload.force),
        url_hash=url_ref,
    )

    temp_path: Path | None = None
    file_sha256: str | None = None
    try:
        validate_file_url(file_url)
        started = time.perf_counter()
        temp_path, file_sha256 = await download_to_tempfile(file_url)
        download_ms = (time.perf_counter() - started) * 1000
        trace.download_ms = download_ms
        log_stage(logger, "download", download_ms)

        # LLM and OCR-only results must not share cache entries.
        if settings.ENABLE_RESULT_CACHE and not payload.force:
            cached = await _lookup_cache(
                db,
                file_sha256=file_sha256,
                hinted_document_type=hinted_type,
                model_id=payload.model_id,
                model_version=model_version,
                use_llm=bool(payload.use_llm),
            )
            if cached is not None:
                cached.external_document_id = payload.external_document_id
                cached.cache_hit = True
                if not any(w.code == "CACHE_HIT" for w in cached.warnings):
                    cached.warnings.append(
                        WarningItem(
                            code="CACHE_HIT",
                            message="Returned cached extraction for identical file hash",
                            field=None,
                        )
                    )
                cached = apply_host_projection(
                    cached,
                    target_fields=payload.target_fields,
                    residency_status=payload.residency_status,
                    certification_type_name=payload.certification_type_name,
                )
                if caller_role or caller_user_id:
                    extras = dict(cached.extras or {})
                    if caller_role:
                        extras["caller_role"] = caller_role
                    if caller_user_id:
                        extras["caller_user_id"] = caller_user_id
                    cached.extras = extras
                cached = enrich_extraction_response(cached)
                strip_internal_log_extras(cached)
                trace.cache_hit = True
                apply_result_to_trace(trace, result=cached)
                trace.emit()
                if not settings.LOG_LEAN or settings.LOG_VERBOSE:
                    logger.info(
                        "process_done document_id=%s status=%s cache_hit=true "
                        "fields_found=%s warning_codes=%s",
                        cached.document_id,
                        cached.extraction_status,
                        field_counts(cached.fields)["found"],
                        ",".join(sorted({w.code for w in cached.warnings})) or "-",
                    )
                get_metrics().record_extraction(
                    document_type=cached.document_type,
                    extraction_status=cached.extraction_status,
                    timings_ms=None,
                    cache_hit=True,
                )
                return cached

        record = DocumentExtraction(
            external_document_id=payload.external_document_id,
            worker_id=payload.worker_id,
            file_url=file_url,
            file_sha256=file_sha256,
            pipeline_version=settings.PIPELINE_VERSION,
            mime_type=mime_type,
            document_type=hinted_type or (
                model_definition.document_type if model_definition else "unknown"
            ),
            processing_status=ProcessingStatus.PROCESSING,
        )
        db.add(record)
        await db.flush()

        persist_started = time.perf_counter()
        result, db_payload = await process_document_from_url(
            document_id=str(record.id),
            file_url=file_url,
            mime_type=mime_type,
            hinted_document_type=hinted_type,
            worker_registered_name=worker_name,
            local_path=temp_path,
            file_sha256=file_sha256,
            delete_local=False,
            target_fields=payload.target_fields,
            residency_status=payload.residency_status,
            certification_type_name=payload.certification_type_name,
            model_definition=model_definition,
            model_version=model_version,
            ocr_engine=settings.OCR_ENGINE,
            compliance_profile=payload.compliance_profile or "aged_care",
            provider_program=payload.provider_program,
            use_llm=bool(payload.use_llm),
            use_llm_rag=payload.use_llm_rag,
        )
        result.external_document_id = payload.external_document_id
        if caller_role or caller_user_id:
            extras = dict(result.extras or {})
            if caller_role:
                extras["caller_role"] = caller_role
            if caller_user_id:
                extras["caller_user_id"] = caller_user_id
            result.extras = extras
            db_payload = dict(db_payload)
            db_payload["extras"] = extras

        record.file_sha256 = db_payload.get("file_sha256") or file_sha256
        record.pipeline_version = settings.PIPELINE_VERSION
        record.document_type = result.document_type
        record.extraction_data = db_payload
        if result.extraction_status == "failed":
            record.processing_status = ProcessingStatus.FAILED
            fail = next(
                (w for w in result.warnings if w.code in _FAIL_CODES),
                None,
            )
            record.error_message = (
                f"{fail.code}: {fail.message}" if fail else "failed"
            )
        elif result.extraction_status == "completed":
            record.processing_status = ProcessingStatus.EXTRACTED
            record.error_message = None
        else:
            record.processing_status = ProcessingStatus.NEEDS_REVIEW
            record.error_message = None

        await db.commit()
        await db.refresh(record)
        persist_ms = (time.perf_counter() - persist_started) * 1000
        log_stage(logger, "persist", persist_ms)
        timings = dict(db_payload.get("timings_ms") or {})
        timings["persist"] = persist_ms
        if "total" in timings:
            timings["total"] = float(timings["total"]) + persist_ms
        log_meta = (result.extras or {}).get("_log") if isinstance(result.extras, dict) else None
        text_source = log_meta.get("text_source") if isinstance(log_meta, dict) else None
        pages = log_meta.get("pages") if isinstance(log_meta, dict) else None
        apply_result_to_trace(
            trace,
            result=result,
            timings=timings,
            text_source=text_source,
            pages=pages,
        )
        strip_internal_log_extras(result)
        trace.emit()
        if not settings.LOG_LEAN or settings.LOG_VERBOSE:
            logger.info(
                "process_done document_id=%s status=%s cache_hit=false "
                "fields_found=%s warning_codes=%s",
                record.id,
                result.extraction_status,
                field_counts(result.fields)["found"],
                ",".join(sorted({w.code for w in result.warnings})) or "-",
            )
        fail_code = None
        if result.extraction_status == "failed":
            fail = next((w for w in result.warnings if w.code in _FAIL_CODES), None)
            fail_code = fail.code if fail else "failed"
        get_metrics().record_extraction(
            document_type=result.document_type,
            extraction_status=result.extraction_status,
            timings_ms=timings,
            cache_hit=False,
            error_code=fail_code,
        )
        return result
    except PipelineError as exc:
        logger.warning(
            "process_failed code=%s message=%s %s",
            exc.code,
            exc.message,
            url_ref,
        )
        trace.status = "failed"
        trace.warning_codes = [exc.code]
        trace.emit()
        get_metrics().record_extraction(
            document_type=hinted_type or "unknown",
            extraction_status="failed",
            timings_ms=None,
            cache_hit=False,
            error_code=exc.code,
        )
        return _failed_process_response(
            payload,
            file_url=file_url,
            document_type=hinted_type or "unknown",
            code=exc.code,
            message=exc.message,
        )
    except Exception:
        logger.exception("process_unhandled")
        raise
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


@router.patch(
    "/{document_id}/fields",
    response_model=DocumentExtractionResponse,
    dependencies=[Depends(require_internal_api_key)],
)
async def patch_document_fields(
    document_id: str,
    payload: PatchDocumentFieldsRequest,
    db: AsyncSession = Depends(get_db),
) -> DocumentExtractionResponse:
    """Store human field corrections for review feedback / eval labels."""
    if not payload.fields:
        raise HTTPException(status_code=422, detail="fields must not be empty")

    try:
        doc_uuid = uuid.UUID(document_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid document_id") from exc

    record = await db.get(DocumentExtraction, doc_uuid)
    if record is None:
        raise HTTPException(status_code=404, detail="Document not found")
    if not record.extraction_data:
        raise HTTPException(status_code=409, detail="No extraction data to correct")

    current = response_from_db_payload(str(record.id), record.extraction_data)
    updated = apply_field_corrections(current, payload)

    from app.services.correction_log import append_correction_records

    append_correction_records(
        document_id=str(record.id),
        document_type=record.document_type or current.document_type,
        before=current,
        patch=payload,
        pipeline_version=getattr(record, "pipeline_version", None),
    )

    db_payload = dict(record.extraction_data)
    db_payload.update(updated.model_dump(mode="json"))
    db_payload["document_id"] = str(record.id)
    record.extraction_data = db_payload
    record.processing_status = ProcessingStatus.CONFIRMED
    record.error_message = None
    await db.commit()
    await db.refresh(record)

    # Continual RAG learning from confirmed human labels (optional).
    try:
        from app.llm.rag.learn import maybe_learn_from_confirmation

        maybe_learn_from_confirmation(
            document_type=record.document_type or updated.document_type,
            fields=updated.fields,
            extraction_data=record.extraction_data,
        )
    except Exception:  # noqa: BLE001
        pass

    logger.info(
        "fields_corrected document_id=%s corrected=%s reviewer=%s",
        record.id,
        ",".join(sorted(payload.fields.keys())),
        payload.reviewer_id or "-",
    )
    return updated


@router.get(
    "/{document_id}/ocr",
    dependencies=[Depends(require_internal_api_key)],
)
async def get_document_ocr(
    document_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Return stored OCR page texts and line bboxes for a processed document."""
    try:
        doc_uuid = uuid.UUID(document_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid document_id") from exc

    record = await db.get(DocumentExtraction, doc_uuid)
    if record is None:
        raise HTTPException(status_code=404, detail="Document not found")
    data = record.extraction_data or {}
    return {
        "document_id": str(record.id),
        "document_type": record.document_type,
        "page_texts": data.get("page_texts") or [],
        "text_source": data.get("text_source"),
        "ocr_engine": data.get("ocr_engine"),
        "pipeline_version": data.get("pipeline_version") or record.pipeline_version,
    }


def _failed_process_response(
    payload: ProcessDocumentRequest,
    *,
    file_url: str,
    document_type: str,
    code: str,
    message: str,
) -> DocumentExtractionResponse:
    """Stable JSON body for download/validation failures (no traceback)."""
    return enrich_extraction_response(
        DocumentExtractionResponse(
            document_id=str(uuid.uuid4()),
            external_document_id=payload.external_document_id,
            document_type=document_type,
            document_title_detected=None,
            classification_confidence=None,
            extraction_status="failed",
            fields={},
            warnings=[WarningItem(code=code, field=None, message=message)],
            file_url=file_url,
            residency_status=payload.residency_status,
            certification_type_name=payload.certification_type_name,
            pipeline_version=settings.PIPELINE_VERSION,
            ocr_engine=settings.OCR_ENGINE,
        )
    )


async def _lookup_cache(
    db: AsyncSession,
    *,
    file_sha256: str,
    hinted_document_type: str | None,
    model_id: str | None = None,
    model_version: int | None = None,
    use_llm: bool = False,
) -> DocumentExtractionResponse | None:
    stmt = (
        select(DocumentExtraction)
        .where(DocumentExtraction.file_sha256 == file_sha256)
        .where(DocumentExtraction.pipeline_version == settings.PIPELINE_VERSION)
        .where(DocumentExtraction.processing_status.in_(_CACHEABLE))
        .order_by(DocumentExtraction.created_at.desc())
        .limit(8)
    )
    rows = (await db.execute(stmt)).scalars().all()
    for row in rows:
        if hinted_document_type and row.document_type != hinted_document_type:
            continue
        data = row.extraction_data or {}
        cached_model = data.get("extraction_model")
        cached_ver = data.get("extraction_model_version")
        if model_id:
            if cached_model != model_id:
                continue
            if model_version is not None and cached_ver != model_version:
                continue
        elif cached_model:
            # Legacy/hint path must not reuse model-driven cache entries.
            continue
        cached_use_llm = bool(data.get("use_llm"))
        if not cached_use_llm:
            extras = data.get("extras") if isinstance(data.get("extras"), dict) else {}
            cached_use_llm = bool(extras.get("use_llm"))
        if cached_use_llm != bool(use_llm):
            continue
        try:
            payload = {
                key: data[key]
                for key in DocumentExtractionResponse.model_fields
                if key in data
            }
            payload["document_id"] = str(row.id)
            payload["cache_hit"] = True
            if "extraction_status" not in payload:
                if row.processing_status == ProcessingStatus.EXTRACTED:
                    payload["extraction_status"] = "completed"
                elif row.processing_status == ProcessingStatus.NEEDS_REVIEW:
                    payload["extraction_status"] = "needs_review"
                else:
                    continue
            if "fields" not in payload:
                continue
            return DocumentExtractionResponse.model_validate(payload)
        except Exception:  # noqa: BLE001
            continue
    return None


def _short_id(value: str | None) -> str:
    """Truncated id for logs (never full PII URLs / secrets)."""
    if not value:
        return "-"
    text = value.strip()
    if len(text) <= 10:
        return text
    return f"{text[:6]}…{text[-4:]}"
