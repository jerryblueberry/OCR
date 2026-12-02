"""Lightweight secondary OCR engine: multi-PSM Tesseract ensemble (local only).

Used as an optional fallback when primary confidence is weak. No extra packages.
"""

from __future__ import annotations

import io

import numpy as np
import pytesseract
from PIL import Image

from app.core.config import settings
from app.ocr.base import OCREngine, OCRResult
from app.ocr.layout import (
    group_lines,
    mean_token_confidence,
    structured_text_from_tokens,
    tokens_from_tesseract_data,
)
from app.ocr.vision_preprocess import primary_preprocess

_PSMS = (4, 6, 11)


class TesseractSparseEngine(OCREngine):
    def extract_text(self, image_bytes: bytes) -> OCRResult:
        image = Image.open(io.BytesIO(image_bytes)).convert("L")
        gray = np.array(image)
        return self.extract_text_from_gray(gray)

    def extract_text_from_gray(self, gray: np.ndarray) -> OCRResult:
        prepared = primary_preprocess(gray)
        best: OCRResult | None = None
        for psm in _PSMS:
            data = pytesseract.image_to_data(
                prepared,
                lang=settings.OCR_LANGUAGE,
                config=f"--oem 3 --psm {psm}",
                output_type=pytesseract.Output.DICT,
            )
            tokens = tokens_from_tesseract_data(data)
            lines = group_lines(tokens)
            text = structured_text_from_tokens(tokens)
            conf = mean_token_confidence(tokens)
            candidate = OCRResult(
                text=text,
                mean_confidence=conf,
                tokens=tokens,
                lines=lines,
                preprocess_variant=f"sparse_psm{psm}",
            )
            if best is None or _better(candidate, best):
                best = candidate
        return best or OCRResult(text="", mean_confidence=None, preprocess_variant="sparse")


def _better(candidate: OCRResult, current: OCRResult) -> bool:
    c_len = len(candidate.text.strip())
    cur_len = len(current.text.strip())
    if c_len == 0:
        return False
    if cur_len == 0:
        return True
    c_conf = candidate.mean_confidence or 0.0
    cur_conf = current.mean_confidence or 0.0
    if c_conf > cur_conf + 0.03:
        return True
    if abs(c_conf - cur_conf) <= 0.03 and c_len > cur_len * 1.1:
        return True
    return False
