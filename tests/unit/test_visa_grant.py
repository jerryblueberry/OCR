import json
from pathlib import Path

from app.classifiers.rules_classifier import classify_document
from app.extractors.dispatch import extract_for_type
from app.registry.loader import clear_registry_cache, get_document_type

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "visa_grant"


def test_registry_visa_grant_fields():
    clear_registry_cache()
    spec = get_document_type("visa_grant")
    assert spec is not None
    assert spec.fields["visa_grant_number"].required is True
    assert spec.fields["visa_subclass"].required is True
    assert spec.fields["document_number"].required is False


def test_visa_grant_fixture_extracts_essential_fields():
    clear_registry_cache()
    sample = json.loads((FIXTURES / "sample_01.json").read_text())
    expected = json.loads((FIXTURES / "sample_01.expected.json").read_text())
    classification = classify_document(
        sample["text"], sample.get("hinted_document_type")
    )
    assert classification["document_type"] == "visa_grant"
    fields, _warnings, status, _extras = extract_for_type(
        "visa_grant", sample["text"], source_page=1
    )
    assert status == "completed"
    for key, value in expected["fields"].items():
        assert fields[key].value == value, f"{key}: {fields[key].value!r} != {value!r}"
    assert fields["document_number"].derived is True
    assert fields["visa_subclass"].value == "Student (subclass 500)"
    assert not str(fields["visa_subclass"].value).lower().startswith("your")
