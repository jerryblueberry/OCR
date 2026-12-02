"""Frontend-facing user_message / issues enrichment."""

from __future__ import annotations

from datetime import date, timedelta

from app.compliance.engine import build_compliance
from app.messaging.user_messages import (
    enrich_extraction_response,
    name_mismatch_user_message,
    user_message_for,
)
from app.schemas.common import (
    DocumentExtractionResponse,
    ExtractedField,
    WarningItem,
)


def test_catalog_has_friendly_copy() -> None:
    msg = user_message_for("EXPIRED")
    assert "expired" in msg.lower()
    assert "EXPIRED" not in msg


def test_local_llm_codes_have_friendly_copy() -> None:
    for code in (
        "LOCAL_LLM_CANDIDATE",
        "LOCAL_LLM_UNAVAILABLE",
        "LOCAL_LLM_TIMEOUT",
        "LOCAL_LLM_UNGROUNDED",
        "LOCAL_LLM_BUSY",
        "LOCAL_LLM_INVALID_OUTPUT",
    ):
        msg = user_message_for(code)
        assert msg
        assert code not in msg
        assert "PII" not in msg


def test_response_issues_include_user_messages() -> None:
    today = date.today()
    fields = {
        "full_name": ExtractedField(value="Jane Doe", confidence=0.9),
        "document_number": ExtractedField(value="NPC-1", confidence=0.9),
        "date_of_birth": ExtractedField(value="01/01/1990", confidence=0.9),
        "issue_date": ExtractedField(
            value=(today - timedelta(days=1200)).strftime("%d/%m/%Y"),
            confidence=0.9,
        ),
        "result_summary": ExtractedField(
            value="No Disclosable Court Outcomes", confidence=0.9
        ),
    }
    compliance = build_compliance(
        document_type="police_check",
        fields=fields,
        worker_registered_name="Jane Doe",
        compliance_profile="aged_care",
    )
    raw = DocumentExtractionResponse(
        document_id="test",
        document_type="police_check",
        document_title_detected=None,
        classification_confidence=0.9,
        extraction_status="needs_review",
        fields=fields,
        warnings=[
            WarningItem(code="FIELD_MISSING", field="address", message="missing"),
        ],
        compliance=compliance,
    )
    enriched = enrich_extraction_response(raw)
    assert enriched.status_user_message
    assert enriched.warnings[0].user_message
    assert enriched.warnings[0].severity == "warn"
    assert enriched.compliance is not None
    assert enriched.compliance.user_summary
    assert any(c.user_message for c in enriched.compliance.checks)
    assert enriched.issues
    assert any(i.code == "POLICE_CHECK_FRESH" for i in enriched.issues)
    assert all(i.user_message for i in enriched.issues)


def test_meta_warnings_excluded_from_issues() -> None:
    raw = DocumentExtractionResponse(
        document_id="meta",
        document_type="wwcc",
        extraction_status="needs_review",
        fields={},
        warnings=[
            WarningItem(code="TEXT_SOURCE", message="ocr"),
            WarningItem(code="PAGES", message="1"),
            WarningItem(code="HINT_MISMATCH", message="hint"),
            WarningItem(code="DATE_UNPARSEABLE", field="issue_date", message="bad"),
        ],
    )
    enriched = enrich_extraction_response(raw)
    codes = {i.code for i in enriched.issues}
    assert "TEXT_SOURCE" not in codes
    assert "PAGES" not in codes
    assert "HINT_MISMATCH" in codes
    date_issue = next(i for i in enriched.issues if i.code == "DATE_UNPARSEABLE")
    assert "parsed" in (date_issue.user_message or "").lower()


def test_name_mismatch_user_message_score_aware() -> None:
    different = name_mismatch_user_message(0.0)
    near = name_mismatch_user_message(0.4)
    assert "look different" in different.lower()
    assert "mr/mrs" in near.lower() or "middle names" in near.lower()
    assert different != near


def test_enrich_name_mismatch_uses_score() -> None:
    fields = {
        "full_name": ExtractedField(value="Sajan Koirala", confidence=0.9),
    }
    compliance = build_compliance(
        document_type="wwcc",
        fields=fields,
        worker_registered_name="November TwentyThree",
        name_match_score=0.0,
    )
    raw = DocumentExtractionResponse(
        document_id="test-name",
        document_type="wwcc",
        extraction_status="needs_review",
        fields=fields,
        name_match_score=0.0,
        warnings=[
            WarningItem(
                code="NAME_MISMATCH",
                field="full_name",
                message="Extracted name does not match worker registered name",
            )
        ],
        compliance=compliance,
    )
    enriched = enrich_extraction_response(raw)
    assert "look different" in (enriched.warnings[0].user_message or "").lower()
    name_check = next(
        c for c in (enriched.compliance.checks if enriched.compliance else [])
        if c.code == "NAME_MATCHES_WORKER"
    )
    assert not name_check.passed
    assert "look different" in (name_check.user_message or "").lower()
