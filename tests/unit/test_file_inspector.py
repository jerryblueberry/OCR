from pathlib import Path

import fitz
import pytest
from PIL import Image

from app.core.errors import UnsupportedFileType
from app.services.file_inspector import inspect_file


def test_inspect_text_pdf(tmp_path: Path):
    path = tmp_path / "sample.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "STATEMENT OF ATTAINMENT PROVIDE FIRST AID HLTAID011")
    doc.save(path)
    doc.close()

    result = inspect_file(path)
    assert result.media_type == "pdf"
    assert result.page_count == 1
    assert result.has_text_layer is True


def test_inspect_png(tmp_path: Path):
    path = tmp_path / "sample.png"
    Image.new("RGB", (40, 20), color=(255, 255, 255)).save(path)

    result = inspect_file(path)
    assert result.media_type == "png"
    assert result.page_count == 1
    assert result.has_text_layer is False


def test_reject_unknown_bytes(tmp_path: Path):
    path = tmp_path / "blob.bin"
    path.write_bytes(b"not-a-real-file")
    with pytest.raises(UnsupportedFileType):
        inspect_file(path)
