from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from app.core.config import settings
from app.core.logging import get_logger
from app.ocr.barcodes import decode_qr_from_gray
from app.ocr.base import OCREngine, OCRResult
from app.ocr.factory import get_fallback_engine
from app.ocr.merge import result_better
from app.ocr.photo_quality import assess_gray
from app.ocr.text_quality import ocr_needs_fallback, readable_word_count
from app.ocr.vision_preprocess import strong_preprocess
from app.schemas.pipeline import PageText

logger = get_logger(__name__)


def _run_engine(engine: OCREngine, gray: np.ndarray, *, raw: bool = False) -> OCRResult:
    if raw:
        raw_fn = getattr(engine, "extract_text_from_gray_raw", None)
        if callable(raw_fn):
            return raw_fn(gray)
    extract_gray = getattr(engine, "extract_text_from_gray", None)
    if callable(extract_gray):
        return extract_gray(gray)
    # Byte path fallback
    ok, buf = cv2.imencode(".png", gray)
    if not ok:
        return OCRResult(text="", mean_confidence=None)
    return engine.extract_text(buf.tobytes())


def ocr_image_file(path: Path, engine: OCREngine) -> list[PageText]:
    raw = path.read_bytes()
    arr = np.frombuffer(raw, dtype=np.uint8)
    decoded = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)

    if decoded is not None:
        quality = assess_gray(decoded)
        if quality.issues:
            logger.info(
                "photo_quality_issues codes=%s metrics=%s",
                ",".join(i.code for i in quality.issues),
                quality.metrics,
            )
        result = _run_engine(engine, decoded)
        conf = result.mean_confidence
        fallback = get_fallback_engine()
        if fallback is not None and ocr_needs_fallback(result.text or "", conf):
            # Try strong-preprocessed and raw grayscale; keep the better one.
            prepared = strong_preprocess(decoded)
            candidates = [
                _run_engine(fallback, prepared, raw=True),
                _run_engine(fallback, decoded, raw=True),
            ]
            alt = max(
                candidates,
                key=lambda r: (
                    readable_word_count(r.text or ""),
                    r.mean_confidence or 0.0,
                    len((r.text or "").strip()),
                ),
            )
            if result_better(alt, result) or (
                readable_word_count(alt.text or "")
                > readable_word_count(result.text or "") + 3
            ):
                logger.info(
                    "ocr_fallback_engine page=1 chosen=%s words=%s",
                    getattr(alt, "preprocess_variant", None) or "fallback",
                    readable_word_count(alt.text or ""),
                )
                result = alt
        height, width = decoded.shape[:2]
        barcodes = None
        text = result.text
        hits = decode_qr_from_gray(decoded)
        if hits:
            barcodes = [
                {"value": hit.value, "symbology": hit.symbology, "bbox": hit.bbox}
                for hit in hits
            ]
            text = f"{text}\n" + "\n".join(h["value"] for h in barcodes)
            text = text.strip()
        return [
            PageText(
                page_number=1,
                text=text,
                source="ocr",
                mean_ocr_confidence=result.mean_confidence,
                lines=list(result.lines) if result.lines else None,
                page_width=float(width),
                page_height=float(height),
                barcodes=barcodes,
                quality_warnings=quality.warning_strings or None,
            )
        ]

    # Unreadable image bytes — last-resort byte OCR.
    result = engine.extract_text(raw)
    return [
        PageText(
            page_number=1,
            text=result.text,
            source="ocr",
            mean_ocr_confidence=result.mean_confidence,
            lines=list(result.lines) if result.lines else None,
            page_width=None,
            page_height=None,
            barcodes=None,
        )
    ]
