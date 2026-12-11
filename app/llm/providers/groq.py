"""Groq OpenAI-compatible chat completions provider (cloud; opt-in only)."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import settings
from app.llm.providers.errors import LLMProviderError
from app.llm.providers.groq_models import DEFAULT_GROQ_MODEL, GROQ_MODEL_FALLBACKS
from app.llm.providers.json_util import parse_json_object
from app.llm.schemas.candidate_response import (
    LLMCandidateResponse,
    sanitise_candidate_response,
)

logger = logging.getLogger(__name__)


class GroqProvider:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
    ) -> None:
        self.api_key = (api_key if api_key is not None else settings.GROQ_API_KEY).strip()
        self.model = model or settings.GROQ_MODEL or DEFAULT_GROQ_MODEL
        self.base_url = (base_url or settings.GROQ_BASE_URL).rstrip("/")

    def _models(self) -> list[str]:
        raw = (settings.GROQ_MODEL_FALLBACKS or "").strip()
        fallbacks = [p.strip() for p in raw.split(",") if p.strip()] or list(
            GROQ_MODEL_FALLBACKS
        )
        out: list[str] = []
        for mid in [self.model, *fallbacks]:
            if mid and mid not in out:
                out.append(mid)
        return out

    def generate_structured(
        self,
        prompt: str,
        schema: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        if not self.api_key:
            raise LLMProviderError("GROQ_API_KEY is not configured")

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        _ = schema
        last_exc: Exception | None = None
        for model_id in self._models():
            body = {
                "model": model_id,
                "temperature": 0.0,
                "max_tokens": settings.LOCAL_LLM_MAX_TOKENS,
                "response_format": {"type": "json_object"},
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You return JSON only. Never invent facts not present "
                            "in OCR text. Never decide compliance or clearance."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
            }
            try:
                with httpx.Client(timeout=timeout) as client:
                    resp = client.post(url, json=body, headers=headers)
                    if resp.status_code == 429:
                        raise LLMProviderError("groq rate limited")
                    if resp.status_code == 404:
                        logger.info("groq_model_missing model=%s", model_id)
                        last_exc = LLMProviderError("groq model_not_found")
                        continue
                    resp.raise_for_status()
                    data = resp.json()
                raw = data["choices"][0]["message"]["content"]
                if not isinstance(raw, str) or not raw.strip():
                    raise LLMProviderError("groq empty response")
                parsed = parse_json_object(raw)
                # Same Pydantic gate as the LangChain path.
                try:
                    model = LLMCandidateResponse.model_validate(parsed)
                except Exception as exc:  # noqa: BLE001
                    raise LLMProviderError("LLM response was not valid candidates") from exc
                allowed = None
                if isinstance(schema, dict):
                    # Callers may pass allowed field names under schema["allowed_fields"].
                    raw_allowed = schema.get("allowed_fields")
                    if isinstance(raw_allowed, list):
                        allowed = [str(x) for x in raw_allowed]
                return sanitise_candidate_response(model, allowed_fields=allowed)
            except httpx.TimeoutException as exc:
                raise LLMProviderError("groq timeout") from exc
            except LLMProviderError:
                raise
            except httpx.HTTPError as exc:
                last_exc = exc
                logger.info("groq_http_error model=%s type=%s", model_id, type(exc).__name__)
                continue
            except (KeyError, IndexError, TypeError) as exc:
                raise LLMProviderError("groq empty response") from exc
        raise LLMProviderError(
            f"groq unavailable: {type(last_exc).__name__ if last_exc else 'model_not_found'}"
        )
