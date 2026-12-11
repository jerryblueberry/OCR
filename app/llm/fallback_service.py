"""Optional LLM fallback: propose grounded candidates for eligible types."""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING, Any

from app.core.config import settings
from app.extractors.base import field as make_field
from app.extractors.grounding import is_grounded
from app.extractors.guardrails import apply_extraction_guardrails
from app.llm import constants as llm_const
from app.llm.policy import llm_fallback_allowed, rag_allowed
from app.llm.prompts.candidate_extraction import (
    build_candidate_prompt,
    evidence_supports_value,
)
from app.llm.providers.errors import LLMProviderError
from app.llm.providers.ollama import get_provider
from app.llm.schemas.candidate_response import (
    CANDIDATE_JSON_SCHEMA,
    LLMCandidateResponse,
)
from app.schemas.common import ExtractedField, FieldSource, WarningItem

if TYPE_CHECKING:
    from app.llm.base import LLMProvider
    from app.registry.loader import DocumentTypeSpec, FieldSpec

logger = logging.getLogger(__name__)

_semaphore: threading.BoundedSemaphore | None = None
_semaphore_size: int | None = None


def _get_semaphore() -> threading.BoundedSemaphore:
    global _semaphore, _semaphore_size
    size = max(1, int(settings.LOCAL_LLM_MAX_CONCURRENCY))
    if _semaphore is None or _semaphore_size != size:
        _semaphore = threading.BoundedSemaphore(size)
        _semaphore_size = size
    return _semaphore


def is_llm_eligible(document_type: str) -> bool:
    """
    When ``use_llm=true``, which document types may receive LLM gap-fill.

    Default ``LLM_ELIGIBLE_DOCUMENT_TYPES=*`` allows every type. OCR/specialised
    values already present are never overwritten — LLM only sees empty fields.
    """
    raw = (settings.LLM_ELIGIBLE_DOCUMENT_TYPES or "").strip().lower()
    if not raw or raw in {"*", "all", "any"}:
        return True
    allowed = {part.strip() for part in raw.split(",") if part.strip()}
    if not allowed:
        return True
    return (document_type or "").strip().lower() in allowed


def _field_source() -> FieldSource:
    provider = (settings.LOCAL_LLM_PROVIDER or "").strip().lower()
    if provider == "groq":
        return "groq"
    return "local_llm"


def _normalise_candidate_value(fspec: FieldSpec, value: Any) -> Any:
    """Align LLM payloads with registry field types (esp. list_string)."""
    ftype = fspec.type
    if ftype in {"list_string", "list"}:
        if isinstance(value, list):
            return [str(v).strip() for v in value if str(v).strip()]
        if isinstance(value, str):
            parts = [p.strip() for p in value.replace(";", ",").split(",")]
            return [p for p in parts if p]
    return value


