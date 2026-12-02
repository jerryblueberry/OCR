"""Promote human-confirmed extractions into the few-shot RAG store."""

from __future__ import annotations

import logging
from typing import Any

from app.core.config import settings
from app.llm.embeddings import embed_text
from app.llm.scrub import scrub_ocr_snippet
from app.llm.rag.store import RagExampleRow, insert_example

logger = logging.getLogger(__name__)


def _ocr_snippet_from_payload(extraction_data: dict[str, Any] | None) -> str:
    data = extraction_data or {}
    pages = data.get("page_texts") or []
    parts: list[str] = []
    for page in pages:
        if isinstance(page, dict):
            text = page.get("text") or ""
        else:
            text = getattr(page, "text", "") or ""
        if text.strip():
            parts.append(str(text).strip())
    if parts:
        return "\n\n".join(parts)[:4000]
    return str(data.get("text") or "")[:4000]


def _plain_fields(fields: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, item in (fields or {}).items():
        if hasattr(item, "value"):
            value = item.value
        elif isinstance(item, dict):
            value = item.get("value")
        else:
            value = item
        if value is None or value == "":
            continue
        clean[key] = value
    return clean


def maybe_learn_from_confirmation(
    *,
    document_type: str | None,
    fields: dict[str, Any],
    extraction_data: dict[str, Any] | None,
) -> bool:
    """
    If enabled, upsert a RAG example from a confirmed review.

    Continual improvement without model fine-tuning. Soft-fails always.
    """
    if not settings.ENABLE_LLM_RAG_LEARN_FROM_CORRECTIONS:
        return False
    if not settings.ENABLE_LLM_RAG and not settings.ENABLE_LOCAL_LLM:
        return False
    snippet = scrub_ocr_snippet(
        _ocr_snippet_from_payload(extraction_data), max_chars=4000
    )
    clean = _plain_fields(fields)
    if not snippet.strip() or not clean:
        return False
    dtype = (document_type or "unknown").strip() or "unknown"
    try:
        insert_example(
            RagExampleRow(
                document_type=dtype,
                ocr_snippet=snippet,
                fields_json=clean,
                embedding=embed_text(snippet),
                source="human_correction",
            )
        )
        logger.info(
            "rag_learn_from_correction type=%s fields=%s",
            dtype,
            ",".join(sorted(clean.keys())[:12]),
        )
        return True
    except Exception as exc:  # noqa: BLE001
        logger.info("rag_learn_skipped reason=%s", type(exc).__name__)
        return False
