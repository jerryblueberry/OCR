"""When the optional LLM fallback may run (env master switch + per-request)."""

from __future__ import annotations

from app.core.config import settings


def llm_fallback_allowed(*, use_llm: bool) -> bool:
    """
    OCR-first default: LLM runs only when both are true.

    - ``ENABLE_LOCAL_LLM`` — server capability / kill switch (keys configured)
    - ``use_llm`` — per-request opt-in (A/B: false = OCR only, true = OCR+LLM)
    """
    return bool(settings.ENABLE_LOCAL_LLM) and bool(use_llm)


def rag_allowed(*, use_llm: bool, use_llm_rag: bool | None = None) -> bool:
    """RAG only when LLM is allowed; request can override env RAG flag."""
    if not llm_fallback_allowed(use_llm=use_llm):
        return False
    if use_llm_rag is None:
        return bool(settings.ENABLE_LLM_RAG)
    return bool(use_llm_rag)
