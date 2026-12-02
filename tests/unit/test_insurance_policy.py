import json
from pathlib import Path

from app.classifiers.rules_classifier import classify_document
from app.extractors.dispatch import extract_for_type
from app.registry.loader import clear_registry_cache, get_document_type

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "insurance_policy"


def test_registry_insurance_policy():
    clear_registry_cache()
    spec = get_document_type("insurance_policy")
    assert spec is not None
    assert spec.fields["policy_number"].required is True
    assert spec.fields["cover_type"].required is True
    assert spec.fields["expiry_date"].required is True


def test_rac_motor_policy_fixture():
    clear_registry_cache()
    sample = json.loads((FIXTURES / "sample_01.json").read_text())
    expected = json.loads((FIXTURES / "sample_01.expected.json").read_text())
    classification = classify_document(
        sample["text"], sample.get("hinted_document_type")
    )
    assert classification["document_type"] == "insurance_policy"
    fields, _warnings, status, _extras = extract_for_type(
        "insurance_policy", sample["text"], source_page=1
    )
    assert status == "completed"
    for key, value in expected["fields"].items():
        assert fields[key].value == value, f"{key}: {fields[key].value!r} != {value!r}"
    assert fields["document_number"].derived is True
