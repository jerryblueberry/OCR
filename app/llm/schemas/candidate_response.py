"""Structured candidate payload expected from the local LLM."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class LLMCandidate(BaseModel):
    field: str
    value: Any = None
    source_text: str | None = None
    evidence_quote: str | None = None
    reason: str | None = None


class LLMCandidateResponse(BaseModel):
    document_type: str | None = None
    candidates: list[LLMCandidate] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


CANDIDATE_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "document_type": {"type": "string"},
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "field": {"type": "string"},
                    "value": {},
                    "source_text": {"type": "string"},
                    "evidence_quote": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["field", "value", "evidence_quote"],
            },
        },
        "missing_fields": {"type": "array", "items": {"type": "string"}},
        "warnings": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["candidates"],
}
