from app.registry.loader import get_document_type, list_document_types, load_registry


def test_registry_loads_core_types():
    registry = load_registry()
    assert "first_aid_certificate" in registry
    assert "wwcc" in registry
    assert "ndis_worker_screening" in registry
    assert "first_aid_certificate" in list_document_types()


def test_first_aid_required_fields():
    spec = get_document_type("first_aid_certificate")
    assert spec is not None
    assert spec.fields["full_name"].required is True
    assert spec.fields["unit_codes"].pattern is not None
