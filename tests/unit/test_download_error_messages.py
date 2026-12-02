"""Download failures return a clear failed extraction, not a 500 traceback."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.errors import DownloadFailed
from app.main import app
from app.services.downloader import _upstream_download_message


def test_upstream_404_message_says_what_to_check():
    message = _upstream_download_message(404)
    assert "not found" in message.lower()
    assert "404" in message
    assert "Cloudinary" in message


def test_process_download_404_returns_failed_json():
    async def _fake_db():
        yield AsyncMock()

    from app.db.session import get_db

    app.dependency_overrides[get_db] = _fake_db
    try:
        with (
            patch("app.api.documents.validate_file_url"),
            patch(
                "app.api.documents.download_to_tempfile",
                new=AsyncMock(
                    side_effect=DownloadFailed(_upstream_download_message(404))
                ),
            ),
        ):
            client = TestClient(app)
            response = client.post(
                "/api/v1/documents/process",
                headers={"X-API-Key": settings.INTERNAL_API_KEY},
                json={
                    "file_url": "https://res.cloudinary.com/demo/image/upload/missing.jpg"
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["extraction_status"] == "failed"
    assert body["warnings"][0]["code"] == "DOWNLOAD_FAILED"
    assert "not found" in body["warnings"][0]["message"].lower()
    assert "404" in body["warnings"][0]["message"]
