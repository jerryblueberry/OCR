"""HTTP timing middleware — route labels only, no query/body/PII."""

from __future__ import annotations

import re
import time
from collections.abc import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.observability.metrics import get_metrics

_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


def normalize_route(path: str) -> str:
    path = path.split("?", 1)[0]
    path = _UUID_RE.sub("{id}", path)
    if len(path) > 120:
        path = path[:120]
    return path or "/"


class MetricsMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: Callable
    ) -> Response:
        started = time.perf_counter()
        response: Response | None = None
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            duration_ms = (time.perf_counter() - started) * 1000
            route = f"{request.method} {normalize_route(request.url.path)}"
            get_metrics().record_http(
                route=route,
                status_code=status_code,
                duration_ms=duration_ms,
            )
