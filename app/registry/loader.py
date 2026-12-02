"""Load document-type definitions from YAML registry files."""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

REGISTRY_DIR = Path(__file__).resolve().parent


class RecoveryStrategy(BaseModel):
    name: str
    relative_box: list[float] | None = None
    psm: int | None = None
    whitelist: str | None = None
    preprocess: list[str] = Field(default_factory=list)
    pattern: str | None = None
    contains: list[str] = Field(default_factory=list)


class FieldRecoverySpec(BaseModel):
    strategies: list[RecoveryStrategy] = Field(default_factory=list)
    max_attempts: int | None = None


class BandRecoverySpec(BaseModel):
    box: list[float] = Field(default_factory=lambda: [0.30, 0.45, 1.0, 0.75])
    dpi: int = 500


class RecoverySpec(BaseModel):
    triggers: list[str] = Field(default_factory=list)
    band: BandRecoverySpec | None = None
    fields: dict[str, FieldRecoverySpec] = Field(default_factory=dict)


class FieldAnchor(BaseModel):
    """Declarative spatial/text anchor for a field."""

    label: str | None = None
    labels: list[str] = Field(default_factory=list)
    direction: Literal["right", "below", "same_row"] = "right"

    def all_labels(self) -> list[str]:
        out: list[str] = []
        if self.label:
            out.append(self.label)
        out.extend(self.labels)
        return out


class FieldSpec(BaseModel):
    type: str
    required: bool = False
    labels: list[str] = Field(default_factory=list)
    pattern: str | None = None
    derive: str | None = None
    recovery: list[RecoveryStrategy] | FieldRecoverySpec | None = None
    # Phase 2 declarative extensions
    anchor: FieldAnchor | None = None
    normaliser: str | None = None
    validators: list[str] = Field(default_factory=list)
    fallbacks: list[str] = Field(default_factory=list)


class VariantFieldOverride(BaseModel):
    labels: list[str] | None = None
    pattern: str | None = None
    anchor: FieldAnchor | None = None
    normaliser: str | None = None
    validators: list[str] | None = None
    required: bool | None = None


class IssuerVariant(BaseModel):
    id: str
    display_name: str | None = None
    fingerprints: list[str] = Field(default_factory=list)
    fields: dict[str, VariantFieldOverride] = Field(default_factory=dict)
    validators: list[str] | None = None
    keywords: dict[str, int] = Field(default_factory=dict)
    country_profile: str | None = None


class DocumentTypeSpec(BaseModel):
    document_type: str
    display_name: str
    title_phrases: list[str] = Field(default_factory=list)
    keywords: dict[str, int] = Field(default_factory=dict)
    fields: dict[str, FieldSpec] = Field(default_factory=dict)
    validators: list[str] = Field(default_factory=list)
    confidence_threshold: float = 0.80
    recovery: RecoverySpec | None = None
    variants: list[IssuerVariant] = Field(default_factory=list)
    country_profile: str | None = None


@lru_cache(maxsize=1)
def load_registry() -> dict[str, DocumentTypeSpec]:
    specs: dict[str, DocumentTypeSpec] = {}
    for path in sorted(REGISTRY_DIR.glob("*.yaml")):
        # Skip non-document registries (e.g. document_aliases.yaml).
        if path.name.startswith("document_aliases"):
            continue
        data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict) or "document_type" not in data:
            continue
        spec = DocumentTypeSpec.model_validate(data)
        specs[spec.document_type] = spec
    return specs


def get_document_type(document_type: str) -> DocumentTypeSpec | None:
    return load_registry().get(document_type)


def list_document_types() -> list[str]:
    return sorted(load_registry().keys())


def clear_registry_cache() -> None:
    load_registry.cache_clear()


def match_variant(spec: DocumentTypeSpec, text: str) -> IssuerVariant | None:
    """Pick the best issuer variant by fingerprint phrase hits."""
    if not spec.variants:
        return None
    lower = text.lower()
    best: IssuerVariant | None = None
    best_score = 0
    for variant in spec.variants:
        score = 0
        for phrase in variant.fingerprints:
            if phrase.lower() in lower:
                score += 2 + len(phrase.split())
        for phrase, weight in variant.keywords.items():
            if phrase.lower() in lower:
                score += int(weight)
        if score > best_score:
            best_score = score
            best = variant
    return best if best_score > 0 else None


def apply_variant(
    spec: DocumentTypeSpec,
    variant: IssuerVariant | None,
) -> DocumentTypeSpec:
    """Return a deep-copied spec with variant field/validator overrides merged."""
    if variant is None:
        return spec
    data = spec.model_dump()
    merged_fields = deepcopy(data["fields"])
    for key, override in variant.fields.items():
        base = merged_fields.setdefault(
            key,
            {
                "type": "string",
                "required": False,
                "labels": [],
                "pattern": None,
                "derive": None,
                "recovery": None,
                "anchor": None,
                "normaliser": None,
                "validators": [],
                "fallbacks": [],
            },
        )
        ov = override.model_dump(exclude_none=True)
        if "labels" in ov and ov["labels"] is not None:
            # Prefer variant labels, keep base as fallbacks.
            base_labels = list(base.get("labels") or [])
            base["fallbacks"] = list(
                dict.fromkeys(list(base.get("fallbacks") or []) + base_labels)
            )
            base["labels"] = ov["labels"]
        for attr in ("pattern", "anchor", "normaliser", "required", "validators"):
            if attr in ov and ov[attr] is not None:
                base[attr] = ov[attr]
        merged_fields[key] = base
    data["fields"] = merged_fields
    if variant.validators is not None:
        data["validators"] = list(
            dict.fromkeys(list(data.get("validators") or []) + variant.validators)
        )
    return DocumentTypeSpec.model_validate(data)
