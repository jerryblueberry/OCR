"""Shared OCR result comparison helpers."""

from __future__ import annotations

from app.ocr.base import OCRResult
from app.ocr.text_quality import readable_word_count


def result_better(candidate: OCRResult, current: OCRResult) -> bool:
    """Return True when candidate is clearly better than current."""
    c_text = candidate.text.strip()
    cur_text = current.text.strip()
    c_len = len(c_text)
    cur_len = len(cur_text)
    if c_len == 0:
        return False
    if cur_len == 0:
        return True

    c_words = readable_word_count(c_text)
    cur_words = readable_word_count(cur_text)
    # Prefer substantially more readable words even if char-length is shorter
    # (common when ornate borders inflate primary OCR with 'S' / '|' noise).
    if c_words >= cur_words + 4 and c_words >= 8:
        return True

    c_conf = candidate.mean_confidence
    cur_conf = current.mean_confidence
    if c_conf is None:
        return c_len > cur_len * 1.15
    if cur_conf is None:
        return True
    if c_conf > cur_conf + 0.02:
        return True
    if abs(c_conf - cur_conf) <= 0.02 and c_len > cur_len * 1.1:
        return True
    return False
