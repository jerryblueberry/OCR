"""Shared constants for optional local-LLM fallback (keep codes/docs aligned)."""

from __future__ import annotations

# Legacy default allowlist (used only if settings parsing fails).
# Runtime eligibility: settings.LLM_ELIGIBLE_DOCUMENT_TYPES ("*" = all types).
ELIGIBLE_DOCUMENT_TYPES = frozenset({"cv", "unknown"})

# Conservative confidence so review UI prioritises LLM fills.
LOCAL_LLM_CONFIDENCE = 0.55

# Warning codes emitted by app.llm.fallback_service — keep in sync with
# app.messaging.user_messages._CATALOG and docs/LOCAL_LLM_RUNBOOK.md.
CODE_CANDIDATE = "LOCAL_LLM_CANDIDATE"
CODE_UNAVAILABLE = "LOCAL_LLM_UNAVAILABLE"
CODE_TIMEOUT = "LOCAL_LLM_TIMEOUT"
CODE_INVALID_OUTPUT = "LOCAL_LLM_INVALID_OUTPUT"
CODE_UNGROUNDED = "LOCAL_LLM_UNGROUNDED"
CODE_BUSY = "LOCAL_LLM_BUSY"

# None of these are in BLOCKING_WARNING_CODES — they must not auto-fail status.
NON_BLOCKING_LLM_CODES = frozenset(
    {
        CODE_CANDIDATE,
        CODE_UNAVAILABLE,
        CODE_TIMEOUT,
        CODE_INVALID_OUTPUT,
        CODE_UNGROUNDED,
        CODE_BUSY,
    }
)
