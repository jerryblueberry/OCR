"""Few-shot example store: Postgres JSONB embeddings + in-memory (no pgvector required)."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import settings
from app.llm.embeddings import cosine_similarity, embed_text

logger = logging.getLogger(__name__)

_MEMORY: list["RagExampleRow"] = []
_HAS_VECTOR: bool | None = None


@dataclass
class RagExampleRow:
    document_type: str
    ocr_snippet: str
    fields_json: dict[str, Any]
    embedding: list[float]
    source: str = "fixture"


def _run_async(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    def _runner():
        return asyncio.run(coro)

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(_runner).result(timeout=30)


async def ensure_rag_schema() -> None:
    """
    Create extraction_examples with JSONB embedding (works on stock Postgres).

    Optionally enables pgvector when the extension is installed; otherwise JSONB-only.
    The vector extension attempt uses its own transaction so a missing extension
    does not abort CREATE TABLE (asyncpg aborts the whole txn on error).
    """
    global _HAS_VECTOR
    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    has_vector = False
    try:
        # Separate txn: failure must not poison the JSONB table create.
        try:
            async with engine.begin() as conn:
                await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            has_vector = True
        except Exception as exc:  # noqa: BLE001
            logger.info(
                "rag_pgvector_unavailable reason=%s using_jsonb=true",
                type(exc).__name__,
            )
            has_vector = False

        async with engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS extraction_examples (
                        id UUID PRIMARY KEY,
                        document_type VARCHAR(64) NOT NULL,
                        ocr_snippet TEXT NOT NULL,
                        fields_json JSONB NOT NULL,
                        embedding_json JSONB NOT NULL,
                        source VARCHAR(32) NOT NULL DEFAULT 'fixture',
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """
                )
            )
            await conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_extraction_examples_type "
                    "ON extraction_examples (document_type)"
                )
            )
        _HAS_VECTOR = has_vector
        logger.info("rag_schema_ready vector=%s", has_vector)
    except Exception as exc:  # noqa: BLE001
        logger.info("rag_schema_unavailable reason=%s", type(exc).__name__)
        _HAS_VECTOR = False
    finally:
        await engine.dispose()


def ensure_rag_schema_sync() -> None:
    _run_async(ensure_rag_schema())


def clear_memory_store() -> None:
    _MEMORY.clear()


def upsert_memory_example(row: RagExampleRow) -> None:
    _MEMORY.append(row)


async def _insert_example_async(row: RagExampleRow) -> None:
    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO extraction_examples
                        (id, document_type, ocr_snippet, fields_json, embedding_json, source)
                    VALUES
                        (:id, :document_type, :ocr_snippet, CAST(:fields_json AS jsonb),
                         CAST(:embedding_json AS jsonb), :source)
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "document_type": row.document_type,
                    "ocr_snippet": row.ocr_snippet,
                    "fields_json": json.dumps(row.fields_json),
                    "embedding_json": json.dumps(row.embedding),
                    "source": row.source,
                },
            )
    finally:
        await engine.dispose()


def insert_example(row: RagExampleRow) -> None:
    upsert_memory_example(row)
    try:
        _run_async(_insert_example_async(row))
    except Exception as exc:  # noqa: BLE001
        logger.info("rag_insert_skipped reason=%s", type(exc).__name__)


async def _fetch_by_type_async(document_type: str, limit: int = 200) -> list[RagExampleRow]:
    engine = create_async_engine(settings.DATABASE_URL, echo=False)
    rows: list[RagExampleRow] = []
    try:
        async with engine.connect() as conn:
            result = await conn.execute(
                text(
                    """
                    SELECT document_type, ocr_snippet, fields_json, embedding_json, source
                    FROM extraction_examples
                    WHERE document_type = :document_type
                    LIMIT :limit
                    """
                ),
                {"document_type": document_type, "limit": limit},
            )
            for doc_type, snippet, fields, emb_json, source in result.fetchall():
                if isinstance(emb_json, str):
                    embedding = json.loads(emb_json)
                elif isinstance(emb_json, list):
                    embedding = [float(x) for x in emb_json]
                else:
                    embedding = []
                fields_obj = fields if isinstance(fields, dict) else json.loads(fields)
                rows.append(
                    RagExampleRow(
                        document_type=doc_type,
                        ocr_snippet=snippet,
                        fields_json=fields_obj,
                        embedding=embedding,
                        source=source or "fixture",
                    )
                )
    finally:
        await engine.dispose()
    return rows


def search_similar(
    *,
    document_type: str,
    query_text: str,
    top_k: int,
    document_types: list[str] | None = None,
) -> list[RagExampleRow]:
    """
    Rank few-shot rows by embedding similarity.

    ``document_types`` pools multiple types (used for unknown/unseen docs).
    """
    types = [t for t in (document_types or [document_type]) if t]
    if not types:
        types = [document_type]
    type_set = set(types)

    query_emb = embed_text(query_text)
    candidates = [r for r in _MEMORY if r.document_type in type_set]
    if settings.LLM_RAG_USE_DB:
        for dtype in types:
            try:
                db_rows = _run_async(_fetch_by_type_async(dtype))
                if db_rows:
                    candidates = db_rows + candidates
            except Exception as exc:  # noqa: BLE001
                logger.info("rag_search_db_skipped reason=%s", type(exc).__name__)

    scored: list[tuple[float, RagExampleRow]] = []
    seen: set[str] = set()
    for row in candidates:
        key = f"{row.document_type}:{row.ocr_snippet[:200]}"
        if key in seen:
            continue
        seen.add(key)
        score = cosine_similarity(
            query_emb, row.embedding or embed_text(row.ocr_snippet)
        )
        scored.append((score, row))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [row for _, row in scored[: max(1, top_k)]]
