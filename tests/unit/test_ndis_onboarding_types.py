import json
from pathlib import Path

from app.classifiers.rules_classifier import classify_document
from app.extractors.dispatch import extract_for_type
from app.registry.loader import list_document_types

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"

EXPECTED_TYPES = {
    "first_aid_certificate",
    "wwcc",
    "ndis_worker_screening",
    "ndis_orientation_certificate",
    "police_check",
    "drivers_licence",
    "qualification_certificate",
    "visa_grant",
    "insurance_policy",
    "cv",
}


def test_registry_covers_ndis_onboarding_set():
    assert EXPECTED_TYPES.issubset(set(list_document_types()))


def test_all_fixture_types_classify_and_extract():
    for type_dir in sorted(FIXTURES.iterdir()):
        if not type_dir.is_dir():
            continue
        for sample in sorted(
            p for p in type_dir.glob("sample_*.json") if ".expected." not in p.name
        ):
            expected_path = sample.with_name(sample.stem + ".expected.json")
            if not expected_path.exists():
                continue
            sample_data = json.loads(sample.read_text())
            expected = json.loads(expected_path.read_text())
            classification = classify_document(
                sample_data["text"], sample_data.get("hinted_document_type")
            )
            assert classification["document_type"] == expected["document_type"], sample.name
            fields, _warnings, status, _extras = extract_for_type(
                expected["document_type"], sample_data["text"], source_page=1
            )
            assert status in {"completed", "needs_review"}
            for key, value in expected["fields"].items():
                assert key in fields
                assert fields[key].value == value, f"{type_dir.name}/{sample.name}.{key}"
            if type_dir.name == "cv":
                assert isinstance(
                    fields.get("work_experience") and fields["work_experience"].value,
                    list,
                )
                assert len(fields["work_experience"].value) >= expected.get(
                    "work_experience_min", 1
                )
