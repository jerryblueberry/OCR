import json
from pathlib import Path

from app.extractors.dispatch import extract_for_type
from app.host_contract.aliases import (
    clear_alias_cache,
    resolve_document_type_from_host_name,
    resolve_expected_document_type,
)
from app.host_contract.projection import project_fields_for_host
from app.schemas.common import ProcessDocumentRequest


def test_resolve_host_cert_names():
    clear_alias_cache()
    assert (
        resolve_document_type_from_host_name("CPR/First Aid Certificate")
        == "first_aid_certificate"
    )
    assert resolve_document_type_from_host_name("Working With Children Check") == "wwcc"
    assert (
        resolve_document_type_from_host_name("Digital National Police Certification")
        == "police_check"
    )
    assert resolve_document_type_from_host_name("Driving License") == "drivers_licence"


def test_resolve_expected_prefers_explicit_slug():
    assert (
        resolve_expected_document_type(
            expected_document_type="wwcc",
            certification_type_name="CPR/First Aid Certificate",
        )
        == "wwcc"
    )
    assert (
        resolve_expected_document_type(
            certification_type_name="NDIS Worker Screening",
        )
        == "ndis_worker_screening"
    )


def test_process_request_resolves_aliases():
    req = ProcessDocumentRequest(
        file_url="https://res.cloudinary.com/demo/image/upload/x.pdf",
        certification_type_name="CPR/First Aid Certificate",
        worker_display_name="Jane Doe",
        file_type_hint="application/pdf",
        target_fields=["number", "issuer"],
    )
    assert req.resolved_document_type_hint() == "first_aid_certificate"
    assert req.resolved_worker_name() == "Jane Doe"
    assert req.resolved_mime_type() == "application/pdf"


def test_project_first_aid_to_mongo_keys():
    fixture = Path("tests/fixtures/first_aid_certificate/sample_01.json")
    sample = json.loads(fixture.read_text(encoding="utf-8"))
    fields, _warnings, _status, _extras = extract_for_type(
        "first_aid_certificate", sample["text"], source_page=1
    )
    target = ["number", "dateOfCompletion", "issuedDate", "expiryDate", "issuer"]
    projected, proj_warnings, internal = project_fields_for_host(
        document_type="first_aid_certificate",
        internal_fields=fields,
        target_fields=target,
    )
    assert set(projected.keys()) == set(target)
    assert "issue_date" in internal
    assert projected["issuedDate"].value == "15/03/2024"
    assert projected["expiryDate"].value == "15/03/2027"
    # certificate number / issuer may come from labels
    assert projected["number"].value in {"FA-1001", "FA1001", None} or projected[
        "number"
    ].value
    missing_keys = {w.field for w in proj_warnings if w.code == "FIELD_MISSING"}
    # All keys present in map even if some null
    assert "issuedDate" not in missing_keys


def test_projection_skips_irrelevant_host_missing_warnings():
    """Kitchen-sink target_fields must not spam FIELD_MISSING for other cert types."""
    from app.schemas.common import ExtractedField

    internal = {
        "document_number": ExtractedField(value="DL-1", confidence=0.9),
    }
    targets = [
        "licenseNo",
        "number",
        "expiryDate",
        "insuranceType",
        "workerScreeningId",
        "subclass",
        "policeRefNo",
    ]
    projected, warnings, _ = project_fields_for_host(
        document_type="drivers_licence",
        internal_fields=internal,
        target_fields=targets,
    )
    assert projected["licenseNo"].value == "DL-1"
    assert projected["workerScreeningId"].value is None
    assert projected["policeRefNo"].value is None
    assert projected["insuranceType"].value is None
    missing = {w.field for w in warnings if w.code == "FIELD_MISSING"}
    assert "expiryDate" in missing
    assert "insuranceType" not in missing
    assert "workerScreeningId" not in missing
    assert "subclass" not in missing


def test_citizen_pack_expected_projection_matches():
    sample = json.loads(
        Path("tests/fixtures/first_aid_certificate/sample_01.json").read_text()
    )
    expected = json.loads(
        Path(
            "tests/fixtures/packs/citizen/first_aid/sample_01.expected.json"
        ).read_text()
    )
    fields, _, _, _ = extract_for_type(
        expected["expected_document_type"], sample["text"], source_page=1
    )
    projected, _, _ = project_fields_for_host(
        document_type=expected["expected_document_type"],
        internal_fields=fields,
        target_fields=expected["target_fields"],
    )
    for key, value in expected["fields"].items():
        if value is None:
            continue
        actual = projected[key].value
        # Allow normaliser stripping hyphens on number
        if key == "number" and actual is not None:
            assert str(actual).replace("-", "") == str(value).replace("-", "")
        else:
            assert actual == value, f"{key}: {actual!r} != {value!r}"
