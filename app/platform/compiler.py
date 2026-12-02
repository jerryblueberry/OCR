"""Compile ExtractionModelDefinition → DocumentTypeSpec for the existing engine."""

from __future__ import annotations

from app.platform.definitions import (
    ExtractionModelDefinition,
    FieldDefinition,
    FieldType,
    VariantDefinition,
    VariantFieldOverrideDefinition,
)
from app.registry.loader import (
    DocumentTypeSpec,
    FieldAnchor,
    FieldSpec,
    IssuerVariant,
    VariantFieldOverride,
)

# Map platform field types onto registry FieldSpec.type / normaliser.
_TYPE_MAP: dict[FieldType, tuple[str, str | None]] = {
    "string": ("string", None),
    "person_name": ("person_name", "person_name"),
    "date": ("date", "date_au"),
    "identifier": ("string", "document_number"),
    "number": ("string", None),
    "region": ("state_or_territory", "state_or_territory"),
    "country": ("string", None),
    "email": ("email", None),
    "phone": ("phone", None),
    "address": ("string", None),
    "enum": ("string", None),
    "code_list": ("list_unit_code", None),
}

_NORMALISER_MAP = {
    "date_au": "date_au",
    "upper": "upper",
    "lower": "lower",
    "person_name": "person_name",
    "document_number": "document_number",
    "state": "state_or_territory",
}

_KNOWN_VALIDATORS = {
    "expiry_after_issue",
    "issue_not_future",
    "expiry_not_expired_soft",
    "not_expired",
    "dob_plausible",
    "first_aid_units",
}


def compile_definition(definition: ExtractionModelDefinition) -> DocumentTypeSpec:
    """Produce a DocumentTypeSpec the generic/specialised extractors understand."""
    fields: dict[str, FieldSpec] = {}
    for fdef in definition.fields:
        fields[fdef.key] = _compile_field(fdef)

    return DocumentTypeSpec(
        document_type=definition.document_type
        if definition.document_type != "generic"
        else definition.key,
        display_name=definition.name,
        title_phrases=list(definition.title_phrases),
        keywords=dict(definition.classification_keywords),
        fields=fields,
        validators=list(definition.document_validators),
        confidence_threshold=definition.confidence_threshold,
        variants=[_compile_variant(v) for v in definition.variants],
        country_profile=definition.country_profile,
    )


def _compile_field(fdef: FieldDefinition) -> FieldSpec:
    engine_type, default_norm = _TYPE_MAP[fdef.type]
    normaliser = default_norm
    if fdef.normaliser is not None:
        normaliser = _NORMALISER_MAP.get(fdef.normaliser, fdef.normaliser)

    labels = list(fdef.aliases)
    if fdef.label and fdef.label not in labels:
        labels.insert(0, fdef.label)

    anchor = None
    if fdef.anchor_direction is not None and labels:
        anchor = FieldAnchor(
            label=labels[0],
            labels=labels[1:],
            direction=fdef.anchor_direction,
        )

    return FieldSpec(
        type=engine_type,
        required=fdef.required,
        labels=labels,
        pattern=fdef.pattern,
        anchor=anchor,
        normaliser=normaliser,
        validators=[],
        fallbacks=[],
    )


def _compile_variant(variant: VariantDefinition) -> IssuerVariant:
    fields: dict[str, VariantFieldOverride] = {}
    for key, override in variant.fields.items():
        fields[key] = VariantFieldOverride(
            labels=override.labels,
            pattern=override.pattern,
            normaliser=_NORMALISER_MAP.get(override.normaliser, override.normaliser)
            if override.normaliser
            else None,
            required=override.required,
            validators=override.validators,
        )
    return IssuerVariant(
        id=variant.id,
        display_name=variant.display_name,
        fingerprints=list(variant.fingerprints),
        fields=fields,
        validators=variant.validators,
        keywords=dict(variant.keywords),
        country_profile=variant.country_profile,
    )


