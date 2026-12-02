from app.classifiers.rules_classifier import classify_document
from app.extractors.first_aid import extract_first_aid_fields


SAMPLE = """
STATEMENT OF ATTAINMENT
This is to certify that JANE CITIZEN has attained
Provide First Aid HLTAID011
Date of issue 15 March 2024
Registered Training Organisation Example RTO
RTO Code 12345
"""


def test_classify_first_aid():
    result = classify_document(SAMPLE)
    assert result["document_type"] == "first_aid_certificate"


def test_extract_first_aid():
    fields, warnings = extract_first_aid_fields(SAMPLE)
    assert fields["full_name"].value == "Jane Citizen"
    assert fields["unit_codes"].value == ["HLTAID011"]
    assert fields["issue_date"].value == "15/03/2024"
    assert fields["expiry_date"].value == "15/03/2027"
    assert fields["expiry_date"].derived is True
    assert any(w.code == "EXPIRY_DERIVED" for w in warnings)
