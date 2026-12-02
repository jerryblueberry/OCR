"""RapidOCR (ONNX Runtime) local engine — used as confidence-gated fallback."""

from __future__ import annotations

import threading
from typing import Any

import cv2
import numpy as np

from app.core.logging import get_logger
from app.ocr.base import OCREngine, OCRResult
from app.ocr.layout import (
    group_lines,
    mean_token_confidence,
    structured_text_from_tokens,
    tokens_from_rapidocr,
)
from app.ocr.preprocess import preprocess_for_ocr
from app.ocr.vision_preprocess import primary_preprocess

logger = get_logger(__name__)

_lock = threading.Lock()
_rapid_session: Any | None = None


def _get_rapid_session():
    """Lazy singleton RapidOCR session (ONNX models loaded once per process)."""
    global _rapid_session
    if _rapid_session is not None:
        return _rapid_session
    with _lock:
        if _rapid_session is not None:
            return _rapid_session
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as exc:  # pragma: no cover - dep required in prod
            raise RuntimeError(
                "rapidocr-onnxruntime is required for the rapidocr engine"
            ) from exc
        _rapid_session = RapidOCR()
        logger.info("rapidocr_session_loaded")
        return _rapid_session


def clear_rapidocr_session() -> None:
    """Test helper — drop the cached ONNX session."""
    global _rapid_session
    with _lock:
        _rapid_session = None


class RapidOCREngine(OCREngine):
    def extract_text(self, image_bytes: bytes) -> OCRResult:
        prepared = preprocess_for_ocr(image_bytes)
        arr = np.frombuffer(prepared, dtype=np.uint8)
        gray = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
        if gray is None:
            return OCRResult(text="", mean_confidence=None, preprocess_variant="rapidocr")
        return self._run(gray)

    def extract_text_from_gray(self, gray: np.ndarray) -> OCRResult:
        """OCR from grayscale array. Caller may already have applied strong_preprocess."""
        prepared = primary_preprocess(gray)
        return self._run(prepared)

    def extract_text_from_gray_raw(self, gray: np.ndarray) -> OCRResult:
        """Skip primary_preprocess — for paths that already ran strong_preprocess."""
        return self._run(gray)

    def _run(self, gray: np.ndarray) -> OCRResult:
        if gray.ndim == 3:
            bgr = gray
        else:
            bgr = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        session = _get_rapid_session()
        try:
            result, _elapse = session(bgr)
        except Exception as exc:  # noqa: BLE001
            logger.warning("rapidocr_failed err=%s", type(exc).__name__)
            return OCRResult(text="", mean_confidence=None, preprocess_variant="rapidocr")

        detections = result or []
        tokens = tokens_from_rapidocr(detections)
        lines = group_lines(tokens)
        text = structured_text_from_tokens(tokens)
        if not text and detections:
            text = "\n".join(
                str(item[1]).strip()
                for item in detections
                if len(item) >= 2 and str(item[1]).strip()
            ).strip()
        return OCRResult(
            text=text,
            mean_confidence=mean_token_confidence(tokens),
            tokens=tokens,
            lines=lines,
            preprocess_variant="rapidocr",
        )
