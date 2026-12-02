"""Orchestrates download → inspect → text extraction."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from app.core.config import settings
from app.core.errors import PipelineError, TextExtractionFailed
from app.core.logging import get_logger, log_stage
from app.ocr.factory import get_ocr_engine
from app.ocr.image_text import ocr_image_file
from app.ocr.pdf_text import extract_pdf_text_layer, ocr_pdf_page, ocr_pdf_pages
from app.schemas.pipeline import PageText, PipelineResult
from app.services.downloader import download_to_tempfile
from app.services.file_inspector import inspect_file

logger = get_logger(__name__)


def _combine_source(pages: list[PageText]) -> str:
    sources = {page.source for page in pages}
    if not pages or not any(page.text.strip() for page in pages):
        return "none"
    if sources == {"pdf_text"}:
        return "pdf_text"
    if sources == {"ocr"}:
        return "ocr"
    return "mixed"


def _stage(timings_ms: dict[str, float], name: str, started: float) -> None:
    timings_ms[name] = (time.perf_counter() - started) * 1000
    log_stage(logger, name, timings_ms[name])


async def run_text_pipeline(
    *,
    file_url: str,
    document_id: str,
    local_path: Path | None = None,
    file_sha256: str | None = None,
    delete_local: bool = True,
) -> PipelineResult:
    warnings: list[str] = []
    timings_ms: dict[str, float] = {}
    temp_path: Path | None = None
    owns_temp = False

    if settings.LOG_LEAN and not settings.LOG_VERBOSE:
        logger.debug(
            "pipeline_start document_id=%s pipeline_version=%s",
            document_id,
            settings.PIPELINE_VERSION,
        )
    else:
        logger.info(
            "pipeline_start document_id=%s pipeline_version=%s",
            document_id,
            settings.PIPELINE_VERSION,
        )

    try:
        started = time.perf_counter()
        if local_path is not None:
            temp_path = local_path
            timings_ms["download"] = 0.0
            log_stage(logger, "download", 0.0)
        else:
            temp_path, file_sha256 = await download_to_tempfile(file_url)
            owns_temp = True
            _stage(timings_ms, "download", started)

        started = time.perf_counter()
        inspected = inspect_file(temp_path)
        _stage(timings_ms, "inspect", started)
        inspect_msg = (
            "pipeline_inspect document_id=%s media_type=%s pages=%s text_layer=%s"
        )
        inspect_args = (
            document_id,
            inspected.media_type,
            inspected.page_count,
            inspected.has_text_layer,
        )
        if settings.LOG_LEAN and not settings.LOG_VERBOSE:
            logger.debug(inspect_msg, *inspect_args)
        else:
            logger.info(inspect_msg, *inspect_args)

        if inspected.page_count > settings.MAX_PAGES_PER_DOCUMENT:
            warnings.append(
                f"PAGE_LIMIT: only first {settings.MAX_PAGES_PER_DOCUMENT} pages processed"
            )

        started = time.perf_counter()
        pages = await asyncio.to_thread(
            _extract_pages,
            temp_path,
            inspected.media_type,
            inspected.page_count,
            inspected.has_text_layer,
        )
        _stage(timings_ms, "text", started)

        text_source = _combine_source(pages)
        if text_source == "none":
            warnings.append("NO_TEXT_DETECTED")
        else:
            warnings.append(f"TEXT_SOURCE:{text_source}")
            warnings.append(f"PAGES:{len(pages)}")
        for page in pages:
            for qw in page.quality_warnings or []:
                if qw not in warnings:
                    warnings.append(qw)

        logger.info(
            "pipeline_ok document_id=%s media_type=%s pages=%s text_source=%s",
            document_id,
            inspected.media_type,
            len(pages),
            text_source,
        )

        return PipelineResult(
            pages=pages,
            media_type=inspected.media_type,
            page_count=inspected.page_count,
            text_source=text_source,  # type: ignore[arg-type]
            warnings=warnings,
            timings_ms=timings_ms,
            file_sha256=file_sha256,
        )
    except PipelineError as exc:
        logger.warning(
            "pipeline_mapped_error document_id=%s code=%s",
            document_id,
            exc.code,
        )
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("pipeline_failed document_id=%s", document_id)
        raise TextExtractionFailed("Unexpected pipeline failure") from exc
    finally:
        if temp_path is not None and (owns_temp or delete_local):
            temp_path.unlink(missing_ok=True)
            logger.info("pipeline_cleanup document_id=%s temp_deleted=true", document_id)


def _extract_pages(
    path: Path,
    media_type: str,
    page_count: int,
    has_text_layer: bool,
) -> list[PageText]:
    engine = get_ocr_engine()

    if media_type == "pdf":
        if has_text_layer:
            pages = extract_pdf_text_layer(path)
            if any(
                len(page.text.strip()) >= settings.PDF_TEXT_MIN_CHARS_PER_PAGE
                for page in pages
            ):
                filled: list[PageText] = []
                for page in pages:
                    if len(page.text.strip()) >= settings.PDF_TEXT_MIN_CHARS_PER_PAGE:
                        filled.append(page)
                    else:
                        filled.append(ocr_pdf_page(path, engine, page.page_number))
                return filled
            return ocr_pdf_pages(path, engine, page_count)
        return ocr_pdf_pages(path, engine, page_count)

    if media_type in {"jpeg", "png", "webp"}:
        return ocr_image_file(path, engine)

    raise TextExtractionFailed(f"No text extractor for media type {media_type}")
