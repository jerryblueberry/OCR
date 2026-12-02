from app.classifiers.rules_classifier import classify_document
from app.extractors.discovery import discover_essentials
from app.extractors.dispatch import extract_for_type
from app.registry.loader import clear_registry_cache


def test_classifier_returns_top_candidates():
    clear_registry_cache()
    text = (
        "NDIS Worker Screening Check Clearance Applicant Name ALEX WORKER "
        "Clearance Number NDIS-998877 Status Cleared Valid Until 01 Feb 2029"
    )
    result = classify_document(text, None)
    assert result["document_type"] == "ndis_worker_screening"
    assert result["top_candidate_types"]
    assert result["top_candidate_types"][0]["document_type"] == "ndis_worker_screening"
    assert result["top_candidate_types"][0]["score"] >= 4


def test_unknown_document_still_extracts_essentials():
    clear_registry_cache()
    text = (
        "Certificate of Attendance This certifies that JANE EXAMPLE completed "
        "Workplace Safety Induction Completion Date 15 January 2026 "
        "Reference Number WSI-998877 Issued in Western Australia"
    )
    classification = classify_document(text, None)
    # May be unknown or weakly matched; extraction must still yield value.
    fields, warnings, status, extras = extract_for_type(
        classification["document_type"]
        if classification["document_type"] != "unknown"
        else "unknown",
        text,
        source_page=1,
    )
    # Force unknown path explicitly as well
    fields_u, warnings_u, status_u, extras_u = extract_for_type(
        "unknown", text, source_page=1
    )
    assert status_u == "needs_review"
    assert fields_u.get("full_name") and fields_u["full_name"].value == "Jane Example"
    assert fields_u.get("issue_date") and fields_u["issue_date"].value == "15/01/2026"
    assert fields_u.get("document_number") and "WSI998877" in str(
        fields_u["document_number"].value
    )
    assert extras_u.get("dates")
    assert extras_u.get("candidate_names")
    assert any(w.code == "UNKNOWN_DOCUMENT_TYPE" for w in warnings_u)
    assert status in {"completed", "needs_review"}
    assert fields or extras


def test_discovery_fills_gaps_without_overwriting():
    clear_registry_cache()
    text = (
        "National Police Certificate Applicant Name TAYLOR CHECK "
        "Date of Birth 03 Mar 1988 Certificate Number NPC-445566 "
        "Result No Disclosable Court Outcomes Date of Issue 10 Apr 2027 "
        "Issued by Australian Criminal Intelligence Commission"
    )
    fields, _warnings, status, extras = extract_for_type(
        "police_check", text, source_page=1
    )
    assert fields["full_name"].value == "Taylor Check"
    assert fields["document_number"].value == "NPC445566"
    # Discovery extras present even for known types
    assert "dates" in extras
    assert status in {"completed", "needs_review"}


def test_discover_essentials_roles():
    text = "Date of Birth 14 March 1990 Expiry Date 27 February 2029 Name ALEX WORKER"
    fields, extras = discover_essentials(text)
    roles = {d["role"] for d in extras["dates"]}
    assert "dob" in roles
    assert "expiry" in roles
    assert fields["date_of_birth"].value == "14/03/1990"
    assert fields["expiry_date"].value == "27/02/2029"
