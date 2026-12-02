"""Pydantic models mirroring dataset JSON schemas."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SourceKind = Literal[
    "official_specimen",
    "team_made",
    "consented_worker",
    "partner",
    "synthetic",
]
AnnotationStatus = Literal["draft", "verified", "disputed"]
FieldState = Literal[
    "present",
    "missing_in_document",
    "unreadable",
    "ambiguous",
    "not_applicable",
]
CaptureOrigin = Literal["digital", "scan", "phone_photo", "synthetic"]
CaptureFormat = Literal["pdf", "png", "jpg", "jpeg", "tiff", "tif", "heic"]


class SourceInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: SourceKind
    ref: str = Field(min_length=1, max_length=512)
    licence_or_consent_id: str = Field(min_length=1, max_length=256)


class CaptureInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: CaptureFormat
    origin: CaptureOrigin
    has_text_layer: bool
    conditions: list[str] = Field(default_factory=list)


class AnnotationInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: AnnotationStatus
    annotator: str | None = None
    reviewer: str | None = None
    verified_at: str | None = None


class DocumentMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_id: str = Field(min_length=2, max_length=128)
    document_type: str = Field(min_length=2, max_length=64)
    country: str | None = None
    issuer: str | None = None
    variant: str | None = None
    source: SourceInfo
    capture: CaptureInfo
    pages: int = Field(ge=1)
    sha256: str
    phash: str | None = None
    synthetic: bool
    contains_real_pii: bool
    retention_until: str | None = None
    annotation: AnnotationInfo
    parent_doc_id: str | None = None
    augmentation_recipe: dict[str, Any] | None = None

    @field_validator("sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        text = value.strip().lower()
        if len(text) != 64 or any(c not in "0123456789abcdef" for c in text):
            raise ValueError("sha256 must be 64 lowercase hex chars")
        return text


class FieldEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int | None = Field(default=None, ge=1)
    text: str | None = Field(default=None, max_length=512)
    bbox: list[float] | None = None


class GroundTruthField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: FieldState
    value: Any = None
    evidence: FieldEvidence | None = None

    @model_validator(mode="after")
    def _present_needs_value(self) -> GroundTruthField:
        if self.state == "present" and self.value is None:
            raise ValueError("present fields require a non-null value")
        return self


class GroundTruth(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_type: str = Field(min_length=2, max_length=64)
    country: str | None = None
    issuer: str | None = None
    fields: dict[str, GroundTruthField]


class ManifestEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_id: str = Field(min_length=2, max_length=128)
    document_type: str = Field(min_length=2, max_length=64)
    country: str | None = None
    issuer: str | None = None
    variant: str | None = None
    rel_dir: str = Field(min_length=3)
    sha256: str
    phash: str | None = None
    pages: int | None = Field(default=None, ge=1)
    source_kind: str | None = None
    annotation_status: AnnotationStatus
    synthetic: bool
    contains_real_pii: bool | None = None
    split: Literal["train", "validation", "test", "challenge"] | None = None
    capture_origin: str | None = None
    capture_conditions: list[str] | None = None
    parent_doc_id: str | None = None

    @field_validator("sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        text = value.strip().lower()
        if len(text) != 64 or any(c not in "0123456789abcdef" for c in text):
            raise ValueError("sha256 must be 64 lowercase hex chars")
        return text
