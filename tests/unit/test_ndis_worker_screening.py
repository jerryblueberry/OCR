import json
from pathlib import Path

from app.extractors.dispatch import extract_for_type
from app.registry.loader import clear_registry_cache, get_document_type

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ndis_worker_screening"


def test_registry_has_application_and_screening_fields():
    clear_registry_cache()
    spec = get_document_type("ndis_worker_screening")
    assert spec is not None
    assert "worker_screening_id" in spec.fields
    assert "document_number" in spec.fields
    assert "application_number" in spec.fields
    assert "eligible_to_work" in spec.fields
    assert spec.fields["worker_screening_id"].required is True
    assert spec.fields["document_number"].required is False
    assert spec.fields["expiry_date"].required is True


def test_all_ndis_worker_screening_fixtures():
    clear_registry_cache()
    samples = sorted(
        p for p in FIXTURES.glob("sample_*.json") if ".expected." not in p.name
    )
    assert len(samples) >= 3
    for sample_path in samples:
        expected_path = sample_path.with_name(sample_path.stem + ".expected.json")
        assert expected_path.exists(), sample_path.name
        sample = json.loads(sample_path.read_text())
        expected = json.loads(expected_path.read_text())
        fields, warnings, status, _extras = extract_for_type(
            "ndis_worker_screening", sample["text"], source_page=1
        )
        assert status in {"completed", "needs_review"}
        for key, value in expected["fields"].items():
            assert key in fields, f"{sample_path.name} missing {key}"
            assert fields[key].value == value, (
                f"{sample_path.name}.{key}: got {fields[key].value!r} want {value!r}"
            )
        codes = {w.code for w in warnings}
        if expected["fields"].get("status_outcome") == "excluded":
            assert "EXCLUDED_OR_ADVERSE_OUTCOME" in codes


def test_screening_and_application_ids_are_distinct():
    text = (
        "NDIS Worker Screening Check Worker Screening ID 11112222 "
        "Application Number 33334444 Applicant Name TAYLOR SMITH "
        "Date of Birth 01 Jan 1992 Status Cleared Valid Until 01 Jan 2029 "
        "New South Wales"
    )
    fields, _warnings, status, _extras = extract_for_type(
        "ndis_worker_screening", text, source_page=1
    )
    assert fields["worker_screening_id"].value == "11112222"
    assert fields["document_number"].value == "11112222"
    assert fields["document_number"].derived is True
    assert fields["application_number"].value == "33334444"
    assert fields["full_name"].value == "Taylor Smith"
    assert fields["expiry_date"].value == "01/01/2029"
    assert fields["status_outcome"].value == "cleared"
    assert status in {"completed", "needs_review"}
