"""Classify each page and group consecutive same-type pages into segments."""

from __future__ import annotations

from app.classifiers.rules_classifier import classify_document
from app.schemas.common import DocumentSegment
from app.schemas.pipeline import PageText


def segment_document_pages(
    pages: list[PageText],
    *,
    hinted_document_type: str | None = None,
) -> list[DocumentSegment]:
    if not pages:
        return []

    per_page: list[tuple[int, str, float | None]] = []
    for page in pages:
        text = (page.text or "").strip()
        if len(text) < 20:
            per_page.append((page.page_number, "unknown", None))
            continue
        # Only honour hint on page 1 to avoid forcing every page.
        hint = hinted_document_type if page.page_number == 1 else None
        result = classify_document(text, hint)
        per_page.append(
            (
                page.page_number,
                result["document_type"],
                result.get("confidence"),
            )
        )

    segments: list[DocumentSegment] = []
    current_type: str | None = None
    current_pages: list[int] = []
    current_conf: list[float] = []

    def flush() -> None:
        nonlocal current_type, current_pages, current_conf
        if current_type is None or not current_pages:
            return
        conf = sum(current_conf) / len(current_conf) if current_conf else None
        segments.append(
            DocumentSegment(
                document_type=current_type,
                page_numbers=list(current_pages),
                classification_confidence=conf,
            )
        )
        current_type = None
        current_pages = []
        current_conf = []

    for page_number, doc_type, conf in per_page:
        if current_type is None:
            current_type = doc_type
            current_pages = [page_number]
            current_conf = [conf] if conf is not None else []
            continue
        if doc_type == current_type or doc_type == "unknown":
            # Absorb unknown into current segment when sandwiched/adjacent.
            if doc_type == "unknown" and current_type != "unknown":
                current_pages.append(page_number)
            elif doc_type == current_type:
                current_pages.append(page_number)
                if conf is not None:
                    current_conf.append(conf)
            else:
                flush()
                current_type = doc_type
                current_pages = [page_number]
                current_conf = [conf] if conf is not None else []
        else:
            flush()
            current_type = doc_type
            current_pages = [page_number]
            current_conf = [conf] if conf is not None else []
    flush()
    return segments
