import pytest

from app.core.errors import DisallowedHost
from app.services.downloader import validate_file_url


def test_rejects_non_https(monkeypatch):
    monkeypatch.setattr(
        "app.services.downloader.settings.ALLOWED_FILE_HOSTS",
        "res.cloudinary.com",
    )
    with pytest.raises(DisallowedHost):
        validate_file_url("http://res.cloudinary.com/demo/image.jpg")


def test_rejects_disallowed_host(monkeypatch):
    monkeypatch.setattr(
        "app.services.downloader.settings.ALLOWED_FILE_HOSTS",
        "res.cloudinary.com",
    )
    with pytest.raises(DisallowedHost):
        validate_file_url("https://evil.example.com/file.pdf")


def test_rejects_private_ip_host(monkeypatch):
    monkeypatch.setattr(
        "app.services.downloader.settings.ALLOWED_FILE_HOSTS",
        "localhost",
    )
    with pytest.raises(DisallowedHost):
        validate_file_url("https://localhost/secret.pdf")
