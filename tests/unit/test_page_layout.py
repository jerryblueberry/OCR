from app.ocr.layout import OCRLine, OCRToken, tokens_from_tesseract_data
from app.ocr.page_layout import PageLayout, naive_key_value_from_text_lines


def _line(text: str, top: int, left: int = 10) -> OCRLine:
    tokens = tuple(
        OCRToken(
            text=part,
            confidence=90,
            left=left + i * 40,
            top=top,
            width=35,
            height=14,
            block_num=1,
            par_num=1,
            line_num=top,
            word_num=i,
        )
        for i, part in enumerate(text.split())
    )
    return OCRLine(
        text=text,
        tokens=tokens,
        left=left,
        top=top,
        right=left + max(40 * len(tokens), 40),
        bottom=top + 14,
        mean_confidence=90.0,
    )


def test_right_of_and_key_value_pairs():
    lines = [
        _line("Full Name: Jane Doe", 10),
        _line("Email: jane@example.com", 40),
    ]
    layout = PageLayout.from_pages([(1, lines, (400.0, 600.0))])
    hit = layout.right_of("Full Name")
    assert hit is not None
    assert "Jane" in hit.value
    assert hit.bbox is not None
    assert all(0.0 <= v <= 1.0 for v in hit.bbox)
    pairs = layout.key_value_pairs(["Email"])
    assert pairs
    assert "jane@" in pairs[0].value.lower()


def test_naive_kv_fallback():
    pairs = naive_key_value_from_text_lines("Name: Ada\nPhone: 0400 000 000\n")
    assert ("Name", "Ada") in pairs


def test_tokens_from_data_still_groups():
    data = {
        "text": ["Hello", "World"],
        "conf": [90, 91],
        "left": [1, 50],
        "top": [1, 1],
        "width": [40, 40],
        "height": [10, 10],
        "block_num": [1, 1],
        "par_num": [1, 1],
        "line_num": [1, 1],
        "word_num": [1, 2],
    }
    tokens = tokens_from_tesseract_data(data)
    assert len(tokens) == 2
