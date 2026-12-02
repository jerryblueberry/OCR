"""API tests for /api/v1/models (DB dependency overridden / registry mocked)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.models.extraction_model import ModelVersionStatus
from app.platform.definitions import ExtractionModelDefinition, FieldDefinition
from app.platform.registry import (
    ModelNotFound,
    PublishedImmutable,
    definition_sha256,
)


def _definition(**kwargs) -> ExtractionModelDefinition:
    base = dict(
        key="forklift_licence",
        name="Forklift Licence AU",
        description="Demo forklift card",
        document_type="generic",
        fields=[
            FieldDefinition(
                key="full_name",
                type="person_name",
                required=True,
                aliases=["Name", "Cardholder"],
            ),
            FieldDefinition(
                key="licence_number",
                type="identifier",
                aliases=["Licence No", "Card Number"],
            ),
            FieldDefinition(
                key="expiry_date",
                type="date",
                aliases=["Expiry", "Valid to"],
            ),
        ],
    )
    base.update(kwargs)
    return ExtractionModelDefinition(**base)


@pytest.fixture
def client():
    async def _fake_db():
        yield AsyncMock()

    from app.db.session import get_db

    app.dependency_overrides[get_db] = _fake_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _headers():
    return {"X-API-Key": settings.INTERNAL_API_KEY}


def test_create_model_api(client):
    definition = _definition()
    model = SimpleNamespace(
        key=definition.key,
        name=definition.name,
        id=uuid.uuid4(),
    )
    version = SimpleNamespace(
        version=1,
        status=ModelVersionStatus.DRAFT,
        definition_sha256=definition_sha256(definition),
    )
    with patch(
        "app.api.models.create_model",
        new=AsyncMock(return_value=(model, version)),
    ):
        resp = client.post(
            "/api/v1/models",
            headers=_headers(),
            json={"definition": definition.model_dump(mode="json")},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["key"] == "forklift_licence"
    assert body["version"] == 1
    assert body["status"] == "draft"


def test_list_includes_yaml_builtins(client):
    with patch(
        "app.api.models.list_models",
        new=AsyncMock(
            return_value=[
                {
                    "key": "first_aid_certificate",
                    "name": "First Aid",
                    "source": "yaml",
                    "versions": [{"version": 1, "status": "published"}],
                }
            ]
        ),
    ):
        resp = client.get("/api/v1/models", headers=_headers())
    assert resp.status_code == 200
    assert any(m["key"] == "first_aid_certificate" for m in resp.json()["models"])


def test_publish_and_immutability(client):
    definition = _definition()
    published = SimpleNamespace(
        version=1,
        status=ModelVersionStatus.PUBLISHED,
        published_at=datetime.now(timezone.utc),
        definition_sha256=definition_sha256(definition),
    )
    with patch("app.api.models.publish", new=AsyncMock(return_value=published)):
        resp = client.post(
            "/api/v1/models/forklift_licence/versions/1/publish",
            headers=_headers(),
        )
    assert resp.status_code == 200
    assert resp.json()["status"] == "published"

    with patch(
        "app.api.models.update_draft",
        new=AsyncMock(side_effect=PublishedImmutable("forklift_licence", 1)),
    ):
        resp = client.put(
            "/api/v1/models/forklift_licence/versions/1",
            headers=_headers(),
            json={"definition": definition.model_dump(mode="json")},
        )
    assert resp.status_code == 409
    assert resp.json()["detail"]["error_code"] == "PUBLISHED_IMMUTABLE"


def test_get_missing_model_404(client):
    with patch(
        "app.api.models.get_model",
        new=AsyncMock(side_effect=ModelNotFound("missing")),
    ):
        resp = client.get("/api/v1/models/missing", headers=_headers())
    assert resp.status_code == 404


def test_validate_endpoint_ok(client):
    definition = _definition()
    row = SimpleNamespace(definition=definition.model_dump(mode="json"))
    with patch(
        "app.api.models.get_version_row", new=AsyncMock(return_value=row)
    ):
        resp = client.post(
            "/api/v1/models/forklift_licence/versions/1/validate",
            headers=_headers(),
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert "full_name" in body["field_keys"]
