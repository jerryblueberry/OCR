"""Local LLM fallback: disabled by default; grounding rejects hallucinations."""

from __future__ import annotations

from typing import Any

import pytest

from app.core.config import settings
from app.extractors.base import field
from app.llm.fallback_service import apply_local_llm_fallback, is_llm_eligible
from app.llm.providers.errors import LLMProviderError
from app.registry.loader import get_document_type


class _FakeProvider:
    def __init__(self, payload: dict[str, Any] | None = None, error: Exception | None = None):
        self.payload = payload or {"candidates": []}
        self.error = error
        self.calls = 0

    def generate_structured(
        self, prompt: str, schema: dict[str, Any], timeout: float
    ) -> dict[str, Any]:
        self.calls += 1
        if self.error:
            raise self.error
        return self.payload


@pytest.fixture
def cv_spec():
    spec = get_document_type("cv")
    assert spec is not None
    return spec


@pytest.fixture
def wwcc_spec():
    spec = get_document_type("wwcc")
    assert spec is not None
    return spec


def test_eligible_defaults_to_all_types(monkeypatch):
    monkeypatch.setattr(settings, "LLM_ELIGIBLE_DOCUMENT_TYPES", "*")
    assert is_llm_eligible("cv")
    assert is_llm_eligible("unknown")
    assert is_llm_eligible("wwcc")
    assert is_llm_eligible("insurance_policy")
    assert is_llm_eligible("drivers_licence")


def test_eligible_respects_allowlist(monkeypatch):
    monkeypatch.setattr(
        settings, "LLM_ELIGIBLE_DOCUMENT_TYPES", "cv,unknown,insurance_policy"
    )
    assert is_llm_eligible("cv")
    assert is_llm_eligible("insurance_policy")
    assert not is_llm_eligible("wwcc")
    assert not is_llm_eligible("drivers_licence")


