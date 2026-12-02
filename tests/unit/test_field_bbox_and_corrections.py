from app.extractors.base import field
from app.schemas.common import (
    DocumentExtractionResponse,
    ExtractedField,
    FieldCorrectionValue,
    PatchDocumentFieldsRequest,
    ProcessDocumentRequest,
)
from app.services.corrections import apply_field_corrections, resolve_patch_field_key


def test_extracted_field_bbox_round_trip():
    f = field(
        "Jane Doe",
        raw_text="Jane Doe",
        confidence=0.9,
        source_page=1,
        bbox=[0.1, 0.2, 0.4, 0.25],
        source="ocr",
    )
    dumped = f.model_dump()
    assert dumped["bbox"] == [0.1, 0.2, 0.4, 0.25]
    assert dumped["source"] == "ocr"
    again = ExtractedField.model_validate(dumped)
    assert again.bbox == [0.1, 0.2, 0.4, 0.25]


def test_apply_field_corrections_records_history():
    response = DocumentExtractionResponse(
        document_id="11111111-1111-1111-1111-111111111111",
        document_type="wwcc",
        extraction_status="needs_review",
        fields={
            "full_name": ExtractedField(value="Jon Doe", confidence=0.7),
        },
    )
    patch = PatchDocumentFieldsRequest(
        fields={"full_name": FieldCorrectionValue(value="John Doe")},
        reviewer_id="reviewer-1",
    )
    updated = apply_field_corrections(response, patch)
    assert updated.fields["full_name"].value == "John Doe"
    assert updated.fields["full_name"].confidence == 1.0
    assert updated.fields["full_name"].source == "human_correction"
    assert updated.extraction_status == "completed"
    assert len(updated.corrections) == 1
    assert updated.corrections[0].old_value == "Jon Doe"
    assert updated.corrections[0].new_value == "John Doe"
    assert updated.corrections[0].reviewer_id == "reviewer-1"


def test_patch_camelcase_host_keys_after_host_mode_process():
    response = DocumentExtractionResponse(
        document_id="22222222-2222-2222-2222-222222222222",
        document_type="wwcc",
        extraction_status="needs_review",
        host_field_mode=True,
        fields={
            "number": ExtractedField(value="WWC123", confidence=0.8),
            "expiryDate": ExtractedField(value="01/01/2025", confidence=0.7),
        },
        extras={
            "target_fields": ["number", "expiryDate"],
            "fields_internal": {
                "document_number": {"value": "WWC123", "confidence": 0.8},
                "expiry_date": {"value": "01/01/2025", "confidence": 0.7},
            },
        },
    )
    patch = PatchDocumentFieldsRequest(
        fields={"expiryDate": FieldCorrectionValue(value="31/12/2027")},
        reviewer_id="admin-1",
    )
    updated = apply_field_corrections(response, patch)
    assert "expiryDate" in updated.fields
    assert updated.fields["expiryDate"].value == "31/12/2027"
    assert updated.fields["expiryDate"].source == "human_correction"
    assert updated.corrections[0].field == "expiryDate"


def test_patch_snake_alias_maps_to_host_camelcase():
    response = DocumentExtractionResponse(
        document_id="33333333-3333-3333-3333-333333333333",
        document_type="wwcc",
        extraction_status="needs_review",
        host_field_mode=True,
        fields={
            "number": ExtractedField(value="WWC123", confidence=0.8),
            "expiryDate": ExtractedField(value="01/01/2025", confidence=0.7),
        },
        extras={"target_fields": ["number", "expiryDate"]},
    )
    assert resolve_patch_field_key(response, "expiry_date") == "expiryDate"
    updated = apply_field_corrections(
        response,
        PatchDocumentFieldsRequest(
            fields={"expiry_date": FieldCorrectionValue(value="15/06/2028")}
        ),
    )
    assert updated.fields["expiryDate"].value == "15/06/2028"
    assert "expiry_date" not in updated.fields


def test_process_request_caller_fields_do_not_affect_worker_name():
    req = ProcessDocumentRequest(
        file_url="https://res.cloudinary.com/demo/image/upload/x.pdf",
        worker_id="target-worker-mongo-id",
        worker_display_name="Target Worker",
        worker_registered_name="Target Worker",
        caller_role="admin",
        caller_user_id="admin-user-mongo-id",
    )
    assert req.resolved_worker_name() == "Target Worker"
    assert req.worker_id == "target-worker-mongo-id"
    assert req.caller_user_id == "admin-user-mongo-id"
    assert req.caller_role == "admin"


def test_resolved_worker_name_prefers_display_over_registered():
    req = ProcessDocumentRequest(
        file_url="https://res.cloudinary.com/demo/image/upload/x.pdf",
        worker_display_name="Display Name",
        worker_registered_name="Registered Name",
        caller_user_id="should-never-be-used-for-match",
    )
    assert req.resolved_worker_name() == "Display Name"
    req2 = ProcessDocumentRequest(
        file_url="https://res.cloudinary.com/demo/image/upload/x.pdf",
        worker_registered_name="Registered Only",
    )
    assert req2.resolved_worker_name() == "Registered Only"


def test_worker_process_request_name_match_strips_honorifics():
    """Worker self-serve /process uses the same honorific-aware matcher as admin."""
    from app.compliance.engine import fuzzy_name_match_score
    from app.normalisers.names import normalise_person_name

    req = ProcessDocumentRequest(
        file_url="https://res.cloudinary.com/demo/image/upload/x.pdf",
        worker_id="worker-mongo-id",
        worker_display_name="Sajan Koirala",
        use_llm=False,
    )
    registered = normalise_person_name(req.resolved_worker_name())
    assert fuzzy_name_match_score("Mr Sajan Koirala", registered) >= 0.55
    assert fuzzy_name_match_score("Mrs November TwentyThree", registered) == 0.0


def test_prefer_classified_when_host_hint_is_clearly_wrong():
    from app.services.document_processor import _prefer_classified_over_hint

    assert (
        _prefer_classified_over_hint(
            hinted_document_type="training_certificate",
            classified_type="drivers_licence",
            classification={
                "confidence": 0.85,
                "top_candidate_types": [
                    {"document_type": "drivers_licence", "confidence": 0.85},
                    {"document_type": "training_certificate", "confidence": 0.60},
                ],
            },
        )
        is True
    )
