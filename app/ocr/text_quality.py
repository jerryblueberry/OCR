"""Heuristics for when primary OCR text is too noisy despite high confidence."""

from __future__ import annotations

import re

from app.core.config import settings

_ALPHA_WORD = re.compile(r"[A-Za-z]{4,}")
_TOKEN_SPLIT = re.compile(r"\s+")


def ocr_text_noise_ratio(text: str) -> float:
    """Fraction of tokens that are effectively single-character / punctuation noise."""
    tokens = [t for t in _TOKEN_SPLIT.split((text or "").strip()) if t]
    if not tokens:
        return 1.0
    noisy = 0
    for tok in tokens:
        core = re.sub(r"[^A-Za-z0-9]", "", tok)
        if len(core) <= 1:
            noisy += 1
    return noisy / len(tokens)


def ocr_needs_fallback(
    text: str,
    mean_confidence: float | None,
    *,
    conf_threshold: float | None = None,
) -> bool:
    """
    Decide whether to run the secondary OCR engine.

    Triggers on low confidence OR high-confidence decorative junk
    (ornate certificate borders that Tesseract reads as 'S' / '|').
    """
    threshold = (
        settings.OCR_FALLBACK_CONF_THRESHOLD
        if conf_threshold is None
        else conf_threshold
    )
    stripped = (text or "").strip()
    if not stripped:
        return True
    if mean_confidence is None or mean_confidence < threshold:
        return True

    noise = ocr_text_noise_ratio(stripped)
    if noise >= 0.25:
        return True

    words = _ALPHA_WORD.findall(stripped)
    # Long OCR dump with almost no real words → border/noise dominant.
    if len(stripped) >= 120 and len(words) < 10:
        return True
    # Certificate/parchment keywords with elevated border noise.
    lower = stripped.lower()
    looks_ceremonial = any(
        k in lower
        for k in (
            "university",
            "conferred",
            "hereby",
            "testimony",
            "certificate",
            "awarded",
        )
    )
    if looks_ceremonial and noise >= 0.18 and len(words) < 40:
        return True
    return False


def readable_word_count(text: str) -> int:
    return len(_ALPHA_WORD.findall(text or ""))
