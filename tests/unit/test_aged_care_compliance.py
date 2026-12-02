"""Aged Care Worker Screening Guidance (v2.0) compliance alignment."""

from __future__ import annotations

from datetime import date, timedelta

from app.classifiers.rules_classifier import classify_document
from app.compliance.engine import build_compliance
from app.extractors.dispatch import extract_for_type
from app.registry.loader import clear_registry_cache, get_document_type, match_variant
from app.schemas.common import ExtractedField


def _f(value: object, conf: float = 0.9) -> ExtractedField:
    return ExtractedField(value=value, confidence=conf)


def test_police_fresh_within_three_years_passes_aged_care() -> None:
    today = date.today()
    fields = {
        "full_name": _f("Jane Doe"),
        "date_of_birth": _f((today.replace(year=today.year - 30)).strftime("%d/%m/%Y")),
        "document_number": _f("NPC-123456"),
        "issue_date": _f((today - timedelta(days=400)).strftime("%d/%m/%Y")),
        "result_summary": _f("No Disclosable Court Outcomes"),
    }
    block = build_compliance(
        document_type="police_check",
        fields=fields,
        worker_registered_name="Jane Doe",
        compliance_profile="aged_care",
    )
    fresh = next(c for c in block.checks if c.code == "POLICE_CHECK_FRESH")
    assert fresh.passed is True
    assert block.overall in {"pass", "review"}


def test_police_fresh_over_three_years_fails_aged_care() -> None:
    today = date.today()
    fields = {
        "full_name": _f("Jane Doe"),
        "date_of_birth": _f("01/01/1990"),
        "document_number": _f("NPC-123456"),
        "issue_date": _f((today - timedelta(days=1200)).strftime("%d/%m/%Y")),
        "result_summary": _f("No Disclosable Court Outcomes"),
    }
    block = build_compliance(
        document_type="police_check",
        fields=fields,
        worker_registered_name="Jane Doe",
        compliance_profile="aged_care",
    )
    fresh = next(c for c in block.checks if c.code == "POLICE_CHECK_FRESH")
    assert fresh.passed is False
    assert block.overall == "fail"


def test_police_disclosable_outcomes_review_not_auto_fail_employment() -> None:
    today = date.today()
    fields = {
        "full_name": _f("Sam Disclosed"),
        "date_of_birth": _f("01/01/1990"),
        "document_number": _f("NPC-999"),
        "issue_date": _f((today - timedelta(days=30)).strftime("%d/%m/%Y")),
        "result_summary": _f("Disclosable Court Outcomes: assault charge listed"),
    }
    block = build_compliance(
        document_type="police_check",
        fields=fields,
        worker_registered_name="Sam Disclosed",
        compliance_profile="aged_care",
    )
    codes = {c.code: c for c in block.checks}
    assert "POLICE_DISCLOSABLE_OUTCOMES" in codes
    assert codes["POLICE_DISCLOSABLE_OUTCOMES"].passed is False
    assert codes["POLICE_DISCLOSABLE_OUTCOMES"].severity == "warn"
    assert block.overall == "review"


def test_ndis_clearance_in_date_and_id() -> None:
    today = date.today()
    fields = {
        "full_name": _f("Alex Worker"),
        "worker_screening_id": _f("NDIS-998877"),
        "status_outcome": _f("Cleared"),
        "expiry_date": _f((today + timedelta(days=400)).strftime("%d/%m/%Y")),
    }
    block = build_compliance(
        document_type="ndis_worker_screening",
        fields=fields,
        worker_registered_name="Alex Worker",
        compliance_profile="aged_care",
    )
    by_code = {c.code: c for c in block.checks}
    assert by_code["NDIS_ID_PRESENT"].passed is True
    assert by_code["NDIS_STATUS_CLEARANCE"].passed is True
    assert by_code["NDIS_CLEARANCE_IN_DATE"].passed is True


def test_ndis_excluded_fails() -> None:
    today = date.today()
    fields = {
        "full_name": _f("Casey Excluded"),
        "worker_screening_id": _f("NDIS-445566"),
        "status_outcome": _f("Excluded"),
        "expiry_date": _f((today + timedelta(days=400)).strftime("%d/%m/%Y")),
    }
    block = build_compliance(
        document_type="ndis_worker_screening",
        fields=fields,
        worker_registered_name="Casey Excluded",
        compliance_profile="aged_care",
    )
    status = next(c for c in block.checks if c.code == "NDIS_STATUS_CLEARANCE")
    assert status.passed is False
    assert block.overall == "fail"


def test_statutory_declaration_extract_and_classify() -> None:
    clear_registry_cache()
    text = (
        "Commonwealth of Australia Statutory Declaration "
        "I, Jane Declarant, solemnly and sincerely declare that I have never been "
        "convicted of the precluding offences and my police certificate is pending. "
        "Declared at Sydney on 15 March 2026 Before me Alex Witness"
    )
    assert classify_document(text)["document_type"] == "statutory_declaration"
    fields, _w, status, extras = extract_for_type("statutory_declaration", text, 1)
    assert extras.get("used_specialised") is True
    assert fields["full_name"].value and "Jane" in str(fields["full_name"].value)
    assert fields.get("declaration_date") and fields["declaration_date"].value
    block = build_compliance(
        document_type="statutory_declaration",
        fields=fields,
        worker_registered_name="Jane Declarant",
        compliance_profile="aged_care",
    )
    assert any(c.code == "STAT_DEC_PROVIDER_REVIEW" for c in block.checks)
    assert status in {"completed", "needs_review"}


def test_sa_aged_care_sector_employment_variant() -> None:
    clear_registry_cache()
    spec = get_document_type("police_check")
    assert spec is not None
    text = (
        "Aged Care Sector Employment Check South Australia "
        "Applicant Name Riley Parker Check Number ACE-778899"
    )
    variant = match_variant(spec, text)
    assert variant is not None
    assert variant.id == "sa_aged_care_sector_employment_check"
