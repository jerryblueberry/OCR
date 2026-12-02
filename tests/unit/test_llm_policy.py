"""Per-request use_llm vs env master switch."""

from __future__ import annotations

from app.core.config import settings
from app.extractors.base import field
from app.llm.fallback_service import apply_local_llm_fallback
from app.llm.policy import llm_fallback_allowed, rag_allowed
from app.registry.loader import get_document_type


def test_policy_requires_env_and_request(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", True)
    assert llm_fallback_allowed(use_llm=True) is True
    assert llm_fallback_allowed(use_llm=False) is False
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", False)
    assert llm_fallback_allowed(use_llm=True) is False


def test_rag_policy(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", True)
    monkeypatch.setattr(settings, "ENABLE_LLM_RAG", False)
    assert rag_allowed(use_llm=True) is False
    assert rag_allowed(use_llm=True, use_llm_rag=True) is True
    assert rag_allowed(use_llm=False, use_llm_rag=True) is False


def test_request_false_skips_even_when_env_on(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", True)
    monkeypatch.setattr(settings, "LOCAL_LLM_PROVIDER", "groq")
    spec = get_document_type("cv")
    assert spec is not None

    class _Boom:
        def generate_structured(self, *a, **k):
            raise AssertionError("must not call")

    out, warnings, extras = apply_local_llm_fallback(
        spec=spec,
        fields={"full_name": field(None)},
        text="Jane Doe CV",
        source_page=1,
        provider=_Boom(),  # type: ignore[arg-type]
        use_llm=False,
    )
    assert out["full_name"].value is None
    assert warnings == []
    assert extras.get("llm_skipped_reason") == "request_use_llm_false"
