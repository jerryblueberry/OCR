"""OCR engine factory — local engines only, no third-party cloud APIs."""

from __future__ import annotations

from app.core.config import settings
from app.core.logging import get_logger
from app.ocr.base import OCREngine
from app.ocr.rapidocr_engine import RapidOCREngine
from app.ocr.tesseract_engine import TesseractEngine
from app.ocr.tesseract_sparse import TesseractSparseEngine

logger = get_logger(__name__)

_ENGINES: dict[str, type[OCREngine]] = {
    "tesseract": TesseractEngine,
    "tesseract_sparse": TesseractSparseEngine,
    "rapidocr": RapidOCREngine,
}

# Process-level instances — RapidOCR ONNX load is expensive; reuse across pages.
_instances: dict[str, OCREngine] = {}


def clear_engine_cache() -> None:
    """Drop cached engine instances (tests / hot-reload)."""
    _instances.clear()


def get_ocr_engine(name: str | None = None) -> OCREngine:
    key = (name or settings.OCR_ENGINE or "tesseract").strip().lower()
    cls = _ENGINES.get(key)
    if cls is None:
        logger.warning("ocr_engine_unknown name=%s fallback=tesseract", key)
        key = "tesseract"
        cls = TesseractEngine
    if key not in _instances:
        _instances[key] = cls()
    return _instances[key]


def get_fallback_engine() -> OCREngine | None:
    """Secondary local engine used only when primary confidence is low."""
    if not settings.OCR_ENABLE_FALLBACK_ENGINE:
        return None
    name = (settings.OCR_FALLBACK_ENGINE or "").strip().lower()
    if not name or name == (settings.OCR_ENGINE or "tesseract").strip().lower():
        return None
    if name not in _ENGINES:
        return None
    return get_ocr_engine(name)


def list_engines() -> list[str]:
    return sorted(_ENGINES)
