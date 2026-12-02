from pathlib import Path

import fitz
import pytest

from app.services import pipeline as pipeline_module


@pytest.mark.asyncio
async def test_pipeline_extracts_pdf_text(tmp_path: Path, monkeypatch):
    path = tmp_path / "cert.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "STATEMENT OF ATTAINMENT\nProvide First Aid\nHLTAID011\n",
    )
    doc.save(path)
    doc.close()

    async def fake_download_disposable(_url: str):
        target = tmp_path / "downloaded.pdf"
        target.write_bytes(path.read_bytes())
        return target, "a" * 64

    monkeypatch.setattr(
        pipeline_module, "download_to_tempfile", fake_download_disposable
    )

    result = await pipeline_module.run_text_pipeline(
        file_url="https://res.cloudinary.com/demo/image/upload/cert.pdf",
        document_id="test-doc",
    )
    assert result.text_source == "pdf_text"
    assert result.pages
    assert "HLTAID011" in result.pages[0].text
    assert any(w.startswith("TEXT_SOURCE:") for w in result.warnings)
