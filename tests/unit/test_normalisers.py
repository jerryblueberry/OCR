from app.normalisers.dates import normalise_date
from app.normalisers.enums import normalise_state_or_territory
from app.normalisers.names import normalise_person_name, strip_person_honorifics
from app.normalisers.numbers import normalise_unit_code


def test_normalise_person_name():
    assert normalise_person_name("  JANE   CITIZEN ") == "Jane Citizen"
    assert normalise_person_name("MARY-JANE O'NEILL") == "Mary-Jane O'Neill"


def test_normalise_person_name_strips_honorifics():
    from app.normalisers.names import looks_like_person_name

    assert strip_person_honorifics("Mrs Jane Doe") == "Jane Doe"
    assert strip_person_honorifics("Mr. Sajan Koirala") == "Sajan Koirala"
    assert strip_person_honorifics("Miss Mary-Jane O'Neill") == "Mary-Jane O'Neill"
    assert strip_person_honorifics("Sir John Smith") == "John Smith"
    assert strip_person_honorifics("Madam Jane Citizen") == "Jane Citizen"
    assert normalise_person_name("MRS JANE DOE") == "Jane Doe"
    assert normalise_person_name("Dr. Jane A Doe") == "Jane A Doe"
    assert normalise_person_name("Sir John Smith") == "John Smith"
    # Unrelated multi-token names stay intact (value cleaned; raw_text kept by callers).
    assert normalise_person_name("November Twenty Three") == "November Twenty Three"
    assert looks_like_person_name("Mrs Jane Doe") is True
    assert looks_like_person_name("Jamhuri Ya Kenya") is False
    assert looks_like_person_name("Republic of Kenya") is False


def test_normalise_date_au_formats():
    iso, warnings = normalise_date("08 Jan 2027")
    assert iso == "08/01/2027"
    iso, warnings = normalise_date("15/03/2024")
    assert iso == "15/03/2024"
    assert "DATE_AMBIGUOUS" not in warnings  # day > 12 => clearly dd/mm

    iso, warnings = normalise_date("03/04/2024")
    assert iso == "03/04/2024"
    assert "DATE_AMBIGUOUS" in warnings


def test_normalise_unit_code():
    assert normalise_unit_code("hltaid011") == "HLTAID011"


def test_normalise_state():
    assert normalise_state_or_territory("Western Australia") == "WA"
    assert normalise_state_or_territory("nsw") == "NSW"
