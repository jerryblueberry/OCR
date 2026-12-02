"""Ollama HTTP provider (local network only)."""

from __future__ import annotations

from typing import Any

import httpx

from app.core.config import settings
from app.llm.providers.errors import LLMProviderError
from app.llm.providers.json_util import parse_json_object


class OllamaProvider:
    def __init__(
        self,
        *,
        base_url: str | None = None,
        model: str | None = None,
    ) -> None:
        self.base_url = (base_url or settings.LOCAL_LLM_BASE_URL).rstrip("/")
        self.model = model or settings.LOCAL_LLM_MODEL

    def generate_structured(
        self,
        prompt: str,
        schema: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        url = f"{self.base_url}/api/generate"
        body = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "format": "json",
            "options": {
                "num_predict": settings.LOCAL_LLM_MAX_TOKENS,
                "temperature": 0.0,
            },
        }
        _ = schema
        try:
            with httpx.Client(timeout=timeout) as client:
                resp = client.post(url, json=body)
                resp.raise_for_status()
                data = resp.json()
        except httpx.TimeoutException as exc:
            raise LLMProviderError("local LLM timeout") from exc
        except httpx.HTTPError as exc:
            raise LLMProviderError(f"local LLM unavailable: {exc}") from exc

        raw = data.get("response")
        if not isinstance(raw, str) or not raw.strip():
            raise LLMProviderError("local LLM empty response")
        return parse_json_object(raw)


def get_provider():
    """Resolve configured LLM provider (ollama | groq | llama_cpp)."""
    from app.llm.base import LLMProvider

    provider = (settings.LOCAL_LLM_PROVIDER or "ollama").strip().lower()
    resolved: LLMProvider
    if provider == "ollama":
        resolved = OllamaProvider()
    elif provider == "groq":
        from app.llm.providers.groq import GroqProvider

        resolved = GroqProvider()
    elif provider in {"llama_cpp", "llamacpp", "llama.cpp"}:
        from app.llm.providers.llama_cpp import LlamaCppProvider

        resolved = LlamaCppProvider()
    else:
        raise LLMProviderError(f"unknown LOCAL_LLM_PROVIDER={provider!r}")
    return resolved
