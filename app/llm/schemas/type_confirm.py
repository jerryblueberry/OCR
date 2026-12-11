"""Structured payload for constrained document-type confirmation."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class TypeConfirmResponse(BaseModel):
    document_type: str
    evidence_quote: str
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    reason: str | None = None

    @field_validator("document_type", "evidence_quote", mode="before")
    @classmethod
    def _strip(cls, value: object) -> str:
        return str(value or "").strip()