def definition_from_yaml_spec(spec: DocumentTypeSpec) -> ExtractionModelDefinition:
    """Adapter: existing YAML DocumentTypeSpec → platform definition (built-in v1)."""
    fields: list[FieldDefinition] = []
    for key, fspec in spec.fields.items():
        ftype = _reverse_type(fspec.type, fspec.normaliser)
        direction = None
        if fspec.anchor is not None:
            direction = fspec.anchor.direction
        aliases = list(fspec.labels)
        if fspec.anchor is not None:
            for lab in fspec.anchor.all_labels():
                if lab not in aliases:
                    aliases.append(lab)
        for fb in fspec.fallbacks:
            if fb not in aliases:
                aliases.append(fb)
        fields.append(
            FieldDefinition(
                key=key if _safe_key(key) else _slug_key(key),
                label=aliases[0] if aliases else key.replace("_", " ").title(),
                type=ftype,
                required=bool(fspec.required),
                aliases=aliases,
                pattern=fspec.pattern,
                anchor_direction=direction,
                normaliser=_reverse_normaliser(fspec.normaliser),
            )
        )
    variants = [_variant_from_yaml(v) for v in spec.variants]
    profile = spec.country_profile or _infer_country_profile(spec.document_type)
    return ExtractionModelDefinition(
        key=spec.document_type,
        name=spec.display_name or spec.document_type,
        description=f"Built-in YAML model for {spec.document_type}",
        document_type=spec.document_type,
        country_profile=profile,  # type: ignore[arg-type]
        classification_keywords=dict(spec.keywords),
        title_phrases=list(spec.title_phrases),
        fields=fields,
        variants=variants,
        confidence_threshold=spec.confidence_threshold,
        document_validators=[
            v for v in spec.validators if v in _KNOWN_VALIDATORS
        ],
    )


def _variant_from_yaml(variant: IssuerVariant) -> VariantDefinition:
    fields: dict[str, VariantFieldOverrideDefinition] = {}
    for key, override in variant.fields.items():
        fields[key] = VariantFieldOverrideDefinition(
            labels=override.labels,
            pattern=override.pattern,
            normaliser=_reverse_normaliser(override.normaliser),
            required=override.required,
            validators=override.validators,
        )
    return VariantDefinition(
        id=variant.id if _safe_key(variant.id) else _slug_key(variant.id),
        display_name=variant.display_name,
        fingerprints=list(variant.fingerprints),
        fields=fields,
        validators=variant.validators,
        keywords=dict(variant.keywords),
        country_profile=variant.country_profile,  # type: ignore[arg-type]
    )


def _infer_country_profile(document_type: str) -> str:
    # NDIS / AU compliance docs default to AU; DL stays AU with KE/UK variants.
    if document_type in {
        "ndis_worker_screening",
        "ndis_orientation_certificate",
        "wwcc",
        "police_check",
        "statutory_declaration",
        "insurance_policy",
        "liability_insurance",
        "vehicle_registration",
        "first_aid_certificate",
    }:
        return "AU"
    if document_type == "drivers_licence":
        return "AU"
    return "AU"


def _safe_key(key: str) -> bool:
    from app.platform.definitions import _KEY_RE

    return bool(_KEY_RE.match(key or ""))


def _slug_key(key: str) -> str:
    import re

    text = re.sub(r"[^a-z0-9_]+", "_", (key or "").lower()).strip("_") or "field"
    if text[0].isdigit():
        text = f"f_{text}"
    return text[:64]


def _reverse_type(engine_type: str, normaliser: str | None) -> FieldType:
    if engine_type == "person_name" or normaliser == "person_name":
        return "person_name"
    if engine_type == "date" or normaliser in {"date", "date_au"}:
        return "date"
    if engine_type == "state_or_territory" or normaliser == "state_or_territory":
        return "region"
    if engine_type == "list_unit_code":
        return "code_list"
    if engine_type == "email":
        return "email"
    if engine_type == "phone":
        return "phone"
    if normaliser == "document_number":
        return "identifier"
    return "string"


def _reverse_normaliser(normaliser: str | None):
    if normaliser in {"date", "date_au"}:
        return "date_au"
    if normaliser == "person_name":
        return "person_name"
    if normaliser == "document_number":
        return "document_number"
    if normaliser == "state_or_territory":
        return "state"
    if normaliser in {"upper", "lower"}:
        return normaliser  # type: ignore[return-value]
    return None
