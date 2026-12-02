"""Unseen/unknown docs: discovery + LLM gap-fill + stable extraction_context."""

from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.extractors import dispatch as dispatch_mod
from app.extractors.dispatch import extract_for_type
from app.services.document_processor import _build_extraction_context


class _FakeProvider:
    def __init__(self, payload: dict[str, Any]):
        self.payload = payload
        self.calls = 0

    def generate_structured(
        self, prompt: str, schema: dict[str, Any], timeout: float
    ) -> dict[str, Any]:
        self.calls += 1
        return self.payload


def test_unsupported_type_uses_discovery_and_llm(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", True)
    monkeypatch.setattr(settings, "LLM_ELIGIBLE_DOCUMENT_TYPES", "*")
    monkeypatch.setattr(settings, "ENABLE_LLM_RAG", False)
    monkeypatch.setattr(settings, "ENABLE_LANGCHAIN_GROQ", False)

    provider = _FakeProvider(
        {
            "candidates": [
                {
                    "field": "full_name",
                    "value": "Jane Citizen",
                    "evidence_quote": "Jane Citizen",
                }
            ]
        }
    )

    from app.llm import fallback_service as fb
    from app.registry.loader import get_document_type as real_get

    def _get(key: str):
        if key == "brand_new_form":
            return None
        return real_get(key)

    monkeypatch.setattr(dispatch_mod, "get_document_type", _get)

    original = fb.apply_local_llm_fallback

    def _wrapped(**kwargs):
        kwargs["provider"] = provider
        return original(**kwargs)

    monkeypatch.setattr(fb, "apply_local_llm_fallback", _wrapped)

    fields, warnings, status, extras = extract_for_type(
        "brand_new_form",
        "Certificate\nJane Citizen\nReference ABC123",
        source_page=1,
        use_llm=True,
    )
    assert status == "needs_review"
    assert extras.get("unseen_document") is True
    assert any(w.code == "UNSUPPORTED_DOCUMENT_TYPE" for w in warnings)
    assert provider.calls == 1
    assert fields["full_name"].value == "Jane Citizen"
    assert fields["full_name"].source in {"local_llm", "groq", "discovery", "ocr"}


def test_unknown_marks_unseen(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", False)
    _fields, warnings, status, extras = extract_for_type(
        "unknown",
        "Name: Jane Citizen\nDate of birth: 01/01/1990",
        source_page=1,
        use_llm=False,
    )
    assert status == "needs_review"
    assert extras.get("unseen_document") is True
    assert any(w.code == "UNKNOWN_DOCUMENT_TYPE" for w in warnings)


def test_extraction_context_marks_unseen():
    ctx = _build_extraction_context(
        existing={"reasoning": "from llm"},
        use_llm=True,
        document_type="unknown",
        hinted_document_type=None,
        classified_document_type="unknown",
        classification_confidence=0.2,
        top_candidate_types=[{"document_type": "cv", "score": 3}],
        unseen_document=True,
        llm_assist={"invoked": True, "skipped_reason": None},
    )
    assert ctx["unseen_document"] is True
    assert ctx["type_source"] == "unknown"
    assert ctx["mode"] == "ocr_plus_llm"
    assert ctx["llm_invoked"] is True
    assert ctx["top_candidate_types"] == ["cv"]
    assert ctx["use_llm_requested"] is True


def test_extraction_context_host_hint():
    ctx = _build_extraction_context(
        existing=None,
        use_llm=False,
        document_type="insurance_policy",
        hinted_document_type="insurance_policy",
        classified_document_type="cv",
        classification_confidence=0.4,
        top_candidate_types=[],
        unseen_document=False,
        llm_assist=None,
    )
    assert ctx["type_source"] == "host_hint"
    assert ctx["mode"] == "ocr_only"
    assert ctx["unseen_document"] is False
