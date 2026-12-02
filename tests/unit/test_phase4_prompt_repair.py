"""Phase 4: type hints, evidence strength, repair key selection."""

from __future__ import annotations

from app.extractors.base import field
from app.llm.prompts.candidate_extraction import (
    build_candidate_prompt,
    evidence_supports_value,
    type_hint_for,
)
from app.llm.repair import repair_field_keys
from app.schemas.common import WarningItem


def test_type_hint_insurance():
    assert type_hint_for("insurance_policy")
    prompt = build_candidate_prompt(
        document_id="d1",
        document_type="insurance_policy",
        ocr_text="Policy number ABC",
        allowed_fields=["policy_number"],
        max_input_chars=2000,
    )
    assert "policy number" in prompt.lower()
    assert "Document-type guidance" in prompt


def test_evidence_supports_value():
    assert evidence_supports_value("Jane Citizen", "Policyholder Jane Citizen")
    assert not evidence_supports_value("Jane Citizen", "xyz")
    assert not evidence_supports_value("Jane", "ab")


def test_repair_field_keys():
    fields = {
        "full_name": field("Bad"),
        "expiry_date": field(None),
        "issue_date": field("27/02/2023"),
    }
    warnings = [
        WarningItem(code="UNGROUNDED_VALUE", field="full_name", message="x"),
        WarningItem(code="DATE_UNPARSEABLE", field="expiry_date", message="x"),
        WarningItem(code="DATE_UNPARSEABLE", field="issue_date", message="x"),
        WarningItem(code="EXPIRED", field="expiry_date", message="x"),
    ]
    keys = repair_field_keys(warnings, fields)
    # Ungrounded always; empty DATE_*; skip DATE_* when value already recovered.
    assert keys == ["full_name", "expiry_date"]
    assert "issue_date" not in keys
