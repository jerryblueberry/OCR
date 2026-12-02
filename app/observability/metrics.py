"""Process-local usage and latency metrics.

Designed for a single API worker. Values reset on process restart.
Never store field values, URLs, OCR text, or worker identifiers.
"""

from __future__ import annotations

import threading
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import Any


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * (p / 100.0)
    lo = int(rank)
    hi = min(lo + 1, len(ordered) - 1)
    frac = rank - lo
    return ordered[lo] * (1.0 - frac) + ordered[hi] * frac


def latency_summary(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"n": 0, "avg": None, "p50": None, "p95": None, "max": None}
    return {
        "n": len(values),
        "avg": round(sum(values) / len(values), 2),
        "p50": round(percentile(values, 50) or 0.0, 2),
        "p95": round(percentile(values, 95) or 0.0, 2),
        "max": round(max(values), 2),
    }


@dataclass
class _Ring:
    maxlen: int
    values: deque[float] = field(default_factory=deque)

    def __post_init__(self) -> None:
        self.values = deque(maxlen=self.maxlen)

    def add(self, value: float) -> None:
        self.values.append(float(value))

    def as_list(self) -> list[float]:
        return list(self.values)


class MetricsRegistry:
    """Thread-safe counters + recent latency samples for ops overview."""

    def __init__(self, *, latency_window: int = 500) -> None:
        self._lock = threading.Lock()
        self.started_at = time.time()
        self.latency_window = latency_window
        self.requests_total = 0
        self.by_route: Counter[str] = Counter()
        self.by_http_status: Counter[str] = Counter()
        self.by_extraction_status: Counter[str] = Counter()
        self.by_document_type: Counter[str] = Counter()
        self.by_error_code: Counter[str] = Counter()
        self.by_ranker_shadow: Counter[str] = Counter()
        self.cache_hits = 0
        self.cache_misses = 0
        self.route_latency: dict[str, _Ring] = {}
        self.stage_latency: dict[str, _Ring] = {}
        self.total_pipeline_latency = _Ring(latency_window)

    def record_http(
        self,
        *,
        route: str,
        status_code: int,
        duration_ms: float,
    ) -> None:
        with self._lock:
            self.requests_total += 1
            self.by_route[route] += 1
            self.by_http_status[str(status_code)] += 1
            ring = self.route_latency.setdefault(route, _Ring(self.latency_window))
            ring.add(duration_ms)

    def record_ranker_shadow(self, *, agree: bool) -> None:
        with self._lock:
            self.by_ranker_shadow["agree" if agree else "disagree"] += 1

    def record_extraction(
        self,
        *,
        document_type: str | None,
        extraction_status: str | None,
        timings_ms: dict[str, float] | None = None,
        cache_hit: bool = False,
        error_code: str | None = None,
    ) -> None:
        with self._lock:
            dtype = (document_type or "unknown").strip() or "unknown"
            status = (extraction_status or "unknown").strip() or "unknown"
            self.by_document_type[dtype] += 1
            self.by_extraction_status[status] += 1
            if cache_hit:
                self.cache_hits += 1
            else:
                self.cache_misses += 1
            if error_code:
                self.by_error_code[error_code] += 1
            if timings_ms:
                total = timings_ms.get("total")
                if total is not None:
                    self.total_pipeline_latency.add(float(total))
                for stage, ms in timings_ms.items():
                    if stage == "total" or ms is None:
                        continue
                    ring = self.stage_latency.setdefault(
                        stage, _Ring(self.latency_window)
                    )
                    ring.add(float(ms))

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            route_latency = {
                route: latency_summary(ring.as_list())
                for route, ring in sorted(self.route_latency.items())
            }
            stage_latency = {
                stage: latency_summary(ring.as_list())
                for stage, ring in sorted(self.stage_latency.items())
            }
            return {
                "uptime_sec": round(time.time() - self.started_at, 1),
                "requests_total": self.requests_total,
                "by_route": dict(self.by_route.most_common()),
                "by_http_status": dict(self.by_http_status.most_common()),
                "by_extraction_status": dict(self.by_extraction_status.most_common()),
                "by_document_type": dict(self.by_document_type.most_common()),
                "by_error_code": dict(self.by_error_code.most_common(20)),
                "by_ranker_shadow": dict(self.by_ranker_shadow.most_common()),
                "cache": {
                    "hits": self.cache_hits,
                    "misses": self.cache_misses,
                    "hit_rate": (
                        round(
                            self.cache_hits
                            / max(1, self.cache_hits + self.cache_misses),
                            4,
                        )
                    ),
                },
                "latency_ms": {
                    "pipeline_total": latency_summary(
                        self.total_pipeline_latency.as_list()
                    ),
                    "by_route": route_latency,
                    "by_stage": stage_latency,
                },
            }


_REGISTRY = MetricsRegistry()


def get_metrics() -> MetricsRegistry:
    return _REGISTRY


def reset_metrics_for_tests() -> None:
    global _REGISTRY
    _REGISTRY = MetricsRegistry()
