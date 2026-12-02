"""OpenCV vision preprocess + layout reconstruction tests."""

from __future__ import annotations

import numpy as np

from app.ocr.layout import (
    OCRToken,
    find_value_near_label,
    group_lines,
    structured_text_from_tokens,
    tokens_from_tesseract_data,
)
from app.ocr.tesseract_engine import TesseractEngine
from app.ocr.vision_preprocess import deskew_gray, estimate_skew_degrees, primary_preprocess


def _fake_data() -> dict:
    # Two lines: "Full Name: Jane Doe" then "Email jane@example.com"
    words = [
        ("Full", 0, 10, 10, 40, 16, 1, 1, 1, 1, 90),
        ("Name:", 0, 55, 10, 50, 16, 1, 1, 1, 2, 92),
        ("Jane", 0, 110, 10, 40, 16, 1, 1, 1, 3, 95),
        ("Doe", 0, 155, 10, 35, 16, 1, 1, 1, 4, 94),
        ("Email", 0, 10, 40, 45, 16, 1, 1, 2, 1, 91),
        ("jane@example.com", 0, 60, 40, 140, 16, 1, 1, 2, 2, 96),
    ]
    data = {
        "text": [],
        "conf": [],
        "left": [],
        "top": [],
        "width": [],
        "height": [],
        "block_num": [],
        "par_num": [],
        "line_num": [],
        "word_num": [],
    }
    for text, _lvl, left, top, w, h, block, par, line, word, conf in words:
        data["text"].append(text)
        data["conf"].append(conf)
        data["left"].append(left)
        data["top"].append(top)
        data["width"].append(w)
        data["height"].append(h)
        data["block_num"].append(block)
        data["par_num"].append(par)
        data["line_num"].append(line)
        data["word_num"].append(word)
    return data


def test_tokens_and_structured_text_preserve_newlines():
    tokens = tokens_from_tesseract_data(_fake_data())
    assert len(tokens) == 6
    text = structured_text_from_tokens(tokens)
    assert "\n" in text
    assert "Jane Doe" in text
    assert "jane@example.com" in text
    lines = text.splitlines()
    assert len(lines) == 2


def test_spatial_label_value_from_layout_lines():
    lines = group_lines(tokens_from_tesseract_data(_fake_data()))
    hits = find_value_near_label(lines, ["Full Name", "Email"])
    assert hits
    values = [h[0] for h in hits]
    assert any("Jane" in v for v in values)


def test_primary_preprocess_returns_uint8():
    rng = np.random.default_rng(0)
    gray = (rng.random((120, 200)) * 180 + 40).astype(np.uint8)
    out = primary_preprocess(gray)
    assert out.dtype == np.uint8
    assert out.shape == gray.shape


def test_deskew_noop_for_upright_page(monkeypatch):
    monkeypatch.setattr("app.ocr.vision_preprocess.settings.OCR_DESKEW_ENABLED", True)
    gray = np.full((100, 160), 240, dtype=np.uint8)
    # Draw horizontal text-like bar — near-zero skew.
    gray[40:55, 20:140] = 20
    angle = estimate_skew_degrees(gray)
    assert abs(angle) < 5
    out = deskew_gray(gray, angle=0.1)
    assert out.shape == gray.shape


def test_tesseract_from_data_builds_layout_result():
    result = TesseractEngine._from_data(_fake_data(), variant="primary")
    assert result.preprocess_variant == "primary"
    assert result.mean_confidence is not None
    assert result.mean_confidence > 0.8
    assert len(result.lines) == 2
    assert "Jane Doe" in result.text
