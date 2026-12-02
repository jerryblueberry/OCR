"""Ops metrics and overview — no PII, consistent latency summaries."""

from __future__ import annotations

from app.observability.metrics import (
    get_metrics,
    latency_summary,
    percentile,
    reset_metrics_for_tests,
)
from app.observability.middleware import normalize_route
from app.observability.overview import build_overview, build_performance
import pytest


@pytest.fixture(autouse=True)
def _reset_metrics():
    reset_metrics_for_tests()
    yield
    reset_metrics_for_tests()


def test_percentile_and_latency_summary():
    assert percentile([], 50) is None
    assert percentile([10.0], 95) == 10.0
    summary = latency_summary([10.0, 20.0, 30.0, 40.0, 100.0])
    assert summary["n"] == 5
    assert summary["p50"] == 30.0
    assert summary["max"] == 100.0


def test_normalize_route_strips_uuid():
    path = "/api/v1/documents/550e8400-e29b-41d4-a716-446655440000"
    assert normalize_route(path) == "/api/v1/documents/{id}"


def test_record_http_and_extraction_snapshot():
    m = get_metrics()
    m.record_http(route="POST /api/v1/documents/process", status_code=200, duration_ms=12.5)
    m.record_extraction(
        document_type="wwcc",
        extraction_status="completed",
        timings_ms={"download": 5.0, "extract": 40.0, "total": 55.0},
        cache_hit=False,
    )
    m.record_extraction(
        document_type="wwcc",
        extraction_status="needs_review",
        timings_ms={"total": 80.0},
        cache_hit=True,
    )
    snap = m.snapshot()
    assert snap["requests_total"] == 1
    assert snap["by_document_type"]["wwcc"] == 2
    assert snap["by_extraction_status"]["completed"] == 1
    assert snap["cache"]["hits"] == 1
    assert snap["latency_ms"]["pipeline_total"]["n"] == 2
    assert "extract" in snap["latency_ms"]["by_stage"]


@pytest.mark.asyncio
async def test_build_overview_without_db():
    get_metrics().record_http(
        route="GET /api/v1/health", status_code=200, duration_ms=1.0
    )
    overview = await build_overview(None, hours=24)
    assert overview["pipeline_version"]
    assert "process" in overview
    assert "db_window" not in overview
    perf = await build_performance(None, hours=24)
    assert "latency_ms" in perf
    assert "throughput" in perf


def test_snapshot_has_no_obvious_pii_keys():
    get_metrics().record_extraction(
        document_type="drivers_licence",
        extraction_status="completed",
        timings_ms={"total": 10.0},
    )
    text = str(get_metrics().snapshot())
    for banned in ("file_url", "worker_id", "raw_text", "ocr_text"):
        assert banned not in text
