"""Registry-driven keyword classifier with ranked candidates."""

from __future__ import annotations

import re

from app.registry.loader import load_registry

# Jurisdiction / issuer lines are useful for scoring, not as the document title.
_NON_TITLE_PHRASES = {
    "republic of kenya",
    "jamhuri ya kenya",
    "government of",
    "commonwealth of australia",
}


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _contains_phrase(phrase: str, normalized: str) -> bool:
    """Single words match on a boundary so "experience" skips "inexperienced"."""
    needle = phrase.lower().strip()
    if re.fullmatch(r"[a-z]+", needle):
        return (
            re.search(rf"(?<![a-z]){re.escape(needle)}(?![a-z])", normalized)
            is not None
        )
    return needle in normalized


def _is_document_title_phrase(phrase: str) -> bool:
    lower = phrase.lower().strip()
    if lower in _NON_TITLE_PHRASES:
        return False
    if any(lower.startswith(prefix) for prefix in _NON_TITLE_PHRASES):
        return False
    return True


def _canonical_title(phrase: str | None, display_name: str) -> str:
    """Prefer registry display name; fall back to a cleaned matched phrase."""
    if display_name:
        return display_name
    if not phrase:
        return "Unknown"
    return " ".join(part.capitalize() for part in phrase.split())


def classify_document(
    text: str,
    hinted_document_type: str | None = None,
) -> dict:
    normalized = _normalize(text)
    registry = load_registry()
    scores = {key: 0 for key in registry if key != "unknown"}
    title_hits: dict[str, str | None] = {key: None for key in scores}

    for doc_type, spec in registry.items():
        if doc_type == "unknown":
            continue
        for phrase in spec.title_phrases:
            if not _contains_phrase(phrase, normalized):
                continue
            scores[doc_type] += 3
            if title_hits[doc_type] is None and _is_document_title_phrase(phrase):
                title_hits[doc_type] = phrase
        for phrase, weight in spec.keywords.items():
            if _contains_phrase(phrase, normalized):
                scores[doc_type] += int(weight)

    if hinted_document_type and hinted_document_type in scores:
        scores[hinted_document_type] += 3

    ranked = sorted(
        (
            {
                "document_type": doc_type,
                "score": score,
                "confidence": min(0.95, 0.45 + score * 0.05) if score > 0 else 0.0,
                "display_name": registry[doc_type].display_name,
            }
            for doc_type, score in scores.items()
            if score > 0
        ),
        key=lambda item: (-item["score"], item["document_type"]),
    )
    top_candidate_types = ranked[:5]

    warnings: list[dict] = []
    threshold = 4

    if not ranked or ranked[0]["score"] < threshold:
        # Soft-fallback: honour a valid hint even when keywords are weak.
        if hinted_document_type and hinted_document_type in registry and hinted_document_type != "unknown":
            warnings.append(
                {
                    "code": "LOW_CLASSIFICATION_CONFIDENCE",
                    "field": None,
                    "message": "Using hinted document type with low content score",
                }
            )
            spec = registry[hinted_document_type]
            return {
                "document_type": hinted_document_type,
                "confidence": 0.55,
                "score": scores.get(hinted_document_type, 0),
                "document_title_detected": spec.display_name,
                "top_candidate_types": top_candidate_types,
                "warnings": warnings,
            }
        return {
            "document_type": "unknown",
            "confidence": None,
            "score": ranked[0]["score"] if ranked else 0,
            "document_title_detected": None,
            "top_candidate_types": top_candidate_types,
            "warnings": warnings,
        }

    best = ranked[0]
    best_type = best["document_type"]
    best_score = best["score"]

    if (
        hinted_document_type
        and hinted_document_type not in {None, "unknown", best_type}
        and scores.get(hinted_document_type, 0) + 2 < best_score
    ):
        warnings.append(
            {
                "code": "HINT_MISMATCH",
                "field": None,
                "message": "Hinted document type disagrees with content classification",
            }
        )

    spec = registry[best_type]
    detected_title = _canonical_title(title_hits.get(best_type), spec.display_name)

    return {
        "document_type": best_type,
        "confidence": best["confidence"],
        "score": best_score,
        "document_title_detected": detected_title,
        "top_candidate_types": top_candidate_types,
        "warnings": warnings,
    }
