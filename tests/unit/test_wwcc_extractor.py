from app.classifiers.rules_classifier import classify_document
from app.extractors.wwcc import extract_wwcc_fields


SAMPLE_OCR = (
    "Working with Children Check SIGNATURE = NAME JANE CITIZEN KALUI "
    "DATE OF BIRTH 14 Mar 1990 WESTERN AUSTRALIA "
    "NOTICE NUMBER 4208012 EXPIRY DAT 08 Jan 2027"
)


def test_classify_wwcc():
    result = classify_document(SAMPLE_OCR)
    assert result["document_type"] == "wwcc"
    assert result["score"] >= 4


def test_extract_wwcc_fields():
    fields, _warnings = extract_wwcc_fields(SAMPLE_OCR, source_page=1)
    assert fields["full_name"].value == "Jane Citizen Kalui"
    assert fields["date_of_birth"].value == "14/03/1990"
    assert fields["document_number"].value == "4208012"
    assert fields["expiry_date"].value == "08/01/2027"
    assert fields["state_or_territory"].value == "WA"
    assert fields["country"].value == "Australia"
    assert fields["issue_date"].value is None
