import json
from pathlib import Path

from app.extractors.dispatch import extract_for_type
from app.normalisers.dates import normalise_date
from app.registry.loader import clear_registry_cache, get_document_type

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ndis_orientation_certificate"


def test_month_day_year_dates():
    iso, warnings = normalise_date("January 21, 2024")
    assert iso == "21/01/2024"
    assert warnings == []


def test_registry_completion_date_required():
    clear_registry_cache()
    spec = get_document_type("ndis_orientation_certificate")
    assert spec is not None
    assert spec.fields["completion_date"].required is True
    assert spec.fields["full_name"].required is True


def test_orientation_fixtures():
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
        fields, _warnings, status, _extras = extract_for_type(
            "ndis_orientation_certificate", sample["text"], source_page=1
        )
        assert status == "completed", sample_path.name
        for key, value in expected["fields"].items():
            assert fields[key].value == value, f"{sample_path.name}.{key}"
