"""Placeholder for a future llama.cpp provider."""

from __future__ import annotations

from typing import Any

from app.llm.providers.errors import LLMProviderError


class LlamaCppProvider:
    def generate_structured(
        self,
        prompt: str,
        schema: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        raise LLMProviderError(
            "llama_cpp provider not configured; use LOCAL_LLM_PROVIDER=ollama or groq"
        )
