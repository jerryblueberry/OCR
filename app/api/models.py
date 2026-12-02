"""Configurable extraction-model CRUD, publish, and playground endpoints."""

from __future__ import annotations

import json
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.core.security import require_internal_api_key
from app.db.session import get_db
from app.platform.compiler import compile_definition
from app.platform.definitions import ExtractionModelDefinition
from app.platform.registry import (
    ModelNotFound,
    PublishedImmutable,
    RegistryError,
    create_draft,
    create_model,
    get_model,
    get_version_row,
    list_models,
    publish,
    resolve,
    resolve_yaml,
    update_draft,
)
from app.platform.runtime import ranker_version_label, run_model
from app.schemas.common import ExtractedField, FieldCandidate, WarningItem
from app.services.downloader import download_to_tempfile, validate_file_url
from app.services.file_inspector import inspect_file
from app.services.pipeline import run_text_pipeline

router = APIRouter()
logger = get_logger(__name__)


class CreateModelRequest(BaseModel):
    definition: ExtractionModelDefinition
    workspace_id: str = "default"


class UpdateVersionRequest(BaseModel):
    definition: ExtractionModelDefinition


class ValidateResponse(BaseModel):
    ok: bool
    errors: list[str] = Field(default_factory=list)
    compiled_document_type: str | None = None
    field_keys: list[str] = Field(default_factory=list)


class ModelTestResponse(BaseModel):
    extraction_model: str
    extraction_model_version: int | None = None
    document_type: str
    extraction_status: str
    fields: dict[str, ExtractedField]
    field_candidates: dict[str, list[FieldCandidate]] = Field(default_factory=dict)
    warnings: list[WarningItem] = Field(default_factory=list)
    ocr_engine: str | None = None
    ranker_version: str | None = None
    pipeline_version: str
    page_texts: list[dict[str, Any]] = Field(default_factory=list)
    timings_ms: dict[str, float] = Field(default_factory=dict)


def _http_error(exc: RegistryError) -> HTTPException:
    status = 404 if isinstance(exc, ModelNotFound) else 409
    if exc.code == "MODEL_EXISTS":
        status = 409
    if exc.code in {"INVALID_STATUS", "NO_PUBLISHED_VERSION"}:
        status = 409
    return HTTPException(
        status_code=status,
        detail={"error_code": exc.code, "message": exc.message},
    )


@router.post(
    "",
    dependencies=[Depends(require_internal_api_key)],
)
async def create_extraction_model(
    payload: CreateModelRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        model, version = await create_model(
            db,
            definition=payload.definition,
            workspace_id=payload.workspace_id or "default",
        )
        await db.commit()
    except RegistryError as exc:
        raise _http_error(exc) from exc
    except Exception as exc:  # pydantic / compile
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "key": model.key,
        "name": model.name,
        "version": version.version,
        "status": version.status.value,
        "definition_sha256": version.definition_sha256,
    }


