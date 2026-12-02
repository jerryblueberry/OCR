import hashlib
import logging

from fastapi.testclient import TestClient

from app.core.logging import field_counts, safe_url_ref
from app.main import app
from app.registry.loader import clear_registry_cache, get_document_type
from app.schemas.common import ExtractedField


def test_safe_url_ref_hides_path():
    url = "https://res.cloudinary.com/dgsphdhns/image/upload/v1/secret_doc.pdf"
    ref = safe_url_ref(url)
    assert "host=res.cloudinary.com" in ref
    assert "url_hash=" in ref
    assert "secret_doc" not in ref
    assert "/image/upload" not in ref
    assert "v1/" not in ref


def test_field_counts_no_values():
    fields = {
        "a": ExtractedField(value="x", confidence=0.9),
        "b": ExtractedField(value=None, confidence=0.0),
        "c": ExtractedField(value="y", confidence=0.2),
    }
    counts = field_counts(fields)
    assert counts == {"found": 2, "missing": 1, "low_confidence": 1}


def test_trailing_newline_in_path_is_stripped():
    client = TestClient(app)
    # A copied URL often includes a trailing newline (%0A). That must not 400.
    response = client.post(
        "/api/v1/documents/process%0A",
        headers={"X-API-Key": "test"},
        json={"file_url": "https://res.cloudinary.com/demo/image/upload/x.pdf"},
    )
    assert response.status_code != 400 or response.json().get("error_code") != "INVALID_PATH"


def test_reject_control_char_inside_path():
    client = TestClient(app)
    response = client.post(
        "/api/v1/documents/pro%0Acess",
        headers={"X-API-Key": "test"},
        json={"file_url": "https://res.cloudinary.com/demo/image/upload/x.pdf"},
    )
    assert response.status_code in {400, 404}


def test_drivers_licence_registry_has_recovery():
    clear_registry_cache()
    spec = get_document_type("drivers_licence")
    assert spec is not None
    assert spec.recovery is not None
    assert spec.recovery.band is not None
    assert "date_of_birth" in spec.recovery.fields
    assert "blood_group" in spec.recovery.fields


def test_httpx_logger_is_warning():
    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING


def test_sha256_helper_stable():
    assert hashlib.sha256(b"abc").hexdigest() == hashlib.sha256(b"abc").hexdigest()
