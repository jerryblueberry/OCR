"""Few-shot RAG retrieval (memory store; no live Postgres required)."""

from __future__ import annotations

from app.core.config import settings
from app.llm.embeddings import cosine_similarity, embed_text
from app.llm.prompts.candidate_extraction import build_candidate_prompt
from app.llm.rag.retriever import retrieve_few_shot_examples
from app.llm.rag.store import (
    RagExampleRow,
    clear_memory_store,
    upsert_memory_example,
)


def test_embed_text_normalized():
    v = embed_text("Python JavaScript support worker NDIS")
    assert len(v) == settings.LLM_RAG_EMBED_DIM
    assert abs(sum(x * x for x in v) - 1.0) < 1e-6


def test_retrieve_few_shot_when_enabled(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LLM_RAG", True)
    monkeypatch.setattr(settings, "LLM_RAG_USE_DB", False)
    monkeypatch.setattr(settings, "LLM_RAG_TOP_K", 2)
    clear_memory_store()
    upsert_memory_example(
        RagExampleRow(
            document_type="cv",
            ocr_snippet="Jane Doe\nSkills\nPython, First aid",
            fields_json={"full_name": "Jane Doe", "skills": ["Python", "First aid"]},
            embedding=embed_text("Jane Doe Skills Python First aid"),
            source="fixture",
        )
    )
    upsert_memory_example(
        RagExampleRow(
            document_type="cv",
            ocr_snippet="Unrelated vehicle registration ACME 123",
            fields_json={"plate": "ACME123"},
            embedding=embed_text("vehicle registration plate"),
            source="fixture",
        )
    )
    hits = retrieve_few_shot_examples(
        document_type="cv",
        ocr_text="Jane Doe curriculum vitae skills Python",
    )
    assert hits
    assert hits[0].fields.get("full_name") == "Jane Doe"
    # Self-similarity of similar text should beat unrelated.
    assert cosine_similarity(
        embed_text("Jane Doe skills Python"),
        embed_text("Jane Doe Skills Python First aid"),
    ) > cosine_similarity(
        embed_text("Jane Doe skills Python"),
        embed_text("vehicle registration plate"),
    )


def test_rag_policy_gates_retrieval(monkeypatch):
    from app.llm.policy import rag_allowed

    monkeypatch.setattr(settings, "ENABLE_LOCAL_LLM", True)
    monkeypatch.setattr(settings, "ENABLE_LLM_RAG", False)
    assert rag_allowed(use_llm=True) is False
    assert rag_allowed(use_llm=True, use_llm_rag=True) is True


def test_unseen_rag_pools_fallback_types(monkeypatch):
    monkeypatch.setattr(settings, "ENABLE_LLM_RAG", True)
    monkeypatch.setattr(settings, "LLM_RAG_USE_DB", False)
    monkeypatch.setattr(settings, "LLM_RAG_TOP_K", 2)
    monkeypatch.setattr(
        settings,
        "LLM_RAG_UNSEEN_FALLBACK_TYPES",
        "cv,insurance_policy,unknown",
    )
    clear_memory_store()
    upsert_memory_example(
        RagExampleRow(
            document_type="insurance_policy",
            ocr_snippet="Policyholder Pat Lee Policy number POL112233 Period of insurance",
            fields_json={"full_name": "Pat Lee", "document_number": "POL112233"},
            embedding=embed_text(
                "Policyholder Pat Lee Policy number POL112233 Period of insurance"
            ),
            source="fixture",
        )
    )
    hits = retrieve_few_shot_examples(
        document_type="unknown",
        ocr_text="Insurance policy schedule Policyholder Pat Lee POL112233",
        unseen=True,
        candidate_types=["insurance_policy"],
    )
    assert hits
    assert hits[0].document_type in {"insurance_policy", "unknown", "cv"}
    assert hits[0].fields.get("full_name") == "Pat Lee"


def test_prompt_includes_few_shot():
    prompt = build_candidate_prompt(
        document_id="t1",
        document_type="cv",
        ocr_text="Name: Pat",
        allowed_fields=["full_name"],
        max_input_chars=1000,
        few_shot=[
            {
                "document_type": "cv",
                "ocr_snippet": "Name: Alex email alex@example.com policy POL998877",
                "fields": {"full_name": "Alex"},
            }
        ],
    )
    assert "Few-shot examples" in prompt
    assert "SCRUBBED" in prompt or "redacted" in prompt.lower()
    # Example values must not be copyable from RAG context.
    assert "Name: Alex" not in prompt
    assert "alex@example.com" not in prompt
    assert "POL998877" not in prompt
    assert "[NAME]" in prompt or "<REDACTED>" in prompt
    assert "<REDACTED>" in prompt
    assert "full_name" in prompt


def test_scrub_and_structural_embeddings():
    from app.llm.scrub import few_shot_for_prompt, scrub_ocr_snippet

    scrubbed = scrub_ocr_snippet(
        "Policyholder Jane Doe jane@x.com POL112233 +61 400 111 222"
    )
    assert "jane@x.com" not in scrubbed
    assert "[EMAIL]" in scrubbed
    assert "[ID]" in scrubbed or "POL" not in scrubbed
    rows = few_shot_for_prompt(
        [{"document_type": "insurance_policy", "ocr_snippet": scrubbed, "fields": {"number": "POL1"}}]
    )
    assert rows[0]["fields"]["number"] == "<REDACTED>"
    # Same structure, different IDs → still similar embeddings.
    a = embed_text("Policy number POL111 Period of insurance Policyholder")
    b = embed_text("Policy number POL999 Period of insurance Policyholder")
    assert cosine_similarity(a, b) > 0.5