@router.get(
    "",
    dependencies=[Depends(require_internal_api_key)],
)
async def list_extraction_models(
    workspace_id: str = "default",
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await list_models(db, workspace_id=workspace_id)
    return {"models": items}


@router.get(
    "/{key}",
    dependencies=[Depends(require_internal_api_key)],
)
async def get_extraction_model(
    key: str,
    workspace_id: str = "default",
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        return await get_model(db, key, workspace_id=workspace_id)
    except RegistryError as exc:
        raise _http_error(exc) from exc


@router.post(
    "/{key}/versions",
    dependencies=[Depends(require_internal_api_key)],
)
async def create_model_draft(
    key: str,
    workspace_id: str = "default",
    payload: UpdateVersionRequest | None = None,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        draft = await create_draft(
            db,
            key,
            workspace_id=workspace_id,
            definition=payload.definition if payload else None,
        )
        await db.commit()
    except RegistryError as exc:
        raise _http_error(exc) from exc
    return {
        "key": key,
        "version": draft.version,
        "status": draft.status.value,
        "definition_sha256": draft.definition_sha256,
    }


@router.put(
    "/{key}/versions/{version}",
    dependencies=[Depends(require_internal_api_key)],
)
async def update_model_draft(
    key: str,
    version: int,
    payload: UpdateVersionRequest,
    workspace_id: str = "default",
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        row = await update_draft(
            db,
            key,
            version,
            payload.definition,
            workspace_id=workspace_id,
        )
        await db.commit()
    except PublishedImmutable as exc:
        raise HTTPException(
            status_code=409,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except RegistryError as exc:
        raise _http_error(exc) from exc
    return {
        "key": key,
        "version": row.version,
        "status": row.status.value,
        "definition_sha256": row.definition_sha256,
    }


@router.post(
    "/{key}/versions/{version}/validate",
    response_model=ValidateResponse,
    dependencies=[Depends(require_internal_api_key)],
)
async def validate_model_version(
    key: str,
    version: int,
    workspace_id: str = "default",
    db: AsyncSession = Depends(get_db),
) -> ValidateResponse:
    errors: list[str] = []
    definition: ExtractionModelDefinition | None = None
    row = await get_version_row(db, key, version, workspace_id=workspace_id)
    if row is not None:
        try:
            definition = ExtractionModelDefinition.model_validate(row.definition)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
    else:
        builtin = resolve_yaml(key, version)
        if builtin is None:
            raise HTTPException(status_code=404, detail="Model version not found")
        definition = builtin.definition

    if definition is not None and not errors:
        try:
            spec = compile_definition(definition)
            return ValidateResponse(
                ok=True,
                compiled_document_type=spec.document_type,
                field_keys=list(spec.fields.keys()),
            )
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
    return ValidateResponse(ok=False, errors=errors)


@router.post(
    "/{key}/versions/{version}/publish",
    dependencies=[Depends(require_internal_api_key)],
)
async def publish_model_version(
    key: str,
    version: int,
    workspace_id: str = "default",
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        row = await publish(db, key, version, workspace_id=workspace_id)
        await db.commit()
    except RegistryError as exc:
        raise _http_error(exc) from exc
    return {
        "key": key,
        "version": row.version,
        "status": row.status.value,
        "published_at": row.published_at.isoformat() if row.published_at else None,
    }


@router.post(
    "/{key}/test",
    response_model=ModelTestResponse,
    dependencies=[Depends(require_internal_api_key)],
)
async def test_model_playground(
    key: str,
    workspace_id: str = Form(default="default"),
    version: int | None = Form(default=None),
    file_url: str | None = Form(default=None),
    definition_json: str | None = Form(default=None),
    file: UploadFile | None = File(default=None),
    db: AsyncSession = Depends(get_db),
) -> ModelTestResponse:
    """Playground: OCR + run_model without persisting extraction."""
    definition: ExtractionModelDefinition | None = None
    resolved_version: int | None = version

    if definition_json:
        try:
            payload = json.loads(definition_json)
            definition = ExtractionModelDefinition.model_validate(payload)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=422, detail=f"Invalid definition: {exc}") from exc
    else:
        try:
            resolved = await resolve(
                db, key, version, workspace_id=workspace_id or "default"
            )
            definition = resolved.definition
            resolved_version = resolved.version
        except RegistryError as exc:
            raise _http_error(exc) from exc

    assert definition is not None
    if definition.key != key and not definition_json:
        # allow inline draft to keep its own key; for path key prefer path
        definition = definition.model_copy(update={"key": key})

    temp_path: Path | None = None
    delete_local = True
    try:
        total_started = time.perf_counter()
        if file is not None and file.filename:
            suffix = Path(file.filename).suffix or ".bin"
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                content = await file.read()
                max_bytes = settings.max_file_size_bytes
                if len(content) > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"File exceeds {settings.MAX_FILE_SIZE_MB} MB",
                    )
                tmp.write(content)
                temp_path = Path(tmp.name)
            inspect_file(temp_path)
            local_url = f"file://{temp_path}"
            pipeline = await run_text_pipeline(
                file_url=local_url,
                document_id=str(uuid.uuid4()),
                local_path=temp_path,
                delete_local=False,
            )
        elif file_url:
            validate_file_url(file_url)
            temp_path, file_sha = await download_to_tempfile(file_url)
            pipeline = await run_text_pipeline(
                file_url=file_url,
                document_id=str(uuid.uuid4()),
                local_path=temp_path,
                file_sha256=file_sha,
                delete_local=False,
            )
        else:
            raise HTTPException(
                status_code=422,
                detail="Provide multipart file or file_url",
            )

        text = "\n".join(p.text for p in pipeline.pages if p.text).strip()
        from app.ocr.page_layout import PageLayout

        pages = []
        for page in pipeline.pages:
            if not page.lines:
                continue
            size = None
            if page.page_width and page.page_height:
                size = (page.page_width, page.page_height)
            pages.append((page.page_number, page.lines, size))
        layout = PageLayout.from_pages(pages) if pages else None
        source_page = pipeline.pages[0].page_number if pipeline.pages else 1

        fields, warnings, status, extras = run_model(
            definition, text, source_page=source_page, layout=layout
        )
        candidates = {
            k: [FieldCandidate.model_validate(r) for r in rows]
            for k, rows in (extras.get("field_candidates") or {}).items()
        }
        timings = dict(pipeline.timings_ms or {})
        timings["extract"] = (time.perf_counter() - total_started) * 1000
        timings["total"] = timings["extract"]
        return ModelTestResponse(
            extraction_model=definition.key,
            extraction_model_version=resolved_version,
            document_type=definition.document_type,
            extraction_status=status,
            fields=fields,
            field_candidates=candidates,
            warnings=warnings,
            ocr_engine=settings.OCR_ENGINE,
            ranker_version=ranker_version_label(),
            pipeline_version=settings.PIPELINE_VERSION,
            page_texts=[p.to_dict() for p in pipeline.pages],
            timings_ms=timings,
        )
    finally:
        if delete_local and temp_path is not None:
            temp_path.unlink(missing_ok=True)
