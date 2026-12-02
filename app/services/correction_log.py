"""Append-only JSONL of reviewer corrections for ranker retraining."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.core.logging import get_logger
from app.schemas.common import DocumentExtractionResponse, PatchDocumentFieldsRequest

logger = get_logger(__name__)


def append_correction_records(
    *,
    document_id: str,
    document_type: str | None,
    before: DocumentExtractionResponse,
    patch: PatchDocumentFieldsRequest,
    pipeline_version: str | None = None,
) -> Path | None:
    """
    Persist (document, field, OCR value, corrected value, bbox) rows.

    Never raises into the API path — logging failures are swallowed.
    """
    try:
        path = Path(settings.CORRECTIONS_JSONL_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc).isoformat()
        with path.open("a", encoding="utf-8") as fh:
            for key, correction in patch.fields.items():
                old = before.fields.get(key)
                row: dict[str, Any] = {
                    "at": now,
                    "document_id": document_id,
                    "document_type": document_type or before.document_type,
                    "pipeline_version": pipeline_version or settings.PIPELINE_VERSION,
                    "field": key,
                    "ocr_value": None if old is None else old.value,
                    "ocr_raw_text": None if old is None else old.raw_text,
                    "ocr_confidence": None if old is None else old.confidence,
                    "ocr_source": None if old is None else old.source,
                    "bbox": None if old is None else old.bbox,
                    "corrected_value": correction.value,
                    "corrected_raw_text": correction.raw_text,
                    "reviewer_id": patch.reviewer_id,
                }
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        logger.info(
            "corrections_logged document_id=%s fields=%s path=%s",
            document_id,
            ",".join(sorted(patch.fields.keys())),
            path,
        )
        return path
    except Exception as exc:  # noqa: BLE001
        logger.warning("corrections_log_failed err=%s", type(exc).__name__)
        return None
