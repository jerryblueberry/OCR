"""Phase A+B: vision preprocess, RapidOCR factory, candidate ranker."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import cv2
import numpy as np

from app.extractors.candidate_features import candidate_feature_dict, heuristic_score
from app.extractors.candidate_ranker import clear_ranker_cache, rank_candidates
from app.extractors.label_anchored import Candidate, best_candidate
from app.ocr.factory import clear_engine_cache, get_ocr_engine, list_engines
from app.ocr.layout import tokens_from_rapidocr
from app.ocr.merge import result_better
from app.ocr.base import OCRResult
from app.ocr.vision_preprocess import (
    correct_orientation_osd,
    limit_long_side,
    reduce_glare,
    strong_preprocess,
    warp_document_perspective,
)


def test_factory_lists_rapidocr():
    engines = list_engines()
    assert "rapidocr" in engines
    assert "tesseract" in engines
    assert "tesseract_sparse" in engines


def test_get_ocr_engine_caches_instance():
    clear_engine_cache()
    a = get_ocr_engine("tesseract")
    b = get_ocr_engine("tesseract")
    assert a is b


def test_limit_long_side_downscales():
    gray = np.zeros((3000, 1000), dtype=np.uint8)
    out = limit_long_side(gray, max_px=2000)
    assert max(out.shape) == 2000


def test_perspective_noop_on_blank():
    gray = np.full((200, 300), 240, dtype=np.uint8)
    out = warp_document_perspective(gray)
    assert out.shape == gray.shape


def test_osd_noop_when_disabled(monkeypatch):
    monkeypatch.setattr("app.ocr.vision_preprocess.settings.OCR_OSD_ENABLED", False)
    gray = np.full((120, 160), 200, dtype=np.uint8)
    out = correct_orientation_osd(gray)
    assert out.shape == gray.shape


def test_reduce_glare_softens_hot_pixels():
    gray = np.full((100, 100), 80, dtype=np.uint8)
    gray[40:60, 40:60] = 255
    out = reduce_glare(gray)
    assert out.dtype == np.uint8
    assert out.shape == gray.shape


def test_strong_preprocess_returns_uint8(monkeypatch):
    monkeypatch.setattr("app.ocr.vision_preprocess.settings.OCR_OSD_ENABLED", False)
    monkeypatch.setattr("app.ocr.vision_preprocess.settings.OCR_PERSPECTIVE_ENABLED", False)
    rng = np.random.default_rng(1)
    gray = (rng.random((180, 240)) * 200 + 20).astype(np.uint8)
    out = strong_preprocess(gray)
    assert out.dtype == np.uint8
    assert max(out.shape) <= 2000


def test_tokens_from_rapidocr_builds_lines():
    box = [[10, 10], [110, 10], [110, 30], [10, 30]]
    detections = [[box, "Jane Doe", 0.95], [[[10, 50], [80, 50], [80, 70], [10, 70]], "Expiry", 0.9]]
    tokens = tokens_from_rapidocr(detections)
    assert len(tokens) >= 3
    assert any(t.text == "Jane" for t in tokens)


def test_result_better_prefers_higher_conf():
    weak = OCRResult(text="abc", mean_confidence=0.4)
    strong = OCRResult(text="abcdef", mean_confidence=0.8)
    assert result_better(strong, weak)
    assert not result_better(weak, strong)


def test_rapidocr_engine_mocked():
    clear_engine_cache()
    fake_session = MagicMock()
    box = [[0, 0], [40, 0], [40, 12], [0, 12]]
    fake_session.return_value = ([[box, "Hello World", 0.92]], 0.01)
    with patch("app.ocr.rapidocr_engine._get_rapid_session", return_value=fake_session):
        from app.ocr.rapidocr_engine import RapidOCREngine

        engine = RapidOCREngine()
        gray = np.full((80, 200), 230, dtype=np.uint8)
        result = engine.extract_text_from_gray_raw(gray)
        assert "Hello" in result.text
        assert result.preprocess_variant == "rapidocr"
        assert result.mean_confidence is not None


def test_image_fallback_uses_strong_preprocess(monkeypatch, tmp_path):
    from app.ocr import image_text

    gray = np.full((100, 160), 220, dtype=np.uint8)
    path = tmp_path / "page.png"
    cv2.imwrite(str(path), gray)

    primary = MagicMock()
    primary.extract_text_from_gray.return_value = OCRResult(
        text="weak", mean_confidence=0.2, preprocess_variant="primary"
    )
    fallback = MagicMock()
    fallback.extract_text_from_gray_raw.return_value = OCRResult(
        text="stronger text here", mean_confidence=0.85, preprocess_variant="rapidocr"
    )

    monkeypatch.setattr(image_text, "get_fallback_engine", lambda: fallback)
    monkeypatch.setattr(
        "app.ocr.image_text.settings.OCR_FALLBACK_CONF_THRESHOLD", 0.50
    )
    pages = image_text.ocr_image_file(path, primary)
    assert pages[0].mean_ocr_confidence == 0.85
    assert "stronger" in pages[0].text
    # Fallback tries strong-preprocess and raw grayscale variants.
    assert fallback.extract_text_from_gray_raw.call_count == 2


def test_heuristic_ranker_prefers_labelled_date():
    clear_ranker_cache()
    good = Candidate(raw="21/01/2024", label="Date of issue", score=0.7)
    bad = Candidate(raw="EXAMPLE RTO PTY LTD", label=None, score=0.7)
    feats_good = candidate_feature_dict(
        good, field_key="issue_date", field_type="date", known_labels=["Date of issue"]
    )
    feats_bad = candidate_feature_dict(bad, field_key="issue_date", field_type="date")
    assert heuristic_score(feats_good) > heuristic_score(feats_bad)
    winner = rank_candidates(
        "issue_date",
        [bad, good],
        field_type="date",
        known_labels=["Date of issue"],
    )
    assert winner is not None
    assert winner.raw == "21/01/2024"


def test_best_candidate_single_passthrough():
    only = Candidate(raw="ABC123", label="Number", score=0.9)
    assert best_candidate([only], field_key="certificate_number").raw == "ABC123"


def test_issuer_holdout_scaffold_runs():
    from app.eval.issuer_holdout import run_issuer_holdout

    summary = run_issuer_holdout()
    assert summary["mode"] == "issuer_holdout"
    assert "overall_field_exact" in summary
