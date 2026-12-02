"""Few-shot RAG for LLM candidate extraction (not a chatbot)."""

from app.llm.rag.retriever import FewShotExample, retrieve_few_shot_examples

__all__ = ["FewShotExample", "retrieve_few_shot_examples"]