def apply_local_llm_fallback(
    *,
    spec: DocumentTypeSpec,
    fields: dict[str, ExtractedField],
    text: str,
    source_page: int | None,
    provider: LLMProvider | None = None,
    document_id: str = "doc",
    use_llm: bool = False,
    use_llm_rag: bool | None = None,
    rag_candidate_types: list[str] | None = None,
    unseen_document: bool = False,
    force_fields: list[str] | None = None,
    repair_mode: bool = False,
) -> tuple[dict[str, ExtractedField], list[WarningItem], dict[str, Any]]:
    """
    Fill still-missing fields using an optional LLM, then leave grounding to caller.

    Requires ENABLE_LOCAL_LLM and per-request use_llm. Never sets status/compliance.
    For unknown/unseen docs, RAG may pool similar examples across candidate types.
    ``force_fields`` clears values so repair can re-propose (Phase 4).
    """
    extras: dict[str, Any] = {
        "llm_requested": bool(use_llm),
        "llm_env_enabled": bool(settings.ENABLE_LOCAL_LLM),
    }
    warnings: list[WarningItem] = []

    if force_fields:
        for key in force_fields:
            if key in fields and fields[key] is not None:
                fields[key] = make_field(
                    None,
                    raw_text=None,
                    confidence=0.0,
                    source_page=source_page,
                    source=fields[key].source or "ocr",
                )

    if not llm_fallback_allowed(use_llm=use_llm):
        reason = (
            "env_disabled"
            if not settings.ENABLE_LOCAL_LLM
            else "request_use_llm_false"
        )
        extras["llm_skipped_reason"] = reason
        extras["llm_assist"] = _llm_assist_summary(
            requested=bool(use_llm),
            invoked=False,
            provider=(settings.LOCAL_LLM_PROVIDER or "").strip().lower(),
            skipped_reason=reason,
        )
        return fields, warnings, extras

    document_type = spec.document_type
    if not is_llm_eligible(document_type):
        extras["llm_skipped_reason"] = "ineligible_document_type"
        extras["llm_assist"] = _llm_assist_summary(
            requested=True,
            invoked=False,
            provider=(settings.LOCAL_LLM_PROVIDER or "").strip().lower(),
            skipped_reason="ineligible_document_type",
        )
        return fields, warnings, extras

    # Gap-fill any empty schema fields. Filled OCR/specialised values stay.
    missing = [
        key
        for key in spec.fields
        if fields.get(key) is None or fields[key].value is None
    ]
    already_filled = {
        key: fields[key].value
        for key in spec.fields
        if fields.get(key) is not None and fields[key].value is not None
    }
    if not missing:
        extras["llm_skipped_reason"] = "no_empty_fields"
        extras["llm_ocr_filled_keys"] = sorted(already_filled.keys())
        extras["llm_assist"] = _llm_assist_summary(
            requested=True,
            invoked=False,
            provider=(settings.LOCAL_LLM_PROVIDER or "").strip().lower(),
            skipped_reason="no_empty_fields",
            ocr_kept_fields=sorted(already_filled.keys()),
        )
        return fields, warnings, extras
    extras["llm_ocr_filled_keys"] = sorted(already_filled.keys())

    few_shot_examples: list[Any] = []
    few_shot_payload: list[dict[str, Any]] = []
    if rag_allowed(use_llm=use_llm, use_llm_rag=use_llm_rag):
        try:
            from app.llm.rag import retrieve_few_shot_examples

            few_shot_examples = list(
                retrieve_few_shot_examples(
                    document_type=document_type,
                    ocr_text=text,
                    candidate_types=rag_candidate_types,
                    unseen=bool(
                        unseen_document or document_type in {"unknown", ""}
                    ),
                )
            )
            few_shot_payload = [
                {
                    "document_type": ex.document_type,
                    "ocr_snippet": ex.ocr_snippet,
                    "fields": ex.fields,
                    "field_keys": sorted((ex.fields or {}).keys()),
                }
                for ex in few_shot_examples
            ]
            extras["llm_rag_examples"] = len(few_shot_payload)
        except Exception as exc:  # noqa: BLE001
            logger.info("llm_rag_skipped reason=%s", type(exc).__name__)
            extras["llm_rag_error"] = type(exc).__name__

    timeout_s = max(0.5, settings.LOCAL_LLM_TIMEOUT_MS / 1000.0)
    provider_name = (settings.LOCAL_LLM_PROVIDER or "").strip().lower()
    use_langchain = (
        provider is None
        and provider_name == "groq"
        and bool(settings.ENABLE_LANGCHAIN_GROQ)
    )

    sem = _get_semaphore()
    acquired = sem.acquire(blocking=False)
    if not acquired:
        warnings.append(
            WarningItem(
                code=llm_const.CODE_BUSY,
                field=None,
                message="LLM concurrency limit reached; skipped",
            )
        )
        extras["local_llm_skipped"] = "busy"
        extras["llm_assist"] = _llm_assist_summary(
            requested=True,
            invoked=False,
            provider=provider_name,
            rag_count=len(few_shot_payload),
            skipped_reason="busy",
        )
        return fields, warnings, extras

    try:
        if use_langchain:
            from app.llm.chains.candidate_chain import run_candidate_extraction_chain

            raw = run_candidate_extraction_chain(
                document_id=document_id,
                document_type=document_type,
                ocr_text=text,
                allowed_fields=missing,
                already_extracted=already_filled,
                few_shot=few_shot_examples,
                repair_mode=repair_mode,
                timeout=timeout_s,
            )
            meta = raw.pop("_meta", None) if isinstance(raw, dict) else None
            extras["llm_stack"] = "langchain_groq"
            if isinstance(meta, dict):
                extras["llm_model"] = meta.get("model")
                extras["llm_rag_docs"] = meta.get("rag_docs")
        else:
            prompt = build_candidate_prompt(
                document_id=document_id,
                document_type=document_type,
                ocr_text=text,
                allowed_fields=missing,
                already_extracted=already_filled,
                max_input_chars=settings.LOCAL_LLM_MAX_INPUT_CHARS,
                few_shot=few_shot_payload or None,
                repair_mode=repair_mode,
            )
            active = provider or get_provider()
            raw = active.generate_structured(
                prompt, CANDIDATE_JSON_SCHEMA, timeout=timeout_s
            )
            extras["llm_stack"] = provider_name or "provider"
    except LLMProviderError as exc:
        msg = str(exc).lower()
        code = (
            llm_const.CODE_TIMEOUT
            if "timeout" in msg
            else llm_const.CODE_UNAVAILABLE
        )
        logger.info("llm_soft_fail code=%s", code)
        warnings.append(
            WarningItem(
                code=code,
                field=None,
                message="LLM unavailable or timed out; continuing without it",
            )
        )
        err_detail = str(exc)[:160]
        extras["local_llm_error"] = type(exc).__name__
        extras["llm_error_detail"] = err_detail
        extras["llm_assist"] = _llm_assist_summary(
            requested=True,
            invoked=False,
            provider=provider_name,
            rag_count=len(few_shot_payload),
            skipped_reason=_soft_fail_reason(err_detail),
            error_detail=err_detail,
        )
        return fields, warnings, extras
    except Exception as exc:  # noqa: BLE001 — soft-fail only
        logger.info("llm_error type=%s", type(exc).__name__)
        warnings.append(
            WarningItem(
                code=llm_const.CODE_UNAVAILABLE,
                field=None,
                message="LLM error; continuing without it",
            )
        )
        err_detail = f"{type(exc).__name__}: {str(exc)[:120]}"
        extras["local_llm_error"] = type(exc).__name__
        extras["llm_error_detail"] = err_detail
        extras["llm_assist"] = _llm_assist_summary(
            requested=True,
            invoked=False,
            provider=provider_name,
            rag_count=len(few_shot_payload),
            skipped_reason=_soft_fail_reason(err_detail),
            error_detail=err_detail,
        )
        return fields, warnings, extras
    finally:
        sem.release()

    try:
        parsed = LLMCandidateResponse.model_validate(raw)
    except Exception:  # noqa: BLE001
        warnings.append(
            WarningItem(
                code=llm_const.CODE_INVALID_OUTPUT,
                field=None,
                message="LLM returned invalid candidate payload",
            )
        )
        extras["local_llm_error"] = "invalid_output"
        extras["llm_assist"] = _llm_assist_summary(
            requested=True,
            invoked=True,
            provider=provider_name,
            rag_count=len(few_shot_payload),
            skipped_reason="invalid_output",
        )
        return fields, warnings, extras

    flat = " ".join((text or "").lower().split())
    before_llm = dict(fields)
    updated = dict(fields)
    accepted: list[str] = []
    rejected: list[str] = []
    source = _field_source()

    for cand in parsed.candidates:
        key = (cand.field or "").strip()
        if key not in missing:
            rejected.append(key or "?")
            continue
        current = updated.get(key)
        if current is not None and current.value is not None:
            continue
        if cand.value is None:
            rejected.append(key)
            continue

        fspec = spec.fields[key]
        value = _normalise_candidate_value(fspec, cand.value)
        evidence = (cand.evidence_quote or cand.source_text or "").strip()
        if not evidence:
            warnings.append(
                WarningItem(
                    code=llm_const.CODE_UNGROUNDED,
                    field=key,
                    message=f"LLM candidate for {key} lacked evidence_quote",
                )
            )
            rejected.append(key)
            continue
        if not evidence_supports_value(value, evidence):
            warnings.append(
                WarningItem(
                    code=llm_const.CODE_UNGROUNDED,
                    field=key,
                    message=f"LLM evidence_quote for {key} does not support the value",
                )
            )
            rejected.append(key)
            continue
        if not is_grounded(value, flat):
            warnings.append(
                WarningItem(
                    code=llm_const.CODE_UNGROUNDED,
                    field=key,
                    message=f"LLM value for {key} not found in OCR text",
                )
            )
            rejected.append(key)
            continue
        if not is_grounded(evidence, flat):
            warnings.append(
                WarningItem(
                    code=llm_const.CODE_UNGROUNDED,
                    field=key,
                    message=f"LLM evidence_quote for {key} not found in OCR text",
                )
            )
            rejected.append(key)
            continue

        updated[key] = make_field(
            value,
            raw_text=evidence[:500],
            confidence=llm_const.LOCAL_LLM_CONFIDENCE,
            source_page=source_page,
            source=source,
        )
        accepted.append(key)
        warnings.append(
            WarningItem(
                code=llm_const.CODE_CANDIDATE,
                field=key,
                message="Candidate proposed by LLM (pending validation)",
            )
        )

    # Hard backstop: OCR/specialised filled fields stay frozen.
    updated = apply_extraction_guardrails(
        spec=spec, before_llm=before_llm, after_llm=updated
    )

    extras["local_llm_accepted"] = accepted
    extras["local_llm_rejected"] = rejected
    extras["llm_provider"] = provider_name
    extras["llm_rag_example_keys"] = [
        row.get("field_keys") for row in few_shot_payload
    ]
    extras["llm_assist"] = _llm_assist_summary(
        requested=True,
        invoked=True,
        provider=provider_name,
        rag_count=len(few_shot_payload),
        accepted=accepted,
        rejected=rejected,
        stack=extras.get("llm_stack"),
        model=extras.get("llm_model"),
        missing_before=missing,
        ocr_kept_fields=sorted(already_filled.keys()),
    )
    extras["extraction_context"] = {
        "mode": "ocr_plus_llm",
        "document_type": document_type,
        "missing_before_llm": list(missing),
        "llm_filled": list(accepted),
        "llm_rejected": list(rejected),
        "ocr_kept": sorted(already_filled.keys()),
        "reasoning": (
            "Specialised OCR ran first; LLM proposed grounded candidates "
            "only for still-empty fields. RAG few-shot is scrubbed "
            "(no copyable values)."
            if accepted
            else (
                "Specialised OCR ran first; LLM was invoked for gaps but "
                "no grounded candidates were accepted."
            )
        ),
    }
    return updated, warnings, extras


