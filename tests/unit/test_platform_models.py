"""Unit tests for configurable extraction-model platform (v0.15)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from app.extractors.dispatch import extract_for_type
from app.platform.compiler import compile_definition, definition_from_yaml_spec
from app.platform.definitions import (
    ExtractionModelDefinition,
    FieldDefinition,
    FieldValidation,
)
from app.platform.field_validation import apply_declarative_validation
from app.platform.registry import (
    ModelNotFound,
    PublishedImmutable,
    create_draft,
    definition_sha256,
    list_yaml_builtins,
    resolve,
    resolve_yaml,
    update_draft,
)
from app.platform.runtime import run_model
from app.registry.loader import clear_registry_cache, get_document_type, list_document_types
from app.schemas.common import ExtractedField
from app.validators.common import BLOCKING_WARNING_CODES, decide_status


FIRST_AID_SAMPLE = """
STATEMENT OF ATTAINMENT
This is to certify that JANE CITIZEN has attained
Provide First Aid HLTAID011
Course Title Provide First Aid
Date of issue 15 March 2024
Registered Training Organisation Example RTO
RTO Code 12345
"""

DRIVERS_SAMPLE = """
AUSTRALIAN DRIVER LICENCE
WESTERN AUSTRALIA
Licence No 1234567
Class C
Name JANE CITIZEN
Date of Birth 01/01/1990
Expiry 01/01/2030
Address 1 Example Street Perth WA 6000
"""


def _base_fields(**overrides) -> list[FieldDefinition]:
    fields = [
        FieldDefinition(
            key="full_name",
            type="person_name",
            required=True,
            aliases=["Name", "This is to certify that"],
        ),
        FieldDefinition(
            key="issue_date",
            type="date",
            required=True,
            aliases=["Date of issue", "Issue date"],
            normaliser="date_au",
        ),
        FieldDefinition(
            key="unit_codes",
            type="code_list",
            required=False,
            aliases=["Unit", "HLTAID"],
            pattern=r"HLTAID\d{3}",
        ),
    ]
    for key, value in overrides.items():
        if isinstance(value, FieldDefinition):
            fields.append(value)
    return fields


def test_yaml_variants_compile_into_platform_models():
    clear_registry_cache()
    spec = get_document_type("drivers_licence")
    assert spec is not None
    assert spec.country_profile == "AU"
    assert any(v.id == "kenya_dl" and v.country_profile == "KE" for v in spec.variants)
    definition = definition_from_yaml_spec(spec)
    assert any(v.id == "kenya_dl" for v in definition.variants)
    compiled = compile_definition(definition)
    assert any(v.id == "kenya_dl" for v in compiled.variants)
    assert compiled.country_profile == "AU"


def test_definition_rejects_invalid_field_type():
    with pytest.raises(ValidationError):
        FieldDefinition(key="x", type="magic_blob")  # type: ignore[arg-type]


def test_definition_rejects_duplicate_keys():
    with pytest.raises(ValidationError):
        ExtractionModelDefinition(
            key="dup_model",
            name="Dup",
            document_type="generic",
            fields=[
                FieldDefinition(key="full_name", type="person_name"),
                FieldDefinition(key="full_name", type="string"),
            ],
        )


def test_definition_rejects_missing_key_and_bad_regex():
    with pytest.raises(ValidationError):
        FieldDefinition(key="Bad-Key", type="string")
    with pytest.raises(ValidationError):
        FieldDefinition(
            key="code",
            type="string",
            validation=FieldValidation(regex="[unterminated"),
        )


def test_definition_rejects_unknown_validators():
    with pytest.raises(ValidationError):
        ExtractionModelDefinition(
            key="bad_validators",
            name="Bad",
            document_type="generic",
            fields=[FieldDefinition(key="full_name", type="person_name")],
            document_validators=["not_a_real_validator"],
        )


def test_compiler_maps_types_to_field_spec():
    definition = ExtractionModelDefinition(
        key="demo",
        name="Demo",
        document_type="generic",
        fields=[
            FieldDefinition(
                key="licence_number",
                type="identifier",
                aliases=["Licence No"],
                anchor_direction="right",
            ),
            FieldDefinition(key="state", type="region", aliases=["State"]),
            FieldDefinition(key="issue_date", type="date", aliases=["Issued"]),
            FieldDefinition(key="units", type="code_list", aliases=["Units"]),
        ],
    )
    spec = compile_definition(definition)
    assert spec.fields["licence_number"].normaliser == "document_number"
    assert spec.fields["licence_number"].anchor is not None
    assert spec.fields["licence_number"].anchor.direction == "right"
    assert spec.fields["state"].type == "state_or_territory"
    assert spec.fields["issue_date"].normaliser == "date_au"
    assert spec.fields["units"].type == "list_unit_code"


def test_every_yaml_loads_as_builtin_published_v1():
    builtins = {m.key: m for m in list_yaml_builtins()}
    for key in list_document_types():
        assert key in builtins
        item = builtins[key]
        assert item.version == 1
        assert item.status == "published"
        assert item.source == "yaml"
        assert item.definition_sha256
        resolved = resolve_yaml(key)
        assert resolved is not None
        assert resolved.version == 1


@pytest.mark.asyncio
async def test_resolve_yaml_and_missing_model():
    db = AsyncMock()
    db.scalar = AsyncMock(return_value=None)

    with pytest.raises(ModelNotFound):
        await resolve(db, "does_not_exist_xyz")

    resolved = await resolve(db, "first_aid_certificate")
    assert resolved.source == "yaml"
    assert resolved.version == 1

    with pytest.raises(ModelNotFound):
        await resolve(db, "first_aid_certificate", version=99)


@pytest.mark.asyncio
async def test_published_immutable_and_draft_increments(monkeypatch):
    from app.models.extraction_model import (
        ExtractionModel,
        ModelVersion,
        ModelVersionStatus,
    )
    import uuid

    model_id = uuid.uuid4()
    definition = ExtractionModelDefinition(
        key="forklift_licence",
        name="Forklift Licence",
        document_type="generic",
        fields=_base_fields(),
    )
    published = ModelVersion(
        id=uuid.uuid4(),
        model_id=model_id,
        version=1,
        status=ModelVersionStatus.PUBLISHED,
        definition=definition.model_dump(mode="json"),
        definition_sha256=definition_sha256(definition),
    )
    model = ExtractionModel(
        id=model_id,
        workspace_id="default",
        key="forklift_licence",
        name="Forklift Licence",
        description="",
        versions=[published],
    )

    db = AsyncMock()
    db.scalar = AsyncMock(return_value=model)
    db.add = MagicMock()
    db.flush = AsyncMock()

    with pytest.raises(PublishedImmutable):
        await update_draft(db, "forklift_licence", 1, definition)

    # create_draft should allocate version 2
    created: list[ModelVersion] = []

    def _add(obj):
        created.append(obj)

    db.add = _add
    draft = await create_draft(db, "forklift_licence")
    assert draft.version == 2
    assert draft.status == ModelVersionStatus.DRAFT


def test_schema_driven_custom_model_extracts_new_field():
    definition = ExtractionModelDefinition(
        key="first_aid_studio",
        name="First Aid Studio",
        document_type="generic",
        fields=_base_fields(
            course_title=FieldDefinition(
                key="course_title",
                type="string",
                aliases=["Course Title", "Provide First Aid"],
                required=False,
            )
        ),
        strategies=["label_anchored", "spatial", "candidate_ranking", "discovery"],
        document_validators=["expiry_after_issue"],
    )
    fields, warnings, status, extras = run_model(
        definition, FIRST_AID_SAMPLE, source_page=1
    )
    assert "course_title" in fields
    assert fields["full_name"].value is not None
    assert "Jane" in str(fields["full_name"].value)
    # Brand-new field filled by aliases only (no specialised extractor).
    assert fields["course_title"].value is not None
    assert extras.get("field_candidates") is not None


def test_custom_field_on_specialised_type_keeps_specialised_values():
    definition = ExtractionModelDefinition(
        key="drivers_licence_custom",
        name="Drivers Licence Custom",
        document_type="drivers_licence",
        fields=[
            FieldDefinition(
                key="full_name",
                type="person_name",
                required=True,
                aliases=["Name"],
            ),
            FieldDefinition(
                key="licence_number",
                type="identifier",
                aliases=["Licence No", "Licence Number"],
            ),
            FieldDefinition(
                key="course_title",
                type="string",
                aliases=["Course Title"],
                required=False,
            ),
            FieldDefinition(
                key="expiry_date",
                type="date",
                aliases=["Expiry"],
            ),
        ],
        strategies=[
            "specialised",
            "label_anchored",
            "spatial",
            "candidate_ranking",
            "discovery",
        ],
    )
    # Append a custom label so generic can find course_title.
    text = DRIVERS_SAMPLE + "\nCourse Title Heavy Vehicle Induction\n"
    fields, warnings, status, extras = run_model(definition, text, source_page=1)
    assert extras.get("used_specialised") is True
    # Specialised drivers licence values preserved / present.
    assert fields["full_name"].value is not None
    # Custom field from generic pass.
    assert "course_title" in fields
    assert fields["course_title"].value is not None
    assert "Heavy" in str(fields["course_title"].value)


def test_declarative_validation_nulls_invalid_and_blocks_complete():
    definition = ExtractionModelDefinition(
        key="enum_demo",
        name="Enum Demo",
        document_type="generic",
        fields=[
            FieldDefinition(
                key="state",
                type="region",
                required=True,
                aliases=["State"],
                validation=FieldValidation(enum=["WA", "NSW", "VIC"]),
            )
        ],
        confidence_threshold=0.8,
    )
    fields = {
        "state": ExtractedField(value="QLD", confidence=0.9, source_page=1),
    }
    out, warnings = apply_declarative_validation(definition, fields)
    assert out["state"].value is None
    assert any(w.code == "FIELD_INVALID" for w in warnings)
    assert "FIELD_INVALID" in BLOCKING_WARNING_CODES
    status = decide_status(
        out, warnings, required_keys=["state"], confidence_threshold=0.8
    )
    assert status == "needs_review"


def test_extract_for_type_still_works_after_refactor():
    fields, warnings, status, extras = extract_for_type(
        "first_aid_certificate", FIRST_AID_SAMPLE, 1
    )
    assert fields["full_name"].value is not None
    assert status in {"completed", "needs_review"}


def test_yaml_adapter_roundtrip_compiles():
    spec = get_document_type("wwcc")
    assert spec is not None
    definition = definition_from_yaml_spec(spec)
    compiled = compile_definition(definition)
    assert compiled.document_type == "wwcc"
    assert "full_name" in compiled.fields or len(compiled.fields) > 0
