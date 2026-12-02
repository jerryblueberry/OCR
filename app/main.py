from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.documents import router as documents_router
from app.api.health import router as health_router
from app.api.models import router as models_router
from app.api.ops import router as ops_router
from app.core.config import settings
from app.core.logging import get_logger
from app.db.base import Base
from app.db.session import engine
from app.models import document_extraction  # noqa: F401
from app.models import extraction_model  # noqa: F401
from app.observability.middleware import MetricsMiddleware
from app.services.http_client import close_http_client

logger = get_logger(__name__)


_INSECURE_API_KEYS = {"", "development-secret", "changeme", "change-me"}
_MIN_PROD_API_KEY_LEN = 16


def _enforce_privacy_settings() -> None:
    """Refuse to boot production unsafely.

    - field-value logging must be off (identity documents must not be logged)
    - INTERNAL_API_KEY must not be the built-in default or a trivially short value
    """
    env = (settings.APP_ENV or "development").strip().lower()
    if env not in {"production", "prod", "staging"}:
        return
    if settings.LOG_FIELD_VALUES:
        raise RuntimeError(
            f"LOG_FIELD_VALUES must be false when APP_ENV={env} "
            "(identity documents must not be logged)"
        )
    key = (settings.INTERNAL_API_KEY or "").strip()
    if key.lower() in _INSECURE_API_KEYS or len(key) < _MIN_PROD_API_KEY_LEN:
        raise RuntimeError(
            f"INTERNAL_API_KEY must be a strong secret (>= {_MIN_PROD_API_KEY_LEN} chars, "
            f"not the default) when APP_ENV={env}"
        )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _enforce_privacy_settings()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Additive columns for P2-A cache (safe on existing DBs).
        await conn.execute(
            text(
                "ALTER TABLE document_extractions "
                "ADD COLUMN IF NOT EXISTS file_sha256 VARCHAR(64)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE document_extractions "
                "ADD COLUMN IF NOT EXISTS pipeline_version VARCHAR(32)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_document_extractions_file_sha256 "
                "ON document_extractions (file_sha256)"
            )
        )
        # Additive extraction-model registry tables (create_all also covers new
        # installs; IF NOT EXISTS keeps restarts safe on existing DBs).
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS extraction_models (
                    id UUID PRIMARY KEY,
                    workspace_id VARCHAR(64) NOT NULL DEFAULT 'default',
                    key VARCHAR(64) NOT NULL,
                    name VARCHAR(256) NOT NULL,
                    description TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        )
        await conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_extraction_models_ws_key "
                "ON extraction_models (workspace_id, key)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_extraction_models_workspace_id "
                "ON extraction_models (workspace_id)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_extraction_models_key "
                "ON extraction_models (key)"
            )
        )
        await conn.execute(
            text(
                """
                DO $$ BEGIN
                    CREATE TYPE model_version_status AS ENUM
                        ('draft', 'published', 'deprecated');
                EXCEPTION
                    WHEN duplicate_object THEN NULL;
                END $$
                """
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS model_versions (
                    id UUID PRIMARY KEY,
                    model_id UUID NOT NULL REFERENCES extraction_models(id)
                        ON DELETE CASCADE,
                    version INTEGER NOT NULL,
                    status model_version_status NOT NULL DEFAULT 'draft',
                    definition JSONB NOT NULL,
                    definition_sha256 VARCHAR(64) NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    published_at TIMESTAMPTZ
                )
                """
            )
        )
        await conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_model_versions_model_ver "
                "ON model_versions (model_id, version)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_model_versions_model_id "
                "ON model_versions (model_id)"
            )
        )
    # Optional LLM RAG schema (pgvector). Soft-fail if extension missing.
    if settings.ENABLE_LLM_RAG or settings.ENABLE_LOCAL_LLM:
        try:
            from app.llm.rag.store import ensure_rag_schema

            await ensure_rag_schema()
        except Exception as exc:  # noqa: BLE001
            logger.info("rag_schema_skipped reason=%s", type(exc).__name__)
    yield
    await close_http_client()
    await engine.dispose()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=(
        "Document intelligence microservice for AecusCare. "
        "Accepts Cloudinary file URLs from the Node onboarding backend and "
        "returns structured extraction candidates."
    ),
    lifespan=lifespan,
)

# Outer metrics middleware (Starlette add_middleware wraps earlier).
app.add_middleware(MetricsMiddleware)


@app.middleware("http")
async def reject_control_chars_in_path(request: Request, call_next):
    path = request.scope.get("path") or request.url.path
    # A copied URL often picks up a trailing newline. Drop only that.
    stripped = path.rstrip("\r\n\t ")
    if stripped != path and not any(ord(ch) < 32 for ch in stripped):
        request.scope["path"] = stripped
        raw = request.scope.get("raw_path")
        if isinstance(raw, (bytes, bytearray)):
            request.scope["raw_path"] = raw.rstrip(b"\r\n\t ")
        else:
            request.scope["raw_path"] = stripped.encode("utf-8")
        path = stripped
    if any(ord(ch) < 32 for ch in path):
        logger.warning("reject_path reason=control_characters")
        return JSONResponse(
            status_code=400,
            content={
                "error_code": "INVALID_PATH",
                "message": (
                    "The request URL contains a line break in the middle of the path. "
                    "Call POST /api/v1/documents/process with no extra characters."
                ),
            },
        )
    response: Response = await call_next(request)
    return response


app.include_router(health_router, prefix="/api/v1", tags=["Health"])
app.include_router(ops_router, prefix="/api/v1", tags=["Ops"])
app.include_router(
    documents_router,
    prefix="/api/v1/documents",
    tags=["Documents"],
)
app.include_router(
    models_router,
    prefix="/api/v1/models",
    tags=["Extraction Models"],
)


@app.get("/")
async def root():
    return {
        "message": "AecusCare OCR Service",
        "version": settings.APP_VERSION,
        "pipeline_version": settings.PIPELINE_VERSION,
        "docs": "/docs",
    }