def _soft_fail_reason(detail: str) -> str:
    lower = (detail or "").lower()
    if "timeout" in lower:
        return "timeout"
    if "model_not_found" in lower or "does not exist" in lower:
        return "model_not_found"
    if "rate" in lower:
        return "rate_limited"
    if "auth" in lower:
        return "auth_failed"
    return "unavailable"


def _llm_assist_summary(
    *,
    requested: bool,
    invoked: bool,
    provider: str,
    rag_count: int = 0,
    accepted: list[str] | None = None,
    rejected: list[str] | None = None,
    skipped_reason: str | None = None,
    stack: str | None = None,
    model: str | None = None,
    error_detail: str | None = None,
    missing_before: list[str] | None = None,
    ocr_kept_fields: list[str] | None = None,
) -> dict[str, Any]:
    """
    Compact, frontend-friendly LLM/RAG telemetry (no OCR/PII values).

    UI contract (best practice):
    - Trust ``fields[*].source`` for badges (``ocr`` / ``pdf_text`` / ``groq`` / …).
    - ``pipeline`` = stages that ran; LLM never overwrites OCR-kept keys.
    - ``ui`` = presentation hints only (no field values).
    """
    accepted_list = list(accepted or [])
    rejected_list = list(rejected or [])
    ocr_kept = list(ocr_kept_fields or [])
    pipeline = ["ocr"]
    if requested and invoked:
        pipeline.append("llm_gapfill")
    if rag_count > 0 and invoked:
        pipeline.append("rag_fewshot")
    return {
        "requested": requested,
        "invoked": invoked,
        "provider": provider or None,
        "stack": stack,
        "model": model,
        "rag_examples": rag_count,
        "accepted_fields": accepted_list,
        "rejected_fields": rejected_list,
        "missing_before": list(missing_before or []),
        "ocr_kept_fields": ocr_kept,
        "pipeline": pipeline,
        "skipped_reason": skipped_reason,
        "error_detail": error_detail,
        "user_hint": _user_hint(skipped_reason, invoked=invoked, accepted=accepted),
        "ui": {
            "show_ai_badge": bool(invoked and accepted_list),
            "review_ai_fields": list(accepted_list),
            "ocr_first": True,
            "llm_overwrites_ocr": False,
            "rag_values_redacted": True,
        },
    }


def _user_hint(
    skipped_reason: str | None,
    *,
    invoked: bool,
    accepted: list[str] | None,
) -> str | None:
    if skipped_reason == "model_not_found":
        return (
            "AI assist could not reach the configured Groq model. "
            "Update GROQ_MODEL (e.g. openai/gpt-oss-20b) and retry."
        )
    if skipped_reason in {"unavailable", "timeout", "rate_limited", "auth_failed"}:
        return (
            "AI assist was unavailable; OCR results were kept. "
            "You can retry with use_llm=true."
        )
    if skipped_reason == "no_empty_fields":
        return "OCR already filled every field — AI assist had nothing to add."
    if skipped_reason == "ineligible_document_type":
        return (
            "AI assist is disabled for this document type on the server "
            "(LLM_ELIGIBLE_DOCUMENT_TYPES)."
        )
    if invoked and accepted:
        return (
            "AI suggested additional fields from the document text — "
            "please review before confirming."
        )
    if invoked and not accepted:
        return "AI ran but could not ground new field values in the document text."
    return None
