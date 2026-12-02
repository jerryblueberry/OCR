"""Regression fixtures for near-miss document-type confusion."""

from __future__ import annotations

from app.classifiers.rules_classifier import classify_document


def test_tas_wwcc_not_vehicle_registration() -> None:
    text = (
        "Working with Children Registration Tasmania "
        "Name MAYA CHEN Date of Birth 03 Nov 1994 "
        "Registration Number WWCT-556677 Expiry Date 03 Nov 2029 "
        "Outcome Cleared Issued by Consumer Building and Occupational Services Tasmania"
    )
    result = classify_document(text)
    assert result["document_type"] == "wwcc"
    ranked = {
        c["document_type"]: c["score"] for c in result.get("top_candidate_types") or []
    }
    assert ranked.get("wwcc", 0) > ranked.get("vehicle_registration", 0)


def test_nsw_vehicle_rego_not_wwcc() -> None:
    text = (
        "Certificate of Registration Transport for NSW "
        "Registered operator Priya Shah "
        "Registration number ABC12D "
        "Make MAZDA Model 3 Year 2019 "
        "Registration expiry 15 SEP 2027 "
        "New South Wales"
    )
    result = classify_document(text)
    assert result["document_type"] == "vehicle_registration"
    ranked = {
        c["document_type"]: c["score"] for c in result.get("top_candidate_types") or []
    }
    assert ranked.get("vehicle_registration", 0) > ranked.get("wwcc", 0)


def test_vevo_not_visa_grant() -> None:
    text = (
        "Visa Entitlement Verification Online VEVO "
        "Family name KALUI Given names MWANGI "
        "Visa subclass: 500 Visa grant number 1234567890101 "
        "Visa status In effect Work entitlements Limited hours "
        "Visa expiry 15 MAR 2027"
    )
    result = classify_document(text)
    assert result["document_type"] == "vevo"


def test_vaccination_air_statement() -> None:
    text = (
        "Australian Immunisation Register "
        "Immunisation History Statement "
        "Name Jane Doe Date of birth 12 Aug 1990 "
        "COVID-19 Vaccine Dose 2 Vaccine COMIRNATY "
        "Date given 01 Feb 2022 Issued by Services Australia"
    )
    result = classify_document(text)
    assert result["document_type"] == "vaccination"


def test_insurance_policy_not_vehicle_registration() -> None:
    text = (
        "Comprehensive car insurance Product Disclosure Statement "
        "Policy number POL-998877 "
        "Period of insurance 01 Jan 2026 to 01 Jan 2027 "
        "Type of cover Comprehensive "
        "Vehicle registration ABC 123"
    )
    result = classify_document(text)
    # Prefer insurance when policy language is present.
    assert result["document_type"] in {"insurance_policy", "liability_insurance"}
    assert result["document_type"] != "vehicle_registration"
