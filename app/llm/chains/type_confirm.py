"""Constrained LLM document-type confirm (top-k registry types only)."""

from __future__ import annotations

import logging
import re
from typing import Any

from app.core.config import settings
from app.extractors.grounding import is_grounded
from app.llm.providers.errors import LLMProviderError
from app.llm.schemas.type_confirm import TypeConfirmResponse
from app.registry.loader import load_registry

logger = logging.getLogger(__name__)

_SYSTEM = """You classify Australian / Kenya worker onboarding documents from OCR text.
Rules:
- Choose document_type ONLY from allowed_types (never invent a new type).
- Prefer the document title / heading over body keywords.
- evidence_quote must be copied verbatim from the OCR and support the type.
- If unsure, choose "unknown".
- Return structured JSON only.
"""


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower())


def _build_prompt(
    *,
    ocr_text: str,
    allowed_types: list[str],
    rules_winner: str | None,
    hinted_document_type: str | None,
    max_chars: int,
) -> str:
    snippet = (ocr_text or "")[: max(500, max_chars)]
    return (
        f"allowed_types: {allowed_types}\n"
        f"rules_winner: {rules_winner or 'unknown'}\n"
        f"host_hint: {hinted_document_type or 'none'}\n"
        f"ocr_text:\n{snippet}\n"
    )


def confirm_document_type(
    *,
    ocr_text: str,
    candidate_types: list[str],
    rules_winner: str | None = None,
    hinted_document_type: str | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    """
    Ask the LLM to pick among candidate_types (+ unknown).

    On any failure / ungrounded evidence / invented type: returns
    ``{accepted: False, ...}`` so the caller keeps the rules winner.
    """
    registry = load_registry()
    allowed: list[str] = []
    for key in candidate_types:
        k = (key or "").strip()
        if k and k in registry and k not in allowed:
            allowed.append(k)
    if "unknown" not in allowed:
        allowed.append("unknown")

    if not settings.ENABLE_LOCAL_LLM:
        return {"accepted": False, "reason": "env_disabled", "allowed_types": allowed}

    api_key = (settings.GROQ_API_KEY or "").strip()
    provider = (settings.LOCAL_LLM_PROVIDER or "").strip().lower()
    if provider != "groq" or not api_key:
        return {"accepted": False, "reason": "provider_unavailable", "allowed_types": allowed}

    timeout_s = timeout
    if timeout_s is None:
        timeout_s = max(0.5, min(8.0, settings.LOCAL_LLM_TIMEOUT_MS / 1000.0))

    prompt = _build_prompt(
        ocr_text=ocr_text,
        allowed_types=allowed,
        rules_winner=rules_winner,
        hinted_document_type=hinted_document_type,
        max_chars=min(6000, settings.LOCAL_LLM_MAX_INPUT_CHARS),
    )

    try:
        from langchain_groq import ChatGroq
    except ImportError:
        return {"accepted": False, "reason": "langchain_missing", "allowed_types": allowed}

    model_id = (settings.GROQ_MODEL or "").strip() or "openai/gpt-oss-20b"
    try:
        from langchain_core.messages import HumanMessage, SystemMessage

        llm = ChatGroq(
            model=model_id,
            api_key=api_key,
            temperature=0.0,
            max_tokens=256,
            timeout=timeout_s,
        )
        structured = llm.with_structured_output(
            TypeConfirmResponse, method="json_schema", include_raw=True
        )
        raw = structured.invoke(
            [SystemMessage(content=_SYSTEM), HumanMessage(content=prompt)]
        )
        if isinstance(raw, TypeConfirmResponse):
            parsed = raw
        elif isinstance(raw, dict) and isinstance(raw.get("parsed"), TypeConfirmResponse):
            parsed = raw["parsed"]
        elif isinstance(raw, dict) and isinstance(raw.get("parsed"), dict):
            parsed = TypeConfirmResponse.model_validate(raw["parsed"])
        else:
            return {"accepted": False, "reason": "invalid_output", "allowed_types": allowed}
    except Exception as exc:  # noqa: BLE001
        logger.info("type_confirm_failed code=%s", type(exc).__name__)
        return {
            "accepted": False,
            "reason": type(exc).__name__,
            "allowed_types": allowed,
        }

    chosen = (parsed.document_type or "").strip()
    if chosen not in allowed:
        return {
            "accepted": False,
            "reason": "invented_type",
            "document_type": chosen,
            "allowed_types": allowed,
        }

    evidence = (parsed.evidence_quote or "").strip()
    flat = _flat(ocr_text)
    if not evidence or not is_grounded(evidence, flat):
        return {
            "accepted": False,
            "reason": "ungrounded_evidence",
            "document_type": chosen,
            "allowed_types": allowed,
        }

    return {
        "accepted": True,
        "document_type": chosen,
        "confidence": float(parsed.confidence),
        "evidence_quote": evidence[:200],
        "reason": parsed.reason,
        "allowed_types": allowed,
        "type_source": "llm_confirm",
    }


def maybe_confirm_classification(
    *,
    text: str,
    classification: dict,
    hinted_document_type: str | None = None,
) -> dict:
    """
    Optionally refine ``classification`` via constrained LLM confirm.

    Never invents types. On failure, returns the original classification.
    """
    from app.classifiers.rules_classifier import needs_type_confirm

    if not needs_type_confirm(classification, hinted_document_type):
        out = dict(classification)
        out.setdefault("type_source", "rules")
        return out

    top = [
        str(item.get("document_type"))
        for item in (classification.get("top_candidate_types") or [])
        if isinstance(item, dict) and item.get("document_type")
    ]
    rules_winner = classification.get("document_type")
    if rules_winner and rules_winner not in top:
        top = [str(rules_winner), *top]
    if hinted_document_type and hinted_document_type not in top:
        top.append(hinted_document_type)

    result = confirm_document_type(
        ocr_text=text,
        candidate_types=top,
        rules_winner=str(rules_winner) if rules_winner else None,
        hinted_document_type=hinted_document_type,
    )
    out = dict(classification)
    out["type_confirm"] = {
        "accepted": result.get("accepted"),
        "reason": result.get("reason"),
        "document_type": result.get("document_type"),
    }
    if not result.get("accepted"):
        out.setdefault("type_source", out.get("type_source") or "rules")
        return out

    chosen = result["document_type"]
    registry = load_registry()
    out["document_type"] = chosen
    out["confidence"] = max(
        float(out.get("confidence") or 0.0),
        float(result.get("confidence") or 0.0),
    )
    if chosen in registry:
        out["document_title_detected"] = registry[chosen].display_name
    out["type_source"] = "llm_confirm"
    return out
