from app.extractors.dispatch import extract_for_type
from app.extractors.local_gapfill import apply_local_gapfill, _grounded
from app.ocr.factory import get_ocr_engine, list_engines
from app.registry.loader import clear_registry_cache, get_document_type, list_document_types


def test_ocr_factory_lists_local_engines_only():
    engines = list_engines()
    assert "tesseract" in engines
    assert "tesseract_sparse" in engines
    assert "rapidocr" in engines
    engine = get_ocr_engine("tesseract")
    assert engine is not None


def test_new_document_types_registered():
    clear_registry_cache()
    types = set(list_document_types())
    for key in (
        "passport",
        "vevo",
        "vaccination",
        "liability_insurance",
        "vehicle_registration",
        "training_certificate",
    ):
        assert key in types


def test_grounding_rejects_ungrounded_values():
    assert _grounded("Jane Doe", "name jane doe passport")
    assert not _grounded("Totally Fake Person", "name jane doe passport")


def test_local_gapfill_fills_missing_passport_number():
    clear_registry_cache()
    spec = get_document_type("passport")
    assert spec is not None
    text = (
        "AUSTRALIAN PASSPORT Surname SMITH Given names JANE "
        "Passport No NZ998877 Date of expiry 01 JAN 2030"
    )
    fields, _, _, _ = extract_for_type("passport", text, source_page=1)
    # Either primary extract or gap-fill should populate required number/name.
    assert fields.get("passport_number") and fields["passport_number"].value
    assert fields.get("full_name") and fields["full_name"].value


def test_apply_local_gapfill_direct():
    clear_registry_cache()
    spec = get_document_type("vehicle_registration")
    assert spec is not None
    from app.extractors.base import empty_fields

    fields = empty_fields(list(spec.fields.keys()), source_page=1)
    text = "Certificate of Registration Registration number ABC123 Expiry 01 JAN 2028"
    filled, warnings = apply_local_gapfill(
        spec=spec,
        fields=fields,
        text=text,
        source_page=1,
        only_required=True,
    )
    assert filled["vehicle_registration"].value
    assert filled["vehicle_registration"].source == "local_gapfill"
    assert any(w.code == "LOCAL_GAPFILL" for w in warnings)
