"""Safe HTTPS download of allowlisted file URLs to a temporary path."""

from __future__ import annotations

import hashlib
import ipaddress
import socket
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import httpx

from app.core.config import settings
from app.core.errors import DisallowedHost, DownloadFailed, FileTooLarge
from app.core.logging import get_logger, safe_url_ref
from app.services.http_client import get_http_client

logger = get_logger(__name__)


def _is_private_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True
    return bool(
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
        or addr.is_unspecified
    )


def _upstream_download_message(status_code: int) -> str:
    """Plain-language reason when the file host rejects the download."""
    if status_code == 404:
        return (
            "The file was not found (HTTP 404). "
            "Check that the Cloudinary URL is correct, public, and still exists."
        )
    if status_code in {401, 403}:
        return (
            f"The file host refused access (HTTP {status_code}). "
            "The link must be publicly readable, without a login."
        )
    if status_code == 410:
        return (
            "The file link has expired (HTTP 410). "
            "Upload the document again and send the new URL."
        )
    if status_code >= 500:
        return (
            f"The file host had an error (HTTP {status_code}). "
            "Wait a moment and try the same URL again."
        )
    return (
        f"The file host rejected the download (HTTP {status_code}). "
        "Check the file URL and try again."
    )


def validate_file_url(file_url: str) -> None:
    parsed = urlparse(file_url)
    if parsed.scheme.lower() != "https":
        raise DisallowedHost(
            "Only https file URLs are allowed. Send a public https link."
        )

    host = (parsed.hostname or "").lower()
    if not host or host not in settings.allowed_hosts:
        raise DisallowedHost(
            "That file host is not allowed. Use a link on an allowlisted host "
            "(for example res.cloudinary.com)."
        )

    path = parsed.path or "/"
    if any(ord(ch) < 32 for ch in path):
        raise DisallowedHost(
            "The file URL contains a line break or control character. "
            "Paste the link on a single line."
        )

    prefixes = settings.allowed_path_prefixes
    if prefixes and not any(path.startswith(prefix) for prefix in prefixes):
        raise DisallowedHost("URL path is not in ALLOWED_URL_PATH_PREFIXES")

    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise DownloadFailed(
            "Could not find the file host. Check the URL spelling and try again."
        ) from exc

    for info in infos:
        ip = info[4][0]
        if _is_private_ip(ip):
            raise DisallowedHost(
                "That URL points at a private network address, which is not allowed."
            )


async def download_to_tempfile(file_url: str) -> tuple[Path, str]:
    """
    Stream URL to a temp file. Returns (path, sha256_hex).
    Caller must delete the path in finally.
    """
    validate_file_url(file_url)
    if settings.LOG_LEAN and not settings.LOG_VERBOSE:
        logger.debug("download_start %s", safe_url_ref(file_url))
    else:
        logger.info("download_start %s", safe_url_ref(file_url))

    max_bytes = settings.MAX_FILE_SIZE_MB * 1024 * 1024
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".download")
    tmp_path = Path(tmp.name)
    tmp.close()
    digest = hashlib.sha256()

    try:
        client = get_http_client()
        async with client.stream("GET", file_url) as response:
            if response.status_code >= 400:
                raise DownloadFailed(_upstream_download_message(response.status_code))

            total = 0
            with tmp_path.open("wb") as out:
                async for chunk in response.aiter_bytes():
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        raise FileTooLarge(
                            f"File exceeds the maximum size of {settings.MAX_FILE_SIZE_MB} MB"
                        )
                    digest.update(chunk)
                    out.write(chunk)

        if tmp_path.stat().st_size == 0:
            raise DownloadFailed(
                "The download succeeded but the file is empty. "
                "Check that the URL points at the document itself."
            )

        sha256 = digest.hexdigest()
        if settings.LOG_LEAN and not settings.LOG_VERBOSE:
            logger.debug(
                "download_ok bytes=%s sha256=%s",
                tmp_path.stat().st_size,
                sha256[:12],
            )
        else:
            logger.info(
                "download_ok bytes=%s sha256=%s",
                tmp_path.stat().st_size,
                sha256[:12],
            )
        return tmp_path, sha256
    except (DisallowedHost, DownloadFailed, FileTooLarge):
        tmp_path.unlink(missing_ok=True)
        raise
    except httpx.HTTPError as exc:
        tmp_path.unlink(missing_ok=True)
        raise DownloadFailed(
            "The file host could not be reached. Check the URL and try again."
        ) from exc
    except Exception as exc:  # noqa: BLE001
        tmp_path.unlink(missing_ok=True)
        raise DownloadFailed("Unexpected download failure") from exc
