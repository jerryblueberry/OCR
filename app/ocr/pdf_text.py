from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fitz

from app.core.config import settings
from app.core.logging import get_logger
from app.ocr.barcodes import decode_qr_from_gray
from app.ocr.base import OCREngine, OCRResult
from app.ocr.factory import get_fallback_engine
from app.ocr.merge import result_better
from app.ocr.name_recovery import merge_name_into_text, recover_name_line
from app.ocr.page_layout import lines_from_pdf_dict
from app.ocr.render import gray_to_png_bytes, render_pdf_page_gray
from app.ocr.vision_preprocess import strong_preprocess
from app.recovery.engine import (
    finalize_band_fields,
    merge_recovered_into_text,
    speculative_band_ocr,
    text_matches_recovery_triggers,
)
from app.schemas.pipeline import PageText

logger = get_logger(__name__)


def extract_pdf_text_layer(path: Path) -> list[PageText]:
    """Extract embedded PDF text with stable reading-order line structure."""
    document = fitz.open(path)
    pages: list[PageText] = []
    try:
        limit = min(document.page_count, settings.MAX_PAGES_PER_DOCUMENT)
        for index in range(limit):
            page = document.load_page(index)
            text, lines, width, height = _structured_pdf_page(page)
            pages.append(
                PageText(
                    page_number=index + 1,
                    text=text,
                    source="pdf_text",
                    mean_ocr_confidence=None,
                    lines=lines or None,
                    page_width=width,
                    page_height=height,
                )
            )
    finally:
        document.close()
    return pages


def _structured_pdf_page(
    page: fitz.Page,
) -> tuple[str, list, float, float]:
    """Return text, OCRLine list, and page size from PDF text layer."""
    rect = page.rect
    width = float(rect.width) or 1.0
    height = float(rect.height) or 1.0
    try:
        data = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)
    except Exception:  # noqa: BLE001
        return (page.get_text("text") or "").strip(), [], width, height

    ocr_lines = lines_from_pdf_dict(data.get("blocks", []), width, height)
    if ocr_lines:
        text = "\n".join(ln.text for ln in ocr_lines).strip()
        return text, ocr_lines, width, height
    return (page.get_text("text") or "").strip(), [], width, height


def render_pdf_page_png(path: Path, page_index: int, dpi: int | None = None) -> bytes:
    """Legacy PNG render — prefer render_pdf_page_gray for OCR hot paths."""
    dpi = dpi or settings.OCR_DPI
    document = fitz.open(path)
    try:
        page = document.load_page(page_index)
        zoom = dpi / 72.0
        matrix = fitz.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=matrix, alpha=False)
        return pix.tobytes("png")
    finally:
        document.close()


def _run_engine(engine: OCREngine, gray) -> OCRResult:
    extract_gray = getattr(engine, "extract_text_from_gray", None)
    if callable(extract_gray):
        return extract_gray(gray)
    return engine.extract_text(gray_to_png_bytes(gray))


