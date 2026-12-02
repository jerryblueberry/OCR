"""Phase 0.14: grounding, photo quality, eval safety metrics."""

from __future__ import annotations

import numpy as np

from app.eval.metrics import (
    FieldOutcome,
    SampleResult,
    aggregate,
    wrong_completed_rate,
)
from app.extractors.grounding import apply_global_grounding, is_grounded
from app.ocr.photo_quality import assess_gray
from app.schemas.common import ExtractedField
from app.validators.common import decide_status, run_validators


def test_grounding_accepts_tokens_in_text():
    assert is_grounded("Jane Doe", "name jane doe passport")
    assert not is_grounded("Totally Fake", "name jane doe passport")


def test_global_grounding_nulls_ungrounded():
    fields = {
        "full_name": ExtractedField(value="Jane Doe", confidence=0.9, source="ocr"),
        "fake": ExtractedField(value="Not In Document", confidence=0.9, source="ocr"),
        "expiry_date": ExtractedField(
            value="15/03/2027",
            raw_text="derived",
            confidence=0.5,
            source="ocr",
            derived=True,
        ),
    }
    out, warnings = apply_global_grounding(
        fields, "Certificate Jane Doe Date of issue 15 March 2024"
    )
    assert out["full_name"].value == "Jane Doe"
    assert out["fake"].value is None
    assert out["expiry_date"].value == "15/03/2027"  # derived skipped
    assert any(w.code == "UNGROUNDED_VALUE" for w in warnings)


def test_photo_quality_flags_tiny_blurry(monkeypatch):
    monkeypatch.setattr("app.ocr.photo_quality.settings.ENABLE_PHOTO_QUALITY_GATE", True)
    monkeypatch.setattr("app.ocr.photo_quality.settings.PHOTO_MIN_LONG_SIDE", 800)
    monkeypatch.setattr("app.ocr.photo_quality.settings.PHOTO_BLUR_VARIANCE_MIN", 200.0)
    gray = np.full((100, 120), 128, dtype=np.uint8)
    report = assess_gray(gray)
    codes = {i.code for i in report.issues}
    assert "RETAKE_PHOTO" in codes
    assert "LOW_RES" in codes or "BLURRY" in codes


def test_decide_status_blocks_ungrounded():
    from app.schemas.common import WarningItem

    fields = {"full_name": ExtractedField(value="X", confidence=0.9)}
    status = decide_status(
        fields,
        [WarningItem(code="UNGROUNDED_VALUE", field="full_name", message="x")],
        required_keys=["full_name"],
        confidence_threshold=0.8,
    )
    assert status == "needs_review"


def test_always_on_future_issue_date():
    fields = {
        "issue_date": ExtractedField(value="01/01/2099", confidence=0.9),
        "expiry_date": ExtractedField(value="01/01/2100", confidence=0.9),
    }
    warnings = run_validators(fields, [], required_keys=[])
    assert any(w.code == "DATE_INVALID" for w in warnings)


def test_wrong_completed_metric():
    results = [
        SampleResult(
            document_type="wwcc",
            classification_ok=True,
            extraction_status="completed",
            quality="synthetic",
            fields=[
                FieldOutcome("a", exact=False, missing=False, wrong=True, confidence=0.9),
                FieldOutcome("b", exact=True, missing=False, wrong=False, confidence=0.9),
            ],
        )
    ]
    stats = aggregate(results)
    assert wrong_completed_rate(stats) == 0.5


def test_privacy_guard_blocks_prod_field_values(monkeypatch):
    monkeypatch.setattr("app.main.settings.APP_ENV", "production")
    monkeypatch.setattr("app.main.settings.LOG_FIELD_VALUES", True)
    from app.main import _enforce_privacy_settings
    import pytest

    with pytest.raises(RuntimeError, match="LOG_FIELD_VALUES"):
        _enforce_privacy_settings()


def test_prod_guard_rejects_default_or_short_api_key(monkeypatch):
    import pytest

    from app.main import _enforce_privacy_settings

    monkeypatch.setattr("app.main.settings.APP_ENV", "production")
    monkeypatch.setattr("app.main.settings.LOG_FIELD_VALUES", False)
    for weak in ("development-secret", "", "short-key"):
        monkeypatch.setattr("app.main.settings.INTERNAL_API_KEY", weak)
        with pytest.raises(RuntimeError, match="INTERNAL_API_KEY"):
            _enforce_privacy_settings()


def test_prod_guard_accepts_strong_api_key(monkeypatch):
    from app.main import _enforce_privacy_settings

    monkeypatch.setattr("app.main.settings.APP_ENV", "production")
    monkeypatch.setattr("app.main.settings.LOG_FIELD_VALUES", False)
    monkeypatch.setattr("app.main.settings.INTERNAL_API_KEY", "x" * 32)
    _enforce_privacy_settings()  # does not raise


def test_dev_guard_allows_default_api_key(monkeypatch):
    from app.main import _enforce_privacy_settings

    monkeypatch.setattr("app.main.settings.APP_ENV", "development")
    monkeypatch.setattr("app.main.settings.INTERNAL_API_KEY", "development-secret")
    _enforce_privacy_settings()  # local dev unchanged
