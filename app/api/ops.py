"""Ops overview and performance endpoints (API-key protected, no PII)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import require_internal_api_key
from app.db.session import get_db
from app.observability.overview import build_overview, build_performance

router = APIRouter(
    prefix="/ops",
    tags=["Ops"],
    dependencies=[Depends(require_internal_api_key)],
)


@router.get("/overview")
async def ops_overview(
    hours: int = Query(24, ge=1, le=168, description="DB lookback window in hours"),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Usage + latency overview: process memory + optional DB window."""
    return await build_overview(db, hours=hours)


@router.get("/performance")
async def ops_performance(
    hours: int = Query(24, ge=1, le=168),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Focused throughput and latency view for dashboards."""
    return await build_performance(db, hours=hours)
