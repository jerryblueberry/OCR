"""Feature vectors for OCR field-candidate ranking."""

from __future__ import annotations

import re
from typing import Any

from app.extractors.label_anchored import Candidate

try:
    from rapidfuzz import fuzz
except ImportError:  # pragma: no cover
    fuzz = None  # type: ignore[assignment]

FEATURE_NAMES = [
    "digit_ratio",
    "len",
    "alpha_ratio",
    "upper_ratio",
    "has_date_shape",
    "label_sim",
    "has_label",
    "x",
    "y",
    "ocr_score",
    "valid_fmt",
]


_DATE_SHAPE = re.compile(
    r"(?:"
    r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"
    r"|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{2,4}"
    r"|\d{4}-\d{2}-\d{2}"
    r")"
)


def _fuzzy_ratio(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if fuzz is not None:
        return float(fuzz.ratio(a.lower(), b.lower())) / 100.0
    # Cheap fallback without rapidfuzz.
    al, bl = a.lower(), b.lower()
    if al == bl:
        return 1.0
    if al in bl or bl in al:
        return 0.7
    return 0.0


def _valid_fmt(text: str, field_type: str | None, field_key: str | None) -> float:
    t = (text or "").strip()
    if not t:
        return 0.0
    ft = (field_type or "").lower()
    key = (field_key or "").lower()
    if ft == "date" or "date" in key or "expiry" in key or "issue" in key:
        return 1.0 if _DATE_SHAPE.search(t) else 0.0
    if ft in {"id", "document_number"} or any(
        k in key for k in ("number", "licence", "license", "passport", "rego")
    ):
        digits = sum(ch.isdigit() for ch in t)
        return 1.0 if digits >= 3 or (len(t) >= 4 and digits >= 1) else 0.2
    if ft == "person_name" or "name" in key:
        parts = [p for p in re.split(r"\s+", t) if p]
        if len(parts) >= 2 and all(p[:1].isalpha() for p in parts[:2]):
            return 1.0
        return 0.3 if parts else 0.0
    return 0.5


def candidate_feature_dict(
    candidate: Candidate,
    *,
    field_key: str | None = None,
    field_type: str | None = None,
    known_labels: list[str] | None = None,
    page_width: float | None = None,
    page_height: float | None = None,
) -> dict[str, float]:
    text = candidate.raw or ""
    n = max(len(text), 1)
    digits = sum(ch.isdigit() for ch in text)
    alphas = sum(ch.isalpha() for ch in text)
    uppers = sum(ch.isupper() for ch in text if ch.isalpha())
    alpha_n = max(alphas, 1)

    label_sim = 0.0
    if candidate.label and known_labels:
        label_sim = max(_fuzzy_ratio(candidate.label, lab) for lab in known_labels)
    elif candidate.label:
        label_sim = 0.8

    x = y = 0.5
    if candidate.bbox and len(candidate.bbox) >= 4:
        # bbox may be normalised [x0,y0,x1,y1] or pixel coords.
        x0, y0, x1, y1 = candidate.bbox[:4]
        if page_width and page_height and max(x1, y1) > 1.5:
            x = ((x0 + x1) / 2.0) / page_width
            y = ((y0 + y1) / 2.0) / page_height
        else:
            x = (x0 + x1) / 2.0
            y = (y0 + y1) / 2.0
        x = float(min(max(x, 0.0), 1.0))
        y = float(min(max(y, 0.0), 1.0))

    return {
        "digit_ratio": digits / n,
        "len": float(min(len(text), 120)),
        "alpha_ratio": alphas / n,
        "upper_ratio": uppers / alpha_n,
        "has_date_shape": 1.0 if _DATE_SHAPE.search(text) else 0.0,
        "label_sim": label_sim,
        "has_label": 1.0 if candidate.label else 0.0,
        "x": x,
        "y": y,
        "ocr_score": float(candidate.score or 0.0),
        "valid_fmt": _valid_fmt(text, field_type, field_key),
    }


def feature_vector(features: dict[str, float]) -> list[float]:
    return [float(features.get(name, 0.0)) for name in FEATURE_NAMES]


def heuristic_score(features: dict[str, float], *, field_key: str | None = None) -> float:
    """Weighted score used when no LightGBM model is loaded."""
    key = (field_key or "").lower()
    base = (
        0.35 * features.get("ocr_score", 0.0)
        + 0.25 * features.get("label_sim", 0.0)
        + 0.20 * features.get("valid_fmt", 0.0)
        + 0.10 * features.get("has_label", 0.0)
        + 0.05 * min(features.get("len", 0.0) / 40.0, 1.0)
        + 0.05 * (1.0 - abs(features.get("y", 0.5) - 0.35))
    )
    # Issuer / body names are alphabetic; digit-heavy spans are usually RTO codes.
    if any(tok in key for tok in ("issuer", "issuing", "body", "organisation", "organization")):
        base += 0.12 * features.get("alpha_ratio", 0.0)
        base -= 0.15 * features.get("digit_ratio", 0.0)
    return base


def features_as_row(features: dict[str, float]) -> dict[str, Any]:
    return {name: features.get(name, 0.0) for name in FEATURE_NAMES}
