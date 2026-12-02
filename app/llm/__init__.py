"""Optional local LLM candidate fallback (disabled by default)."""

from app.llm.constants import ELIGIBLE_DOCUMENT_TYPES
from app.llm.fallback_service import apply_local_llm_fallback, is_llm_eligible

__all__ = [
    "ELIGIBLE_DOCUMENT_TYPES",
    "apply_local_llm_fallback",
    "is_llm_eligible",
]
