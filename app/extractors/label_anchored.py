"""Label-anchored candidate search over OCR/PDF text (+ optional layout)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.ocr.layout import OCRLine, find_value_near_label
from app.ocr.page_layout import PageLayout


@dataclass
class Candidate:
    raw: str
    label: str | None
    score: float
    bbox: list[float] | None = None
    source_page: int | None = None


def find_label_value(
    text: str,
    labels: list[str],
    *,
    value_pattern: str | None = None,
    lines: list[OCRLine] | None = None,
    layout: PageLayout | None = None,
) -> list[Candidate]:
    """
    Find values to the right of labels.

    Prefer spatial layout hits when OCR lines/boxes are available (vision
    path); fall back to flattened regex search for PDF text / legacy callers.
    """
    candidates: list[Candidate] = []

    def _apply_pattern(raw: str) -> str | None:
        if not value_pattern:
            return raw
        nested = re.search(value_pattern, raw, flags=re.IGNORECASE)
        return nested.group(0) if nested else None

    if layout is not None:
        for hit in layout.key_value_pairs(labels):
            raw = _apply_pattern(hit.value)
            if raw is None:
                continue
            candidates.append(
                Candidate(
                    raw=raw,
                    label=hit.label,
                    score=hit.score,
                    bbox=hit.bbox,
                    source_page=hit.page_number,
                )
            )
    elif lines:
        for value, label, score in find_value_near_label(lines, labels):
            raw = _apply_pattern(value)
            if raw is None:
                continue
            candidates.append(Candidate(raw=raw, label=label, score=score))

    normalized = re.sub(r"\s+", " ", text).strip()
    for label in labels:
        label_re = re.escape(label)
        pattern = re.compile(
            rf"(?i)(?:^|\b){label_re}\s*[:\-|]?\s*(.+?)(?=\s{{2,}}|\s+(?:DATE|NAME|NOTICE|EXPIRY|ISSUED|RTO|UNIT|COURSE|CERTIFICATE|STATUS|NUMBER|LICENCE|LICENSE|CLASS|CONDITIONS|RESULT|OUTCOME|VALID|MODULE|COMPLETION|APPLICANT|CLEARANCE|REFERENCE)\b|$)"
        )
        for match in pattern.finditer(normalized):
            raw = match.group(1).strip(" :-|")
            if not raw:
                continue
            raw_matched = _apply_pattern(raw)
            if raw_matched is None:
                continue
            raw = raw_matched
            if any(c.raw.upper() == raw.upper() for c in candidates):
                continue
            candidates.append(Candidate(raw=raw, label=label, score=0.85))

    if value_pattern:
        for match in re.finditer(value_pattern, normalized, flags=re.IGNORECASE):
            raw = match.group(0)
            if any(c.raw.upper() == raw.upper() for c in candidates):
                continue
            candidates.append(Candidate(raw=raw, label=None, score=0.55))

    candidates.sort(key=lambda c: c.score, reverse=True)
    return candidates


def best_candidate(
    candidates: list[Candidate],
    *,
    field_key: str | None = None,
    field_type: str | None = None,
    known_labels: list[str] | None = None,
    page_width: float | None = None,
    page_height: float | None = None,
) -> Candidate | None:
    """
    Select the best field candidate.

    When the candidate ranker is enabled, uses heuristic/LightGBM scoring.
    Otherwise (or for a single clear hit) returns the highest spatial score.
    """
    if not candidates:
        return None
    from app.core.config import settings

    if not settings.ENABLE_CANDIDATE_RANKER:
        return candidates[0]

    from app.extractors.candidate_ranker import rank_candidates

    return rank_candidates(
        field_key,
        candidates,
        field_type=field_type,
        known_labels=known_labels,
        page_width=page_width,
        page_height=page_height,
    )
