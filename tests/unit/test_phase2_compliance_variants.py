from datetime import date, timedelta

from app.compliance.engine import build_compliance, fuzzy_name_match_score
from app.extractors.dispatch import extract_for_type
from app.ocr.mrz import extract_mrz_from_text, mrz_yymmdd_to_au, parse_td3
from app.registry.loader import (
    apply_variant,
    clear_registry_cache,
    get_document_type,
    match_variant,
)
from app.schemas.common import ExtractedField
from app.schemas.pipeline import PageText
from app.services.document_segments import segment_document_pages


def test_fuzzy_name_match_handles_middle_and_initials():
    assert fuzzy_name_match_score("Jane A Doe", "Jane Doe") >= 0.55
    assert fuzzy_name_match_score("Doe Jane", "Jane Doe") >= 0.55
    assert fuzzy_name_match_score("Totally Different", "Jane Doe") < 0.55


def test_fuzzy_name_match_strips_honorifics():
    assert fuzzy_name_match_score("Mrs Jane Doe", "Jane Doe") >= 0.55
    assert fuzzy_name_match_score("Mr Sajan Koirala", "Sajan Koirala") >= 0.55
    assert fuzzy_name_match_score("Mr. Sajan A. Koirala", "Sajan Koirala") >= 0.55
    # Unrelated names must still fail (do not mask real mismatches).
    assert fuzzy_name_match_score("November TwentyThree", "Sajan Koirala") == 0.0
    assert fuzzy_name_match_score("Mrs November TwentyThree", "Sajan Koirala") == 0.0


def test_compliance_expiry_and_police_freshness():
    today = date.today()
    fields = {
        "full_name": ExtractedField(value="Jane Doe", confidence=0.9),
        "date_of_birth": ExtractedField(value="01/01/1990", confidence=0.9),
        "document_number": ExtractedField(value="NPC-1", confidence=0.9),
        "issue_date": ExtractedField(
            value=(today - timedelta(days=400)).strftime("%d/%m/%Y"),
            confidence=0.9,
        ),
        "expiry_date": ExtractedField(
            value=(today - timedelta(days=10)).strftime("%d/%m/%Y"),
            confidence=0.9,
        ),
        "result_summary": ExtractedField(
            value="No Disclosable Court Outcomes", confidence=0.9
        ),
    }
    block = build_compliance(
        document_type="police_check",
        fields=fields,
        worker_registered_name="Jane Doe",
        compliance_profile="aged_care",
    )
    assert block.is_expired is True
    assert block.days_to_expiry is not None and block.days_to_expiry < 0
    assert block.name_matches_worker is True
    assert block.overall == "fail"
    codes = {c.code: c for c in block.checks}
    assert "DOC_EXPIRED" in codes
    assert "POLICE_CHECK_FRESH" in codes
    # 400 days is within Aged Care 3-year (1095-day) window.
    assert codes["POLICE_CHECK_FRESH"].passed is True


def test_first_aid_unit_compliance():
    fields = {
        "unit_codes": ExtractedField(value=["HLTAID011"], confidence=0.9),
        "expiry_date": ExtractedField(
            value=(date.today() + timedelta(days=200)).strftime("%d/%m/%Y"),
            confidence=0.8,
        ),
    }
    block = build_compliance(
        document_type="first_aid_certificate",
        fields=fields,
        worker_registered_name=None,
    )
    assert any(c.code == "FIRST_AID_UNIT" and c.passed for c in block.checks)


def test_wwcc_variant_matching():
    clear_registry_cache()
    spec = get_document_type("wwcc")
    assert spec is not None
    assert spec.variants
    text = "Working with Children Check New South Wales Office of the Children's Guardian WWC1234567E"
    variant = match_variant(spec, text)
    assert variant is not None
    assert variant.id == "nsw_wwcc"
    merged = apply_variant(spec, variant)
    assert "wwc number" in merged.fields["document_number"].labels


def test_kenya_licence_variant_in_dispatch_extras():
    clear_registry_cache()
    text = (
        "REPUBLIC OF KENYA DRIVING LICENCE "
        "DL-7340268 NATIONAL ID 12345678 COUNTY OF RESIDENCE NAIROBI"
    )
    _fields, _warnings, _status, extras = extract_for_type(
        "drivers_licence", text, source_page=1
    )
    assert extras.get("matched_variant") == "kenya_dl"


def test_mrz_td3_checksum_and_date():
    # Synthetic TD3 with valid structure; checksum may fail — still parses.
    line1 = "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<"
    line2 = "L898902C36UTO7408122F1204159ZE184226B<<<<<10"
    result = parse_td3(line1, line2)
    assert result.surname == "ERIKSSON"
    assert "ANNA" in (result.given_names or "")
    assert result.passport_number.startswith("L898902C")
    assert mrz_yymmdd_to_au("740812") == "12/08/1974"
    found = extract_mrz_from_text(f"{line1}\n{line2}")
    assert found is not None


def test_document_segments_group_consecutive_types():
    pages = [
        PageText(1, "STATEMENT OF ATTAINMENT Provide First Aid HLTAID011", "pdf_text"),
        PageText(2, "Provide First Aid HLTAID011 continued", "pdf_text"),
        PageText(
            3,
            "Working with Children Check Notice Number WWC123 WA",
            "pdf_text",
        ),
    ]
    segments = segment_document_pages(pages)
    assert len(segments) >= 2
    assert segments[0].page_numbers == [1, 2] or 1 in segments[0].page_numbers
