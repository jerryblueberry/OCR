from fastapi import APIRouter

from app.core.config import settings
from app.observability.metrics import get_metrics

router = APIRouter()


@router.get("/health")
async def health_check():
    snap = get_metrics().snapshot()
    return {
        "status": "healthy",
        "service": "aecuscare-ocr",
        "app_version": settings.APP_VERSION,
        "pipeline_version": settings.PIPELINE_VERSION,
        "uptime_sec": snap["uptime_sec"],
        "requests_total": snap["requests_total"],
    }
