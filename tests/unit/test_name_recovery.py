from app.ocr.name_recovery import _space_compact_name, merge_name_into_text


def test_space_compact_appends_missing_surname():
    recovered = _space_compact_name(
        "GRACEMWANGIKALUI",
        "GRACE MWANGI",
    )
    assert recovered == "Grace Mwangi Kalui"


def test_merge_name_into_text():
    text = (
        "Working with Children Check NAME GRACE MWANGI "
        "DATE OF BIRTH 14 Mar 1990 NOTICE NUMBER 4208012"
    )
    merged = merge_name_into_text(text, "Grace Mwangi Kalui")
    assert "Grace Mwangi Kalui" in merged
    assert "DATE OF BIRTH" in merged
