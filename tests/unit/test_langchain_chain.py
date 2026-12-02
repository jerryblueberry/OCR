"""LangChain Groq candidate chain (mocked — no live API)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.core.config import settings
from app.llm.chains.candidate_chain import (
    examples_to_langchain_docs,
    format_rag_context,
    run_candidate_extraction_chain,
)
from app.llm.providers.errors import LLMProviderError
from app.llm.rag.retriever import FewShotExample


def test_examples_to_langchain_docs():
    docs = examples_to_langchain_docs(
        [
            FewShotExample(
                document_type="cv",
                ocr_snippet="Jane Doe\nSkills Python",
                fields={"full_name": "Jane Doe", "skills": ["Python"]},
            )
        ]
    )
    assert len(docs) == 1
    assert "Jane Doe" in docs[0].page_content
    assert docs[0].metadata["document_type"] == "cv"
    assert "full_name" in docs[0].metadata["field_keys"]


def test_format_rag_context_empty():
    assert "no retrieved" in format_rag_context([])


def test_run_candidate_chain_mocked(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_test_not_real")
    monkeypatch.setattr(settings, "GROQ_MODEL", "openai/gpt-oss-20b")
    monkeypatch.setattr(settings, "GROQ_MODEL_FALLBACKS", "openai/gpt-oss-20b")

    fake_msg = MagicMock()
    fake_msg.content = (
        '{"candidates":[{"field":"full_name","value":"Jane Doe",'
        '"evidence_quote":"Jane Doe"}],"missing_fields":[],"warnings":[]}'
    )

    with patch("langchain_groq.ChatGroq") as chat_cls:
        instance = MagicMock()
        instance.invoke.return_value = fake_msg
        chat_cls.return_value = instance
        out = run_candidate_extraction_chain(
            document_id="t1",
            document_type="cv",
            ocr_text="Jane Doe\nCV",
            allowed_fields=["full_name"],
            few_shot=[
                FewShotExample(
                    document_type="cv",
                    ocr_snippet="Alex\nSkills",
                    fields={"full_name": "Alex"},
                )
            ],
            timeout=5.0,
        )

    assert out["candidates"][0]["field"] == "full_name"
    chat_cls.assert_called_once()
    instance.invoke.assert_called_once()


def test_run_candidate_chain_requires_key(monkeypatch):
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")
    with pytest.raises(LLMProviderError, match="GROQ_API_KEY"):
        run_candidate_extraction_chain(
            document_id="t1",
            document_type="cv",
            ocr_text="x",
            allowed_fields=["full_name"],
        )
