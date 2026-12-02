from pathlib import Path

import fitz

from app.ocr.pdf_text import extract_pdf_text_layer


def test_extract_pdf_text_layer(tmp_path: Path):
    path = tmp_path / "text.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "HLTAID011 Provide First Aid")
    doc.save(path)
    doc.close()

    pages = extract_pdf_text_layer(path)
    assert len(pages) == 1
    assert pages[0].source == "pdf_text"
    assert "HLTAID011" in pages[0].text
