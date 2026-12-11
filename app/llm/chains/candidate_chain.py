"""LangChain RAG few-shot + Groq structured candidate extraction."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.core.config import settings
from app.llm.prompts.candidate_extraction import SYSTEM_RULES, build_candidate_prompt
from app.llm.providers.errors import LLMProviderError
from app.llm.providers.groq_models import DEFAULT_GROQ_MODEL, GROQ_MODEL_FALLBACKS
from app.llm.providers.json_util import parse_json_object
from app.llm.rag.retriever import FewShotExample
from app.llm.schemas.candidate_response import (
    LLMCandidateResponse,
    sanitise_candidate_response,
)

logger = logging.getLogger(__name__)

# Prefer true structured output; fall back when the provider rejects the method.
_STRUCTURED_METHODS = ("json_schema", "json_mode")


def examples_to_langchain_docs(examples: list[FewShotExample]) -> list[Any]:
    """Convert few-shot rows to scrubbed LangChain Documents (no copyable values)."""
    try:
        from langchain_core.documents import Document
    except ImportError as exc:  # pragma: no cover
        raise LLMProviderError("langchain-core not installed") from exc

    from app.llm.scrub import few_shot_for_prompt

    scrubbed = few_shot_for_prompt(
        [
            {
                "document_type": ex.document_type,
                "ocr_snippet": ex.ocr_snippet,
                "fields": ex.fields,
            }
            for ex in examples
        ]
    )
    docs: list[Document] = []
    for row in scrubbed:
        page = (
            f"document_type={row.get('document_type')}\n"
            f"ocr_snippet:\n{row.get('ocr_snippet')}\n"
            f"field_keys:{json.dumps(row.get('field_keys') or [])}\n"
            f"fields:{json.dumps(row.get('fields') or {})}"
        )
        docs.append(
            Document(
                page_content=page,
                metadata={
                    "document_type": row.get("document_type"),
                    "field_keys": list(row.get("field_keys") or []),
                },
            )
        )
    return docs


def format_rag_context(docs: list[Any]) -> str:
    if not docs:
        return "(no retrieved examples)"
    blocks: list[str] = []
    for i, doc in enumerate(docs, start=1):
        content = getattr(doc, "page_content", str(doc))
        blocks.append(f"[example {i}]\n{content}")
    return "\n\n".join(blocks)


def _model_candidates() -> list[str]:
    primary = (settings.GROQ_MODEL or DEFAULT_GROQ_MODEL).strip()
    raw = (settings.GROQ_MODEL_FALLBACKS or "").strip()
    fallbacks = [p.strip() for p in raw.split(",") if p.strip()] or list(
        GROQ_MODEL_FALLBACKS
    )
    out: list[str] = []
    for mid in [primary, *fallbacks]:
        if mid and mid not in out:
            out.append(mid)
    return out


def _is_model_not_found(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "model_not_found" in text or (
        "does not exist" in text and "model" in text
    ) or "404" in text and "model" in text


def _classify_groq_error(exc: BaseException) -> str:
    text = str(exc).lower()
    if "timeout" in text:
        return "timeout"
    if "429" in text or "rate" in text:
        return "rate_limited"
    if _is_model_not_found(exc):
        return "model_not_found"
    if "auth" in text or "401" in text or "invalid api key" in text:
        return "auth_failed"
    if "structured" in text or "json_schema" in text or "response_format" in text:
        return "structured_unsupported"
    return type(exc).__name__


def _messages(system: str, user_prompt: str) -> list[Any]:
    from langchain_core.messages import HumanMessage, SystemMessage

    return [SystemMessage(content=system), HumanMessage(content=user_prompt)]


def _invoke_structured(
    llm: Any,
    *,
    system: str,
    user_prompt: str,
    method: str,
) -> LLMCandidateResponse:
    structured = llm.with_structured_output(
        LLMCandidateResponse,
        method=method,
        include_raw=True,
    )
    result = structured.invoke(_messages(system, user_prompt))
    if isinstance(result, LLMCandidateResponse):
        return result
    if isinstance(result, dict):
        err = result.get("parsing_error")
        if err:
            raise LLMProviderError(f"structured parse failed: {err}")
        parsed = result.get("parsed")
        if isinstance(parsed, LLMCandidateResponse):
            return parsed
        if isinstance(parsed, dict):
            return LLMCandidateResponse.model_validate(parsed)
    raise LLMProviderError("structured output returned unexpected type")


def _invoke_json_object_fallback(
    llm: Any,
    *,
    system: str,
    user_prompt: str,
) -> LLMCandidateResponse:
    """Last resort: json_object mode + Pydantic validate (legacy path)."""
    message = llm.invoke(_messages(system, user_prompt))
    raw = getattr(message, "content", None)
    if isinstance(raw, list):
        parts = []
        for block in raw:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and "text" in block:
                parts.append(str(block["text"]))
        raw = "".join(parts)
    if not isinstance(raw, str) or not raw.strip():
        raise LLMProviderError("groq empty response")
    return LLMCandidateResponse.model_validate(parse_json_object(raw))


def run_candidate_extraction_chain(
    *,
    document_id: str,
    document_type: str,
    ocr_text: str,
    allowed_fields: list[str],
    few_shot: list[FewShotExample] | None = None,
    already_extracted: dict[str, Any] | None = None,
    repair_mode: bool = False,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """
    LangChain + ChatGroq with structured output and model fallbacks.

    Returns a sanitised candidate dict plus ``_meta`` (stripped by caller if needed).
    """
    examples = list(few_shot or [])
    few_shot_payload = [
        {
            "document_type": ex.document_type,
            "ocr_snippet": ex.ocr_snippet,
            "fields": ex.fields,
        }
        for ex in examples
    ]
    user_prompt = build_candidate_prompt(
        document_id=document_id,
        document_type=document_type,
        ocr_text=ocr_text,
        allowed_fields=allowed_fields,
        already_extracted=already_extracted,
        max_input_chars=settings.LOCAL_LLM_MAX_INPUT_CHARS,
        few_shot=few_shot_payload or None,
        repair_mode=repair_mode,
    )

    try:
        from langchain_groq import ChatGroq
    except ImportError as exc:
        raise LLMProviderError("langchain-groq not installed") from exc

    api_key = (settings.GROQ_API_KEY or "").strip()
    if not api_key:
        raise LLMProviderError("GROQ_API_KEY is not configured")

    # Few-shot lives once in the user prompt (scrubbed via build_candidate_prompt).
    system = (
        f"{SYSTEM_RULES}\n\n"
        "Scrubbed few-shot patterns (if any) appear in the user message only. "
        "Never copy example values — use only facts in this document's OCR. "
        "Focus on filling allowed_fields that are still missing. "
        "Every candidate must include evidence_quote copied from the OCR."
    )

    last_error: BaseException | None = None
    used_model: str | None = None
    used_method: str | None = None

    for model_id in _model_candidates():
        llm = ChatGroq(
            model=model_id,
            api_key=api_key,
            temperature=0.0,
            max_tokens=settings.LOCAL_LLM_MAX_TOKENS,
            timeout=timeout,
        )
        parsed: LLMCandidateResponse | None = None
        for method in _STRUCTURED_METHODS:
            try:
                parsed = _invoke_structured(
                    llm, system=system, user_prompt=user_prompt, method=method
                )
                used_method = method
                break
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                code = _classify_groq_error(exc)
                logger.info(
                    "groq_structured_failed model=%s method=%s code=%s",
                    model_id,
                    method,
                    code,
                )
                if code in {"timeout", "rate_limited", "auth_failed"}:
                    raise LLMProviderError(
                        {
                            "timeout": "groq timeout",
                            "rate_limited": "groq rate limited",
                            "auth_failed": "groq auth failed",
                        }[code]
                    ) from exc
                if code == "model_not_found":
                    parsed = None
                    break
                # Try next structured method.
                continue

        if parsed is None and last_error is not None:
            # json_object + Pydantic after structured methods failed for this model.
            try:
                llm_json = ChatGroq(
                    model=model_id,
                    api_key=api_key,
                    temperature=0.0,
                    max_tokens=settings.LOCAL_LLM_MAX_TOKENS,
                    timeout=timeout,
                    model_kwargs={"response_format": {"type": "json_object"}},
                )
                parsed = _invoke_json_object_fallback(
                    llm_json, system=system, user_prompt=user_prompt
                )
                used_method = "json_object"
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                code = _classify_groq_error(exc)
                logger.info(
                    "groq_invoke_failed model=%s code=%s",
                    model_id,
                    code,
                )
                if code == "model_not_found":
                    continue
                if code == "timeout":
                    raise LLMProviderError("groq timeout") from exc
                if code == "rate_limited":
                    raise LLMProviderError("groq rate limited") from exc
                if code == "auth_failed":
                    raise LLMProviderError("groq auth failed") from exc
                if "json" in str(exc).lower() or "validation" in str(exc).lower():
                    continue
                raise LLMProviderError(f"groq unavailable: {code}") from exc

        if parsed is None:
            continue

        used_model = model_id
        out = sanitise_candidate_response(parsed, allowed_fields=allowed_fields)
        out["_meta"] = {
            "model": used_model,
            "rag_docs": len(examples),
            "stack": "langchain_groq",
            "structured_method": used_method,
        }
        if model_id != (settings.GROQ_MODEL or "").strip():
            logger.info(
                "groq_model_fallback configured=%s used=%s",
                settings.GROQ_MODEL,
                used_model,
            )
        return out

    detail = _classify_groq_error(last_error) if last_error else "unknown"
    safe = re.sub(r"gsk_[A-Za-z0-9]+", "gsk_***", str(last_error or detail))[:180]
    raise LLMProviderError(f"groq unavailable: {detail} ({safe})")
