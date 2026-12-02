from app.extractors.drivers_licence import extract_drivers_licence_fields
from app.normalisers.dates import normalise_date


def test_dot_date_normalisation():
    iso, _ = normalise_date("27.02.2026")
    assert iso == "27/02/2026"


def test_kenya_licence_extraction():
    text = (
        "DRIVING LICENCE REPUBLIC OF KENYA SURNAME KALUI "
        "OTHER NAMES GRACE MWANGI NATIONAL ID-No Nic 30158427 "
        "DL-7340268 DATE OF ISSUE DATE OF EXPIRY "
        "COUNTY OF RESIDENCE 27.02.2023 27.02.2026 UASIN GISHU "
        "DATE OF BIRTH 14.03.1990 SEX FEMALE BLOOD GROUP B+"
    )
    fields, warnings = extract_drivers_licence_fields(text)
    assert fields["country"].value == "Kenya"
    assert fields["full_name"].value == "Grace Mwangi Kalui"
    assert fields["date_of_birth"].value == "14/03/1990"
    assert fields["document_number"].value == "DL-7340268"
    assert fields["national_id_number"].value == "30158427"
    assert fields["blood_group"].value == "B+"
    assert fields["gender"].value == "FEMALE"
    assert fields["issue_date"].value == "27/02/2023"
    assert fields["expiry_date"].value == "27/02/2026"
    assert fields["county_or_region"].value == "Uasin Gishu"
    assert fields["state_or_territory"].value is None
    assert not any(w.field == "date_of_birth" for w in warnings)


def test_australia_licence_extraction():
    text = (
        "Driver Licence New South Wales Name JORDAN DRIVER "
        "Date of Birth 09 Sep 1995 Licence Number 12345678 "
        "Licence Class C Date of Expiry 09 Sep 2028 Conditions None"
    )
    fields, _ = extract_drivers_licence_fields(text)
    assert fields["country"].value == "Australia"
    assert fields["full_name"].value == "Jordan Driver"
    assert fields["document_number"].value == "12345678"
    assert fields["licence_class"].value == "C"
    assert fields["date_of_birth"].value == "09/09/1995"
    assert fields["expiry_date"].value == "09/09/2028"
    assert fields["state_or_territory"].value == "NSW"
    assert fields["conditions"].value == "None"
    assert fields["issuing_body"].value == "Transport for NSW"


def test_uk_licence_stub_sets_country_without_au_state():
    text = (
        "UNITED KINGDOM DRIVING LICENCE DVLA "
        "Name JANE CITIZEN Licence Number SMITH901234AB9CD "
        "Date of Birth 01 Jan 1990 Date of Expiry 01 Jan 2030"
    )
    fields, _ = extract_drivers_licence_fields(text)
    assert fields["country"].value == "United Kingdom"
    assert fields["state_or_territory"].value is None
    assert fields["issuing_body"].value == "DVLA"
    assert fields["full_name"].value == "Jane Citizen"
    assert fields["document_number"].value == "SMITH901234AB9CD"
    assert fields["expiry_date"].value == "01/01/2030"


def test_kenya_sets_issuing_body_ntsa():
    text = (
        "DRIVING LICENCE REPUBLIC OF KENYA NTSA SURNAME KALUI "
        "OTHER NAMES GRACE MWANGI NATIONAL ID-No 30158427 "
        "DL-7340268 DATE OF BIRTH 14.03.1990 "
        "DATE OF ISSUE 27.02.2023 DATE OF EXPIRY 27.02.2026 "
        "COUNTY OF RESIDENCE UASIN GISHU SEX FEMALE"
    )
    fields, _ = extract_drivers_licence_fields(text)
    assert fields["country"].value == "Kenya"
    assert fields["issuing_body"].value == "NTSA"
    assert fields["document_number"].value == "DL-7340268"
