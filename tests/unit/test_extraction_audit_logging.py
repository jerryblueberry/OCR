"""Extraction audit logging — consistent type/field trail."""

from __future__ import annotations

import logging

from app.core.logging import log_extraction_audit
from app.schemas.common import ExtractedField


def test_audit_logs_fields_without_values_by_default(caplog, monkeypatch):
    monkeypatch.setattr("app.core.logging.settings.LOG_EXTRACTION_AUDIT", True)
    monkeypatch.setattr("app.core.logging.settings.LOG_FIELD_VALUES", False)
    fields = {
        "full_name": ExtractedField(value="Jane Doe", confidence=0.9, source="ocr"),
        "issue_date": ExtractedField(value=None, confidence=None),
    }
    logger = logging.getLogger("test.audit")
    with caplog.at_level(logging.INFO, logger="test.audit"):
        log_extraction_audit(
            logger,
            document_id="doc-1",
            document_type="first_aid_certificate",
            status="needs_review",
            text_source="ocr",
            fields=fields,
            warnings=[],
            classification_confidence=0.9,
        )
    text = "\n".join(r.message for r in caplog.records)
    assert "extraction_audit" in text
    assert "type=first_aid_certificate" in text
    assert "key=full_name" in text
    assert "present=True" in text or "present=true" in text
    assert "Jane Doe" not in text


def test_audit_logs_values_when_enabled(caplog, monkeypatch):
    monkeypatch.setattr("app.core.logging.settings.LOG_EXTRACTION_AUDIT", True)
    monkeypatch.setattr("app.core.logging.settings.LOG_FIELD_VALUES", True)
    fields = {
        "full_name": ExtractedField(value="Jane Doe", confidence=0.9, source="ocr"),
    }
    logger = logging.getLogger("test.audit.values")
    with caplog.at_level(logging.INFO, logger="test.audit.values"):
        log_extraction_audit(
            logger,
            document_id="doc-2",
            document_type="wwcc",
            status="completed",
            text_source="pdf_text",
            fields=fields,
        )
    text = "\n".join(r.message for r in caplog.records)
    assert "value=Jane Doe" in text