def ocr_pdf_page(path: Path, engine: OCREngine, page_number: int) -> PageText:
    page_index = page_number - 1
    primary_dpi = (
        settings.OCR_DPI_PRIMARY if settings.OCR_ADAPTIVE_DPI else settings.OCR_DPI
    )

    def _primary() -> tuple:
        gray = render_pdf_page_gray(path, page_index, dpi=primary_dpi)
        result = _run_engine(engine, gray)
        # Adaptive DPI: re-render sharper only when confidence is weak.
        conf = result.mean_confidence
        if (
            settings.OCR_ADAPTIVE_DPI
            and primary_dpi < settings.OCR_DPI
            and (conf is None or conf < settings.OCR_ESCALATE_CONF_THRESHOLD)
        ):
            sharp = render_pdf_page_gray(path, page_index, dpi=settings.OCR_DPI)
            sharp_result = _run_engine(engine, sharp)
            if _result_better(sharp_result, result):
                logger.info(
                    "ocr_adaptive_dpi page=%s from=%s to=%s",
                    page_number,
                    primary_dpi,
                    settings.OCR_DPI,
                )
                return sharp, sharp_result
        return gray, result

    run_band = settings.ENABLE_BAND_RECOVERY
    with ThreadPoolExecutor(max_workers=2) as pool:
        primary_fut = pool.submit(_primary)
        band_fut = (
            pool.submit(speculative_band_ocr, path, page_index) if run_band else None
        )
        gray, result = primary_fut.result()
        band_fields = band_fut.result() if band_fut is not None else {}

    # Skip expensive band merge when primary already strong.
    conf = result.mean_confidence
    if (
        conf is not None
        and conf >= settings.RECOVERY_SKIP_CONF_THRESHOLD
        and len(result.text.strip()) >= settings.PDF_TEXT_MIN_CHARS_PER_PAGE
    ):
        band_fields = {}
        logger.info("ocr_recovery_skipped page=%s conf=%.3f", page_number, conf)

    # Optional local fallback engine (RapidOCR by default) — still no cloud APIs.
    from app.ocr.text_quality import ocr_needs_fallback, readable_word_count

    fallback = get_fallback_engine()
    if fallback is not None and ocr_needs_fallback(result.text or "", conf):
        prepared = strong_preprocess(gray)
        raw_fn = getattr(fallback, "extract_text_from_gray_raw", None)
        candidates = []
        for gray_in in (prepared, gray):
            if callable(raw_fn):
                candidates.append(raw_fn(gray_in))
            else:
                candidates.append(_run_engine(fallback, gray_in))
        alt = max(
            candidates,
            key=lambda r: (
                readable_word_count(r.text or ""),
                r.mean_confidence or 0.0,
                len((r.text or "").strip()),
            ),
        )
        if result_better(alt, result) or (
            readable_word_count(alt.text or "")
            > readable_word_count(result.text or "") + 3
        ):
            logger.info(
                "ocr_fallback_engine page=%s chosen=%s words=%s",
                page_number,
                getattr(alt, "preprocess_variant", None) or "fallback",
                readable_word_count(alt.text or ""),
            )
            result = alt

    text = result.text
    lower = text.lower()
    lines = list(result.lines) if getattr(result, "lines", None) else None
    page_height, page_width = gray.shape[:2]
    barcode_hits = decode_qr_from_gray(gray)
    barcodes = [
        {"value": hit.value, "symbology": hit.symbology, "bbox": hit.bbox}
        for hit in barcode_hits
    ]
    if barcodes:
        qr_blob = "\n".join(h["value"] for h in barcodes)
        text = f"{text}\n{qr_blob}".strip()

    if "working with children" in lower or "notice number" in lower:
        png_bytes = gray_to_png_bytes(gray)
        recovered = recover_name_line(png_bytes, text)
        if recovered:
            text = merge_name_into_text(text, recovered)
            logger.info(
                "ocr_name_recovery_applied page=%s tokens=%s",
                page_number,
                len(recovered.split()),
            )

    if band_fields and text_matches_recovery_triggers(text):
        recovered_fields = finalize_band_fields(band_fields, text)
        if recovered_fields:
            text = merge_recovered_into_text(text, recovered_fields)
            logger.info(
                "ocr_recovery_applied page=%s fields=%s",
                page_number,
                ",".join(sorted(recovered_fields.keys())),
            )

    return PageText(
        page_number=page_number,
        text=text,
        source="ocr",
        mean_ocr_confidence=result.mean_confidence,
        lines=lines,
        page_width=float(page_width),
        page_height=float(page_height),
        barcodes=barcodes or None,
    )


def ocr_pdf_pages(path: Path, engine: OCREngine, page_count: int) -> list[PageText]:
    limit = min(page_count, settings.MAX_PAGES_PER_DOCUMENT)
    return [ocr_pdf_page(path, engine, index + 1) for index in range(limit)]


# Back-compat alias for callers/tests that imported the private helper.
_result_better = result_better
