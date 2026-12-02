"""LangChain-assisted extraction chains (RAG few-shot + structured JSON)."""

from app.llm.chains.candidate_chain import run_candidate_extraction_chain

__all__ = ["run_candidate_extraction_chain"]
