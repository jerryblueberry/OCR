"""Groq provider + OCR-first fast path (no network in unit tests)."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.core.config import settings
from app.extractors.base import field
from app.llm.fallback_service import apply_local_llm_fallback
from app.llm.providers.errors import LLMProviderError
from app.llm.providers.groq import GroqProvider
from app.llm.providers.ollama import get_provider
from app.registry.loader import get_document_type


def test_get_provider_groq(monkeypatch):
    monkeypatch.setattr(settings, "LOCAL_LLM_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_test_not_real")
    provider = get_provider()
    assert isinstance(provider, GroqProvider)


def test_groq_requires_api_key(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")
    with pytest.raises(LLMProviderError, match="GROQ_API_KEY"):
        GroqProvider().generate_structured("{}", {}, timeout=1.0)


def test_groq_parses_json_response(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_test_not_real")
    monkeypatch.setattr(settings, "GROQ_MODEL", "openai/gpt-oss-20b")
    monkeypatch.setattr(settings, "GROQ_MODEL_FALLBACKS", "openai/gpt-oss-20b")
    payload = {
        "choices": [
            {
                "message": {
                    "content": '{"candidates":[{"field":"full_name","value":"Jane","evidence_quote":"Jane"}]}'
                }
            }
        ]
    }
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.raise_for_status = MagicMock()
    mock_resp.json.return_value = payload

    with patch("app.llm.providers.groq.httpx.Client") as client_cls:
        client = MagicMock()
        client.__enter__.return_value = client
        client.__exit__.return_value = False
        client.post.return_value = mock_resp
        client_cls.return_value = client
        out = GroqProvider().generate_structured("prompt", {}, timeout=5.0)

    assert out["candidates"][0]["field"] == "full_name"
    # Ensure key is sent via Authorization header, not logged in body.
    _args, kwargs = client.post.call_args
    assert "Authorization" in kwargs["headers"]
    assert "gsk_test_not_real" in kwargs["headers"]["Authorization"]


def test_groq_timeout_maps_to_provider_error(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_test_not_real")
    with patch("app.llm.providers.groq.httpx.Client") as client_cls:
        client = MagicMock()
        client.__enter__.return_value = client
        client.__exit__.return_value = False
        client.post.side_effect = httpx.TimeoutException("timed out")
        client_cls.return_value = client
        with pytest.raises(LLMProviderError, match="timeout"):
            GroqProvider().generate_structured("prompt", {}, timeout=1.0)


def test_happy_path_keeps_ocr_and_gapfills(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", True)
    monkeypatch.setattr(settings, "LOCAL_LLM_PROVIDER", "groq")
    monkeypatch.setattr(settings, "LLM_ELIGIBLE_DOCUMENT_TYPES", "*")
    monkeypatch.setattr(settings, "ENABLE_LLM_RAG", False)
    spec = get_document_type("cv")
    assert spec is not None

    class _Fake:
        def generate_structured(self, *args: Any, **kwargs: Any) -> dict:
            return {
                "candidates": [
                    {
                        "field": "skills",
                        "value": ["Python"],
                        "evidence_quote": "Python",
                    }
                ]
            }

    fields = {
        "full_name": field("Jane Doe", source="ocr"),
        "skills": field(None),
    }
    out, warnings, extras = apply_local_llm_fallback(
        spec=spec,
        fields=fields,
        text="Jane Doe\nSkills Python",
        source_page=1,
        use_llm=True,
        provider=_Fake(),  # type: ignore[arg-type]
    )
    assert out["full_name"].value == "Jane Doe"
    assert out["full_name"].source == "ocr"
    assert out["skills"].value == ["Python"]
    assert extras.get("llm_assist", {}).get("invoked") is True


def test_groq_source_provenance(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", True)
    monkeypatch.setattr(settings, "LOCAL_LLM_PROVIDER", "groq")
    monkeypatch.setattr(settings, "ENABLE_LLM_RAG", False)
    spec = get_document_type("cv")
    assert spec is not None

    class _Fake:
        def generate_structured(self, prompt: str, schema: dict, timeout: float) -> dict:
            return {
                "candidates": [
                    {
                        "field": "full_name",
                        "value": "Jane Doe",
                        "evidence_quote": "Jane Doe",
                    }
                ]
            }

    fields = {"full_name": field(None)}
    out, _, extras = apply_local_llm_fallback(
        spec=spec,
        fields=fields,
        text="Jane Doe\nCurriculum Vitae",
        source_page=1,
        use_llm=True,
        provider=_Fake(),  # type: ignore[arg-type]
    )
    assert out["full_name"].source == "groq"
    assert extras.get("llm_provider") == "groq"
