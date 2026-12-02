"""Build ops overview payloads from process metrics + optional DB window."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.document_extraction import DocumentExtraction, ProcessingStatus
from app.observability.metrics import get_metrics, latency_summary


async def build_overview(
    db: AsyncSession | None = None,
    *,
    hours: int = 24,
) -> dict[str, Any]:
    process = get_metrics().snapshot()
    payload: dict[str, Any] = {
        "service": settings.APP_NAME,
        "app_version": settings.APP_VERSION,
        "pipeline_version": settings.PIPELINE_VERSION,
        "suite_note": (
            "process_memory resets on restart; db_window is historical and "
            "never includes field values or file URLs"
        ),
        "process": process,
    }
    if db is not None and hours > 0:
        payload["db_window"] = await _db_window(db, hours=hours)
    return payload


async def build_performance(
    db: AsyncSession | None = None,
    *,
    hours: int = 24,
) -> dict[str, Any]:
    """Focused latency / throughput view for dashboards."""
    overview = await build_overview(db, hours=hours)
    process = overview["process"]
    return {
        "pipeline_version": overview["pipeline_version"],
        "uptime_sec": process["uptime_sec"],
        "throughput": {
            "http_requests": process["requests_total"],
            "extractions_by_status": process["by_extraction_status"],
            "cache": process["cache"],
        },
        "latency_ms": process["latency_ms"],
        "db_window": overview.get("db_window"),
    }


async def _db_window(db: AsyncSession, *, hours: int) -> dict[str, Any]:
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    status_rows = (
        await db.execute(
            select(
                DocumentExtraction.processing_status,
                func.count(),
            )
            .where(DocumentExtraction.created_at >= since)
            .group_by(DocumentExtraction.processing_status)
        )
    ).all()
    type_rows = (
        await db.execute(
            select(
                DocumentExtraction.document_type,
                func.count(),
            )
            .where(DocumentExtraction.created_at >= since)
            .group_by(DocumentExtraction.document_type)
        )
    ).all()

    # Pull timings_ms only from recent rows (cap) — never field payloads.
    recent = (
        await db.execute(
            select(DocumentExtraction.extraction_data)
            .where(DocumentExtraction.created_at >= since)
            .order_by(DocumentExtraction.created_at.desc())
            .limit(300)
        )
    ).scalars().all()

    totals: list[float] = []
    stages: dict[str, list[float]] = {}
    for data in recent:
        if not isinstance(data, dict):
            continue
        timings = data.get("timings_ms")
        if not isinstance(timings, dict):
            continue
        total = timings.get("total")
        if isinstance(total, (int, float)):
            totals.append(float(total))
        for stage, ms in timings.items():
            if stage == "total" or not isinstance(ms, (int, float)):
                continue
            stages.setdefault(stage, []).append(float(ms))

    by_status = {
        (s.value if isinstance(s, ProcessingStatus) else str(s)): int(n)
        for s, n in status_rows
    }
    by_type = {(t or "unknown"): int(n) for t, n in type_rows}

    return {
        "hours": hours,
        "since": since.isoformat(),
        "documents": sum(by_status.values()),
        "by_processing_status": by_status,
        "by_document_type": by_type,
        "latency_ms": {
            "pipeline_total": latency_summary(totals),
            "by_stage": {
                stage: latency_summary(vals) for stage, vals in sorted(stages.items())
            },
            "samples_from_rows": len(totals),
        },
    }
