"""Declarative extraction-model definitions (no arbitrary code)."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

FieldType = Literal[
    "string",
    "person_name",
    "date",
    "identifier",
    "number",
    "region",
    "country",
    "email",
    "phone",
    "address",
    "enum",
    "code_list",
]

Strategy = Literal[
    "specialised",
    "label_anchored",
    "spatial",
    "candidate_ranking",
    "discovery",
]

NormaliserName = Literal[
    "date_au",
    "upper",
    "lower",
    "person_name",
    "document_number",
    "state",
]

CountryProfile = Literal["AU", "NZ", "KE", "UK", "unknown"]

KNOWN_DOCUMENT_VALIDATORS = frozenset(
    {
        "expiry_after_issue",
        "issue_not_future",
        "expiry_not_expired_soft",
        "not_expired",
        "dob_plausible",
        "first_aid_units",
    }
)

_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_MAX_REGEX = 300


class FieldValidation(BaseModel):
    regex: str | None = None
    enum: list[str] | None = None
    min_length: int | None = Field(default=None, ge=0, le=2000)
    max_length: int | None = Field(default=None, ge=1, le=2000)
    date_not_future: bool = False
    date_after_field: str | None = None

    @field_validator("regex")
    @classmethod
    def _check_regex(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if len(value) > _MAX_REGEX:
            raise ValueError(f"regex longer than {_MAX_REGEX} characters")
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError(f"invalid regex: {exc}") from exc
        return value


class FieldDefinition(BaseModel):
    key: str
    label: str | None = None
    type: FieldType
    required: bool = False
    aliases: list[str] = Field(default_factory=list)
    pattern: str | None = None
    anchor_direction: Literal["right", "below", "same_row"] | None = None
    normaliser: NormaliserName | None = None
    validation: FieldValidation = Field(default_factory=FieldValidation)

    @field_validator("key")
    @classmethod
    def _check_key(cls, value: str) -> str:
        if not _KEY_RE.match(value or ""):
            raise ValueError(
                "field key must be snake_case starting with a letter "
                "(max 64 chars)"
            )
        return value

    @field_validator("pattern")
    @classmethod
    def _check_pattern(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if len(value) > _MAX_REGEX:
            raise ValueError(f"pattern longer than {_MAX_REGEX} characters")
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError(f"invalid pattern regex: {exc}") from exc
        return value

    @field_validator("aliases")
    @classmethod
    def _trim_aliases(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        for item in value or []:
            text = (item or "").strip()
            if text and text not in out:
                out.append(text)
        return out


class VariantFieldOverrideDefinition(BaseModel):
    labels: list[str] | None = None
    pattern: str | None = None
    normaliser: NormaliserName | None = None
    required: bool | None = None
    validators: list[str] | None = None

    @field_validator("pattern")
    @classmethod
    def _check_variant_pattern(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if len(value) > _MAX_REGEX:
            raise ValueError(f"pattern longer than {_MAX_REGEX} characters")
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError(f"invalid pattern regex: {exc}") from exc
        return value


class VariantDefinition(BaseModel):
    """Issuer / country variant (compiled onto DocumentTypeSpec.variants)."""

    id: str
    display_name: str | None = None
    fingerprints: list[str] = Field(default_factory=list)
    fields: dict[str, VariantFieldOverrideDefinition] = Field(default_factory=dict)
    validators: list[str] | None = None
    keywords: dict[str, int] = Field(default_factory=dict)
    country_profile: CountryProfile | None = None

    @field_validator("id")
    @classmethod
    def _check_variant_id(cls, value: str) -> str:
        if not _KEY_RE.match(value or ""):
            raise ValueError(
                "variant id must be snake_case starting with a letter "
                "(max 64 chars)"
            )
        return value


class ExtractionModelDefinition(BaseModel):
    key: str
    name: str
    description: str = ""
    document_type: str = Field(
        ...,
        description="Base engine type (YAML slug) or 'generic'",
    )
    country_profile: CountryProfile = "AU"
    classification_keywords: dict[str, int] = Field(default_factory=dict)
    title_phrases: list[str] = Field(default_factory=list)
    fields: list[FieldDefinition]
    variants: list[VariantDefinition] = Field(default_factory=list)
    strategies: list[Strategy] = Field(
        default_factory=lambda: [
            "specialised",
            "label_anchored",
            "spatial",
            "candidate_ranking",
        ]
    )
    confidence_threshold: float = Field(default=0.80, ge=0.3, le=0.99)
    document_validators: list[str] = Field(default_factory=list)

    @field_validator("key")
    @classmethod
    def _check_model_key(cls, value: str) -> str:
        if not _KEY_RE.match(value or ""):
            raise ValueError(
                "model key must be snake_case starting with a letter "
                "(max 64 chars)"
            )
        return value

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        text = (value or "").strip()
        if len(text) < 2:
            raise ValueError("name must be at least 2 characters")
        return text

    @field_validator("document_type")
    @classmethod
    def _check_document_type(cls, value: str) -> str:
        text = (value or "").strip()
        if not text:
            raise ValueError("document_type is required")
        return text

    @field_validator("document_validators")
    @classmethod
    def _check_validators(cls, value: list[str]) -> list[str]:
        unknown = [v for v in (value or []) if v not in KNOWN_DOCUMENT_VALIDATORS]
        if unknown:
            raise ValueError(
                f"unknown document validators: {unknown}; "
                f"allowed={sorted(KNOWN_DOCUMENT_VALIDATORS)}"
            )
        return list(dict.fromkeys(value or []))

    @field_validator("strategies")
    @classmethod
    def _dedupe_strategies(cls, value: list[Strategy]) -> list[Strategy]:
        return list(dict.fromkeys(value or []))

    @model_validator(mode="after")
    def _unique_fields(self) -> ExtractionModelDefinition:
        if not self.fields:
            raise ValueError("fields must not be empty")
        keys = [f.key for f in self.fields]
        dupes = sorted({k for k in keys if keys.count(k) > 1})
        if dupes:
            raise ValueError(f"duplicate field keys: {dupes}")
        # date_after_field must reference another field in the model
        field_keys = set(keys)
        for fdef in self.fields:
            after = fdef.validation.date_after_field
            if after and after not in field_keys:
                raise ValueError(
                    f"field {fdef.key}.validation.date_after_field "
                    f"references unknown field {after!r}"
                )
        return self
