"""Smoke tests for vaccination / vevo / vehicle_registration specialised extractors."""

from __future__ import annotations

from app.extractors.dispatch import extract_for_type


def test_vaccination_specialist() -> None:
    text = (
        "Australian Immunisation Register\n"
        "Immunisation History Statement\n"
        "Name Jane Doe\n"
        "Date of birth 12 Aug 1990\n"
        "COVID-19 Vaccine Dose 2\n"
        "Vaccine COMIRNATY\n"
        "Date given 01 Feb 2022\n"
        "Issued by Services Australia\n"
    )
    fields, warnings, status, extras = extract_for_type("vaccination", text, 1)
    assert extras.get("used_specialised") is True
    assert fields["full_name"].value
    assert "Jane" in str(fields["full_name"].value)
    assert fields["dose_number"].value == "2"
    assert fields["vaccine_name"].value and "COMIRNATY" in str(fields["vaccine_name"].value).upper()
    assert fields.get("vaccination_date") and fields["vaccination_date"].value
    assert status in {"completed", "needs_review"}


def test_vevo_specialist() -> None:
    text = (
        "Visa Entitlement Verification Online VEVO\n"
        "Family name KALUI\n"
        "Given names MWANGI\n"
        "Date of birth 01 JAN 1995\n"
        "Visa subclass: 500\n"
        "Visa grant number 1234567890101\n"
        "Visa status In effect\n"
        "Work entitlements Limited hours\n"
        "Visa expiry 15 MAR 2027\n"
    )
    fields, _w, status, extras = extract_for_type("vevo", text, 1)
    assert extras.get("used_specialised") is True
    assert fields["visa_subclass"].value == "500"
    assert fields["document_number"].value or fields.get("visa_grant_number")
    grant = fields.get("visa_grant_number")
    assert grant is None or grant.value == "1234567890101" or fields["document_number"].value
    assert fields["expiry_date"].value
    assert status in {"completed", "needs_review"}


def test_vehicle_registration_specialist() -> None:
    text = (
        "Certificate of Registration Transport for NSW\n"
        "Registered operator Priya Shah\n"
        "Registration number ABC12D\n"
        "Make MAZDA Model 3 Year 2019\n"
        "Registration expiry 15 SEP 2027\n"
        "New South Wales\n"
    )
    fields, _w, status, extras = extract_for_type("vehicle_registration", text, 1)
    assert extras.get("used_specialised") is True
    assert fields["vehicle_registration"].value == "ABC12D"
    assert fields["full_name"].value and "Priya" in str(fields["full_name"].value)
    assert fields["expiry_date"].value
    assert fields["state_or_territory"].value == "NSW"
    assert status in {"completed", "needs_review"}
