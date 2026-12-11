"""Structured candidate payload expected from the local LLM."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator


class LLMCandidate(BaseModel):
    field: str
    value: Any = None
    source_text: str | None = None
    evidence_quote: str | None = None
    reason: str | None = None

    @field_validator("evidence_quote", mode="before")
    @classmethod
    def _strip_evidence(cls, value: Any) -> Any:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @field_validator("field", mode="before")
    @classmethod
    def _strip_field(cls, value: Any) -> Any:
        if value is None:
            return ""
        return str(value).strip()


class LLMCandidateResponse(BaseModel):
    document_type: str | None = None
    candidates: list[LLMCandidate] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


CANDIDATE_JSON_SCHEMA: dict[str, Any] = {
    "title": "LLMCandidateResponse",
    "description": "Grounded field candidates from OCR text only",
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


def sanitise_candidate_response(
    payload: LLMCandidateResponse | dict[str, Any],
    *,
    allowed_fields: list[str] | None = None,
) -> dict[str, Any]:
    """
    Validate + filter LLM output for the gap-fill path.

    - Drop candidates with empty evidence_quote
    - Drop fields not in allowed_fields (when provided)
    - Cap candidates length to len(allowed_fields) (or keep as-is if unrestricted)
    """
    if isinstance(payload, LLMCandidateResponse):
        model = payload
    else:
        model = LLMCandidateResponse.model_validate(payload)

    allowed = {f.strip() for f in (allowed_fields or []) if f and str(f).strip()}
    cleaned: list[LLMCandidate] = []
    for cand in model.candidates:
        if not cand.field:
            continue
        if not (cand.evidence_quote or "").strip():
            continue
        if allowed and cand.field not in allowed:
            continue
        cleaned.append(cand)
        if allowed and len(cleaned) >= len(allowed):
            break

    out = model.model_copy(update={"candidates": cleaned})
    return out.model_dump()
