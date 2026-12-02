from app.extractors.liability_insurance import extract_liability_insurance_fields
from app.extractors.dispatch import extract_for_type
from app.registry.loader import clear_registry_cache


def test_certificate_of_currency_fields():
    text = (
        "Certificate of Currency\n"
        "Public Liability and Professional Indemnity\n"
        "Insured Jane Doe Trading\n"
        "Policy number PL-998877\n"
        "Period of Insurance From 01 Jul 2025 To 01 Jul 2026\n"
        "Limit of Indemnity $20,000,000\n"
        "Insurer Example Underwriting Agency\n"
    )
    fields, _ = extract_liability_insurance_fields(text)
    assert fields["policy_number"].value == "PL998877"
    assert fields["expiry_date"].value == "01/07/2026"
    assert fields["issue_date"].value == "01/07/2025"
    assert fields["cover_type"].value == "Public liability and professional indemnity"
    assert fields["liability_limit"].value == "$20000000"
    assert fields["issuing_body"].value
    assert fields["country"].value == "Australia"


def test_liability_specialised_in_dispatch():
    clear_registry_cache()
    text = (
        "Certificate of Currency Combined Liability "
        "Policy number COC-445566 "
        "Period of insurance 15 Aug 2025 to 15 Aug 2026 "
        "Limit of Indemnity $10,000,000 Insurer QBE"
    )
    fields, _warnings, status, extras = extract_for_type(
        "liability_insurance", text, source_page=1
    )
    assert extras.get("used_specialised") is True
    assert fields["policy_number"].value == "COC445566"
    assert fields["cover_type"].value == "Combined liability"
    assert fields["expiry_date"].value == "15/08/2026"
    assert status in {"completed", "needs_review"}
