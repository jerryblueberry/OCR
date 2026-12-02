"""Magic-byte file inspection (no trust of mime_type or extension)."""

from __future__ import annotations

from pathlib import Path

import fitz

from app.core.config import settings
from app.core.errors import UnsupportedFileType
from app.schemas.pipeline import InspectResult


def _detect_media_type(header: bytes) -> tuple[str, str]:
    if header.startswith(b"%PDF"):
        return "pdf", ".pdf"
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg", ".jpg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", ".png"
    if len(header) >= 12 and header[0:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "webp", ".webp"
    # HEIC/HEIF brands commonly appear after ftyp
    if b"ftypheic" in header[:32] or b"ftypheif" in header[:32] or b"ftypmif1" in header[:32]:
        return "heic", ".heic"
    return "unknown", ""


def inspect_file(path: Path) -> InspectResult:
    header = path.read_bytes()[:64]
    media_type, extension = _detect_media_type(header)

    if media_type == "unknown":
        raise UnsupportedFileType("File signature is not a supported PDF or image type")

    if media_type == "heic":
        raise UnsupportedFileType("HEIC is detected but not supported in this milestone")

    if media_type == "pdf":
        return _inspect_pdf(path, extension)

    return InspectResult(
        media_type=media_type,
        page_count=1,
        has_text_layer=False,
        extension=extension,
    )


def _inspect_pdf(path: Path, extension: str) -> InspectResult:
    document = fitz.open(path)
    try:
        page_count = document.page_count
        if page_count < 1:
            raise UnsupportedFileType("PDF has no pages")

        usable_pages = 0
        check_pages = min(page_count, settings.MAX_PAGES_PER_DOCUMENT)
        for index in range(check_pages):
            text = document.load_page(index).get_text("text") or ""
            if len(text.strip()) >= settings.PDF_TEXT_MIN_CHARS_PER_PAGE:
                usable_pages += 1

        has_text_layer = usable_pages > 0
        return InspectResult(
            media_type="pdf",
            page_count=page_count,
            has_text_layer=has_text_layer,
            extension=extension,
        )
    finally:
        document.close()
