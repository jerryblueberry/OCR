"""Serialize OCR engine output without logging token text."""

from __future__ import annotations

from typing import Any

from app.ocr.base import OCRResult


def ocr_result_to_dict(result: OCRResult) -> dict[str, Any]:
    tokens: list[dict[str, Any]] = []
    for tok in result.tokens or []:
        tokens.append(
            {
                "text": tok.text,
                "confidence": tok.confidence,
                "left": tok.left,
                "top": tok.top,
                "width": tok.width,
                "height": tok.height,
                "block_num": tok.block_num,
                "par_num": tok.par_num,
                "line_num": tok.line_num,
                "word_num": tok.word_num,
            }
        )
    lines: list[dict[str, Any]] = []
    for line in result.lines or []:
        left = getattr(line, "left", 0) or 0
        top = getattr(line, "top", 0) or 0
        right = getattr(line, "right", left) or left
        bottom = getattr(line, "bottom", top) or top
        lines.append(
            {
                "text": line.text,
                "confidence": getattr(line, "mean_confidence", None),
                "left": left,
                "top": top,
                "width": max(0, right - left),
                "height": max(0, bottom - top),
            }
        )
    return {
        "text": result.text,
        "mean_confidence": result.mean_confidence,
        "preprocess_variant": result.preprocess_variant,
        "tokens": tokens,
        "lines": lines,
    }
