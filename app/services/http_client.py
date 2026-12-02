"""Shared httpx client (connection reuse) for file downloads."""

from __future__ import annotations

import httpx

from app.core.config import settings

_client: httpx.AsyncClient | None = None


def get_http_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        timeout = httpx.Timeout(
            connect=settings.DOWNLOAD_CONNECT_TIMEOUT_SEC,
            read=settings.DOWNLOAD_READ_TIMEOUT_SEC,
            write=settings.DOWNLOAD_READ_TIMEOUT_SEC,
            pool=settings.DOWNLOAD_CONNECT_TIMEOUT_SEC,
        )
        _client = httpx.AsyncClient(
            timeout=timeout,
            limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
            follow_redirects=True,
            max_redirects=settings.DOWNLOAD_MAX_REDIRECTS,
        )
    return _client


async def close_http_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None
