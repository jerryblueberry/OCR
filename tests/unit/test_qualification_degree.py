"""Education / qualification degree title extraction + noisy OCR fallback."""

from __future__ import annotations

from app.extractors.dispatch import extract_for_type
from app.extractors.qualification import (
    find_degree_level,
    find_degree_title,
    looks_like_qualification_title,
)
from app.host_contract.projection import project_fields_for_host
from app.ocr.text_quality import ocr_needs_fallback, ocr_text_noise_ratio
from app.registry.loader import clear_registry_cache


UCSI_RAPID = """
UCSI University
Sajan Koirala
HAVING COMPLETED THE REQUIRED COURSES OF STUDY AND
HAVING COMPLIED WITH ALL OTHER REQUIREMENTS OF
UCSI UNIVERSITY IS HEREBY CONFERRED
Bachelor of Computer Science (Honours)
with Second Class Honours (Lower Division)
IN TESTIMONY WHEREOF WE HAVE AFFIXED OUR SIGNATURES
AND THE SEAL OF UCSI UNIVERSITY
22 November 2024
No 63290
Registrar
"""

UCSI_GLUED = """
UCSIUniversity
Sajan Koirala
HAVINGCOMPLETEDTHE REQUIRED COURSESOF STUDY AND
UCSIUNIVERSITYISHEREBYCONFERRED
BachelorofComputerScience(Honours)
withSecondClassHonours(Lower Division)
22ndNovember2024
No63290
"""

NOISY_TESS = """
\\.. , er |
S UCSI University S|
|S] HAVING COMPLETED THE REQUIRED COURSES OF STUDY AND |S |
S HAVING COMPLIED WITH ALL OTHER REQUIREMENTS OF S
iS CS| UNIVERSITY IS HEREBY CONFERRED |S}
NY with Second Class Honours (Lower Division) |$|
1S] new ba emvonee peat oS CE Oey |S|
(S| |S|
IS] S|
Si IN TESTIMONY WHERFOF WE HAVE AFFIXED OUR SIGNATURES \\S|
NI AND THE SEAL OF UCSI UNIVERSITY S
S Mhutifledot 22 November 2024 S|
s ae No 63290 S |
"""


def setup_function() -> None:
    clear_registry_cache()


def test_find_degree_title_bachelor():
    title = find_degree_title(UCSI_RAPID)
    assert title == "Bachelor of Computer Science (Honours)"
    assert find_degree_level(UCSI_RAPID, title) == "Bachelor"


def test_find_degree_title_glued_ocr():
    title = find_degree_title(UCSI_GLUED)
    assert title is not None
    assert title.startswith("Bachelor of Computer Science")
    assert "Honours" in title
    assert find_degree_level(UCSI_GLUED, title) == "Bachelor"


def test_find_degree_title_master_and_vet():
    assert find_degree_title("Conferred Master of Social Work") == "Master of Social Work"
    text = "Awarded Certificate III in Individual Support CHC33021"
    title = find_degree_title(text)
    assert title is not None
    assert title.startswith("Certificate III in Individual Support")
    level = find_degree_level(text, title)
    assert level is not None
    assert level.startswith("Certificate")


def test_reject_junk_title():
    assert looks_like_qualification_title("S") is False
    assert looks_like_qualification_title("S}") is False
    assert looks_like_qualification_title("HAVING COMPLETED THE REQUIRED COURSES") is False
    assert looks_like_qualification_title("Bachelor of Nursing") is True


def test_noisy_ocr_triggers_fallback():
    assert ocr_text_noise_ratio(NOISY_TESS) >= 0.25
    assert ocr_needs_fallback(NOISY_TESS, 0.61) is True
    assert ocr_needs_fallback(UCSI_RAPID, 0.93) is False


def test_extract_ucsi_degree_and_host_projection():
    fields, warnings, status, extras = extract_for_type(
        "qualification_certificate", UCSI_RAPID, 1
    )
    assert fields["qualification_title"].value == "Bachelor of Computer Science (Honours)"
    assert fields["degree_level"].value == "Bachelor"
    assert fields["full_name"].value is not None
    assert "Sajan" in str(fields["full_name"].value)
    assert fields["issue_date"].value == "22/11/2024"
    assert fields["issuing_body"].value is not None
    assert "UCSI" in str(fields["issuing_body"].value)

    projected, proj_warnings, _ = project_fields_for_host(
        document_type="qualification_certificate",
        internal_fields=fields,
        target_fields=["degree"],
    )
    assert projected["degree"].value == ["Bachelor of Computer Science (Honours)"]


def test_extract_glued_ocr_degree_exact():
    fields, warnings, status, extras = extract_for_type(
        "qualification_certificate", UCSI_GLUED, 1
    )
    title = str(fields["qualification_title"].value)
    assert title.startswith("Bachelor of Computer Science")
    projected, _, _ = project_fields_for_host(
        document_type="qualification_certificate",
        internal_fields=fields,
        target_fields=["degree"],
    )
    assert projected["degree"].value is not None
    assert projected["degree"].value[0].startswith("Bachelor of Computer Science")


def test_host_degree_rejects_single_letter():
    from app.schemas.common import ExtractedField

    projected, warnings, _ = project_fields_for_host(
        document_type="qualification_certificate",
        internal_fields={
            "qualification_title": ExtractedField(value="S", confidence=0.9),
        },
        target_fields=["degree"],
    )
    assert projected["degree"].value is None
    assert any(w.code == "FIELD_MISSING" for w in warnings)


def test_extract_rejects_single_letter_title_from_noisy_text():
    fields, warnings, status, extras = extract_for_type(
        "qualification_certificate", NOISY_TESS, 1
    )
    title = fields.get("qualification_title")
    if title and title.value is not None:
        assert looks_like_qualification_title(title.value)
        assert str(title.value).strip() not in {"S", "S}"}
    else:
        assert title is None or title.value is None
        assert status == "needs_review"
