import json
from pathlib import Path

from app.extractors.dispatch import extract_for_type
from app.registry.loader import clear_registry_cache, get_document_type

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "police_check"


def test_registry_police_check_fields():
    clear_registry_cache()
    spec = get_document_type("police_check")
    assert spec is not None
    assert "afp_reference" in spec.fields
    assert "result_summary" in spec.fields
    assert "check_purpose" in spec.fields


def test_police_check_fixtures():
    clear_registry_cache()
    samples = sorted(
        p for p in FIXTURES.glob("sample_*.json") if ".expected." not in p.name
    )
    assert len(samples) >= 2
    for sample_path in samples:
        sample = json.loads(sample_path.read_text())
        expected = json.loads(
            sample_path.with_name(sample_path.stem + ".expected.json").read_text()
        )
        fields, warnings, status, _extras = extract_for_type(
            "police_check", sample["text"], source_page=1
        )
        assert status == "completed", sample_path.name
        for key, value in expected["fields"].items():
            assert fields[key].value == value, (
                f"{sample_path.name}.{key}: {fields[key].value!r} != {value!r}"
            )
        if expected["fields"].get("result_summary") == "disclosable_outcomes":
            assert any(w.code == "EXCLUDED_OR_ADVERSE_OUTCOME" for w in warnings)