def test_flag_off_never_calls_provider(cv_spec, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", False)
    provider = _FakeProvider(
        {
            "candidates": [
                {
                    "field": "full_name",
                    "value": "Jane Doe",
                    "evidence_quote": "Jane Doe",
                }
            ]
        }
    )
    fields = {"full_name": field(None)}
    text = "Jane Doe\nCurriculum Vitae\nSkills: Python"
    out, warnings, extras = apply_local_llm_fallback(
        spec=cv_spec,
        fields=fields,
        text=text,
        source_page=1,
        use_llm=True,
        provider=provider,
    )
    assert provider.calls == 0
    assert out["full_name"].value is None
    assert warnings == []
    assert extras.get("llm_skipped_reason") == "env_disabled"


def test_restricted_type_never_calls_provider(wwcc_spec, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", True)
    monkeypatch.setattr(settings, "LLM_ELIGIBLE_DOCUMENT_TYPES", "cv,unknown")
    provider = _FakeProvider(
        {
            "candidates": [
                {
                    "field": "document_number",
                    "value": "WWC123",
                    "evidence_quote": "WWC123",
                }
            ]
        }
    )
    fields = {"document_number": field(None), "full_name": field(None)}
    out, _, extras = apply_local_llm_fallback(
        spec=wwcc_spec,
        fields=fields,
        text="WWCC WWC123 Jane",
        source_page=1,
        use_llm=True,
        provider=provider,
    )
    assert provider.calls == 0
    assert extras.get("llm_skipped_reason") == "ineligible_document_type"
    assert out["document_number"].value is None


def test_insurance_type_gapfills_when_all_types_allowed(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", True)
    monkeypatch.setattr(settings, "LLM_ELIGIBLE_DOCUMENT_TYPES", "*")
    monkeypatch.setattr(settings, "ENABLE_LLM_RAG", False)
    spec = get_document_type("insurance_policy")
    assert spec is not None
    provider = _FakeProvider(
        {
            "candidates": [
                {
                    "field": "policy_number",
                    "value": "POL123456",
                    "evidence_quote": "Policy number POL123456",
                }
            ]
        }
    )
    fields = {
        "full_name": field("Jane Citizen", source="ocr"),
        "policy_number": field(None),
        "cover_type": field(None),
        "expiry_date": field(None),
    }
    out, _, extras = apply_local_llm_fallback(
        spec=spec,
        fields=fields,
        text="Policyholder Jane Citizen\nPolicy number POL123456\nCover Comprehensive",
        source_page=1,
        use_llm=True,
        provider=provider,
    )
    assert provider.calls == 1
    assert out["full_name"].value == "Jane Citizen"
    assert out["full_name"].source == "ocr"
    assert out["policy_number"].value == "POL123456"
    assert "policy_number" in (extras.get("local_llm_accepted") or [])


def test_accepts_grounded_candidate(cv_spec, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", True)
    monkeypatch.setattr(settings, "LOCAL_LLM_PROVIDER", "ollama")
    monkeypatch.setattr(settings, "LOCAL_LLM_MAX_CONCURRENCY", 1)
    provider = _FakeProvider(
        {
            "candidates": [
                {
                    "field": "full_name",
                    "value": "Jane Doe",
                    "evidence_quote": "Jane Doe",
                }
            ]
        }
    )
    fields = {"full_name": field(None)}
    text = "Jane Doe\nEmail: jane@example.com\nSkills\nPython"
    out, warnings, extras = apply_local_llm_fallback(
        spec=cv_spec,
        fields=fields,
        text=text,
        source_page=1,
        use_llm=True,
        provider=provider,
    )
    assert provider.calls == 1
    assert out["full_name"].value == "Jane Doe"
    assert out["full_name"].source == "local_llm"
    assert extras.get("local_llm_accepted") == ["full_name"]
    assert any(w.code == "LOCAL_LLM_CANDIDATE" for w in warnings)


def test_rejects_ungrounded_hallucination(cv_spec, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", True)
    provider = _FakeProvider(
        {
            "candidates": [
                {
                    "field": "full_name",
                    "value": "Totally Fake Person",
                    "evidence_quote": "Jane Doe",
                }
            ]
        }
    )
    fields = {"full_name": field(None)}
    text = "Jane Doe\nCurriculum Vitae"
    out, warnings, extras = apply_local_llm_fallback(
        spec=cv_spec,
        fields=fields,
        text=text,
        source_page=1,
        use_llm=True,
        provider=provider,
    )
    assert out["full_name"].value is None
    assert "full_name" in (extras.get("local_llm_rejected") or [])
    assert any(w.code == "LOCAL_LLM_UNGROUNDED" for w in warnings)


def test_provider_error_is_soft(cv_spec, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", True)
    provider = _FakeProvider(error=LLMProviderError("timeout"))
    fields = {"full_name": field(None)}
    out, warnings, extras = apply_local_llm_fallback(
        spec=cv_spec,
        fields=fields,
        text="Jane Doe CV",
        source_page=1,
        use_llm=True,
        provider=provider,
    )
    assert out["full_name"].value is None
    assert any(w.code == "LOCAL_LLM_TIMEOUT" for w in warnings)
    assert extras.get("local_llm_error")


def test_list_string_normalises_comma_separated(cv_spec, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", True)
    # Force required gap so LLM runs; skills is list_string in cv.yaml
    provider = _FakeProvider(
        {
            "candidates": [
                {
                    "field": "full_name",
                    "value": "Jane Doe",
                    "evidence_quote": "Jane Doe",
                },
                {
                    "field": "skills",
                    "value": "Python, JavaScript",
                    "evidence_quote": "Python, JavaScript",
                },
            ]
        }
    )
    fields = {"full_name": field(None), "skills": field(None)}
    text = "Jane Doe\nSkills\nPython, JavaScript"
    out, _, extras = apply_local_llm_fallback(
        spec=cv_spec,
        fields=fields,
        text=text,
        source_page=1,
        use_llm=True,
        provider=provider,
    )
    assert out["skills"].value == ["Python", "JavaScript"]
    assert "skills" in (extras.get("local_llm_accepted") or [])


def test_llm_codes_are_non_blocking():
    from app.llm.constants import NON_BLOCKING_LLM_CODES
    from app.validators.common import BLOCKING_WARNING_CODES

    assert NON_BLOCKING_LLM_CODES.isdisjoint(BLOCKING_WARNING_CODES)


def test_gapfills_optional_when_required_already_filled(cv_spec, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", True)
    monkeypatch.setattr(settings, "LLM_ELIGIBLE_DOCUMENT_TYPES", "*")
    provider = _FakeProvider(
        {
            "candidates": [
                {
                    "field": "skills",
                    "value": ["Python"],
                    "evidence_quote": "Python",
                }
            ]
        }
    )
    fields = {
        "full_name": field("Jane Doe", source="ocr"),
        "skills": field(None),
    }
    out, _, extras = apply_local_llm_fallback(
        spec=cv_spec,
        fields=fields,
        text="Jane Doe\nSkills Python",
        source_page=1,
        use_llm=True,
        provider=provider,
    )
    assert provider.calls == 1
    assert out["full_name"].value == "Jane Doe"
    assert out["full_name"].source == "ocr"
    assert out["skills"].value == ["Python"]
    assert extras.get("llm_skipped_reason") is None


def test_skips_when_no_empty_fields(cv_spec, monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", True)
    provider = _FakeProvider({"candidates": []})
    fields = {key: field("filled", source="ocr") for key in cv_spec.fields}
    out, _, extras = apply_local_llm_fallback(
        spec=cv_spec,
        fields=fields,
        text="Jane Doe\nSkills Python",
        source_page=1,
        use_llm=True,
        provider=provider,
    )
    assert provider.calls == 0
    assert extras.get("llm_skipped_reason") == "no_empty_fields"
    assert out["full_name"].value == "filled"
