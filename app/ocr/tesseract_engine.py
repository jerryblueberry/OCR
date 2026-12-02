from __future__ import annotations

import io

import numpy as np
import pytesseract
from PIL import Image

from app.core.config import settings
from app.core.logging import get_logger
from app.ocr.base import OCREngine, OCRResult
from app.ocr.layout import (
    group_lines,
    mean_token_confidence,
    structured_text_from_tokens,
    tokens_from_tesseract_data,
)
from app.ocr.preprocess import preprocess_for_ocr
from app.ocr.vision_preprocess import escalation_variants, primary_preprocess

logger = get_logger(__name__)

# oem 3 remains most consistent for NDIS card stock; speed comes from raster path.
_PRIMARY_CONFIG = "--oem 3 --psm 6"


class TesseractEngine(OCREngine):
    def extract_text(self, image_bytes: bytes) -> OCRResult:
        prepared = preprocess_for_ocr(image_bytes)
        image = Image.open(io.BytesIO(prepared))
        arr = np.array(image.convert("L"))
        return self._ocr_with_escalation(arr, already_primary=True)

    def extract_text_from_gray(self, gray: np.ndarray) -> OCRResult:
        """Primary OCR from a grayscale numpy array (skips PNG round-trip)."""
        return self._ocr_with_escalation(gray, already_primary=False)

    def _ocr_with_escalation(
        self,
        gray: np.ndarray,
        *,
        already_primary: bool,
    ) -> OCRResult:
        prepared = gray if already_primary else primary_preprocess(gray)
        best = self._run_variant(prepared, "primary")

        if not settings.OCR_VISION_ESCALATE:
            return best

        conf = best.mean_confidence
        if conf is not None and conf >= settings.OCR_ESCALATE_CONF_THRESHOLD:
            return best
        if conf is None and best.text.strip():
            # No conf scores but we got text — skip expensive variants.
            return best

        # Confidence-gated multi-pass: try OpenCV variants, keep the best.
        source = gray if not already_primary else prepared
        for name, variant in escalation_variants(source)[
            : settings.OCR_ESCALATE_MAX_VARIANTS
        ]:
            alt = self._run_variant(variant, name)
            if _is_better(alt, best):
                best = alt

        logger.info(
            "ocr_vision_escalation chosen=%s conf=%s",
            best.preprocess_variant,
            f"{best.mean_confidence:.3f}" if best.mean_confidence is not None else "none",
        )
        return best

    def _run_variant(self, prepared: np.ndarray, variant: str) -> OCRResult:
        data = pytesseract.image_to_data(
            prepared,
            lang=settings.OCR_LANGUAGE,
            config=_PRIMARY_CONFIG,
            output_type=pytesseract.Output.DICT,
        )
        return self._from_data(data, variant=variant)

    @staticmethod
    def _from_data(data: dict, *, variant: str = "primary") -> OCRResult:
        tokens = tokens_from_tesseract_data(data)
        lines = group_lines(tokens)
        # Layout-aware text (newlines) — critical for CV/section extractors.
        text = structured_text_from_tokens(tokens)
        if not text:
            # Fallback: flat join if layout grouping yielded nothing.
            words = [t.text for t in tokens]
            text = " ".join(words).strip()
        return OCRResult(
            text=text,
            mean_confidence=mean_token_confidence(tokens),
            tokens=tokens,
            lines=lines,
            preprocess_variant=variant,
        )


def _is_better(candidate: OCRResult, current: OCRResult) -> bool:
    c_conf = candidate.mean_confidence
    cur_conf = current.mean_confidence
    c_len = len(candidate.text.strip())
    cur_len = len(current.text.strip())
    if c_len == 0:
        return False
    if cur_len == 0 and c_len > 0:
        return True
    if c_conf is None:
        return c_len > cur_len * 1.15
    if cur_conf is None:
        return True
    # Prefer higher confidence; break ties with slightly longer text.
    if c_conf > cur_conf + 0.02:
        return True
    if abs(c_conf - cur_conf) <= 0.02 and c_len > cur_len * 1.1:
        return True
    return False
