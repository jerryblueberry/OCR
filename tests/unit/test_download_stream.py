from pathlib import Path

import httpx
import pytest
import respx

from app.core.errors import FileTooLarge
from app.services.downloader import download_to_tempfile


@pytest.mark.asyncio
@respx.mock
async def test_download_ok(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(
        "app.services.downloader.settings.ALLOWED_FILE_HOSTS",
        "res.cloudinary.com",
    )
    monkeypatch.setattr(
        "app.services.downloader.settings.ALLOWED_URL_PATH_PREFIXES",
        "",
    )
    monkeypatch.setattr(
        "app.services.downloader._is_private_ip",
        lambda _ip: False,
    )

    url = "https://res.cloudinary.com/demo/image/upload/sample.pdf"
    content = b"%PDF-1.4 synthetic"
    respx.get(url).mock(return_value=httpx.Response(200, content=content))

    path, sha256 = await download_to_tempfile(url)
    try:
        assert path.read_bytes() == content
        assert len(sha256) == 64
    finally:
        path.unlink(missing_ok=True)


@pytest.mark.asyncio
@respx.mock
async def test_download_too_large(monkeypatch):
    monkeypatch.setattr(
        "app.services.downloader.settings.ALLOWED_FILE_HOSTS",
        "res.cloudinary.com",
    )
    monkeypatch.setattr(
        "app.services.downloader.settings.ALLOWED_URL_PATH_PREFIXES",
        "",
    )
    monkeypatch.setattr(
        "app.services.downloader.settings.MAX_FILE_SIZE_MB",
        0,
    )
    monkeypatch.setattr(
        "app.services.downloader._is_private_ip",
        lambda _ip: False,
    )

    url = "https://res.cloudinary.com/demo/image/upload/big.pdf"
    respx.get(url).mock(return_value=httpx.Response(200, content=b"x" * 50))

    with pytest.raises(FileTooLarge):
        await download_to_tempfile(url)
