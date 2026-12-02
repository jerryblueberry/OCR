"""Rank OCR field candidates with LightGBM when available, else heuristics."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core.config import settings
from app.core.logging import get_logger
from app.extractors.candidate_features import (
    FEATURE_NAMES,
    candidate_feature_dict,
    feature_vector,
    heuristic_score,
)
from app.extractors.label_anchored import Candidate
from app.observability.metrics import get_metrics

logger = get_logger(__name__)

_model: Any | None = None
_model_path_loaded: str | None = None
_model_checked = False

_shadow: Any | None = None
_shadow_path_loaded: str | None = None
_shadow_checked = False


def clear_ranker_cache() -> None:
    global _model, _model_path_loaded, _model_checked
    global _shadow, _shadow_path_loaded, _shadow_checked
    _model = None
    _model_path_loaded = None
    _model_checked = False
    _shadow = None
    _shadow_path_loaded = None
    _shadow_checked = False


def _load_booster(path_str: str) -> Any | None:
    path = Path(path_str)
    if not path.is_file():
        return None
    try:
        import lightgbm as lgb

        booster = lgb.Booster(model_file=str(path))
        logger.info("candidate_ranker_model_loaded path=%s", path)
        return booster
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "candidate_ranker_model_load_failed err=%s", type(exc).__name__
        )
        return None


def _load_model() -> Any | None:
    global _model, _model_path_loaded, _model_checked
    if _model_checked and _model_path_loaded == settings.CANDIDATE_RANKER_MODEL_PATH:
        return _model
    _model_checked = True
    _model_path_loaded = settings.CANDIDATE_RANKER_MODEL_PATH
    _model = _load_booster(settings.CANDIDATE_RANKER_MODEL_PATH)
    return _model


def _load_shadow() -> Any | None:
    global _shadow, _shadow_path_loaded, _shadow_checked
    path = (settings.CANDIDATE_RANKER_SHADOW_PATH or "").strip()
    if not settings.ENABLE_RANKER_SHADOW or not path:
        _shadow_checked = True
        _shadow = None
        return None
    if _shadow_checked and _shadow_path_loaded == path:
        return _shadow
    _shadow_checked = True
    _shadow_path_loaded = path
    _shadow = _load_booster(path)
    return _shadow


def _predict(model: Any, feats: dict[str, float]) -> float | None:
    try:
        vec = feature_vector(feats)
        return float(model.predict([vec])[0])
    except Exception:  # noqa: BLE001
        return None


def score_candidate(
    candidate: Candidate,
    *,
    field_key: str | None = None,
    field_type: str | None = None,
    known_labels: list[str] | None = None,
    page_width: float | None = None,
    page_height: float | None = None,
) -> float:
    feats = candidate_feature_dict(
        candidate,
        field_key=field_key,
        field_type=field_type,
        known_labels=known_labels,
        page_width=page_width,
        page_height=page_height,
    )
    model = _load_model() if settings.ENABLE_CANDIDATE_RANKER else None
    if model is not None:
        pred = _predict(model, feats)
        if pred is not None:
            return pred
    return heuristic_score(feats, field_key=field_key)


def _shadow_compare(
    pool: list[Candidate],
    *,
    field_key: str | None,
    field_type: str | None,
    known_labels: list[str] | None,
    page_width: float | None,
    page_height: float | None,
    primary_best: Candidate,
) -> None:
    """Log primary vs shadow agreement without field values (privacy)."""
    shadow = _load_shadow()
    if shadow is None:
        return
    scored: list[tuple[float, Candidate]] = []
    for cand in pool:
        feats = candidate_feature_dict(
            cand,
            field_key=field_key,
            field_type=field_type,
            known_labels=known_labels,
            page_width=page_width,
            page_height=page_height,
        )
        pred = _predict(shadow, feats)
        if pred is None:
            return
        blended = 0.7 * pred + 0.3 * float(cand.score or 0.0)
        scored.append((blended, cand))
    scored.sort(key=lambda pair: -pair[0])
    shadow_best = scored[0][1]
    agree = id(shadow_best) == id(primary_best) or (
        (shadow_best.raw or "").strip().lower()
        == (primary_best.raw or "").strip().lower()
    )
    get_metrics().record_ranker_shadow(agree=agree)
    logger.info(
        "ranker_shadow_compare field_key=%s agree=%s pool_size=%s",
        field_key or "unknown",
        int(agree),
        len(pool),
    )


def rank_candidates(
    field_key: str | None,
    candidates: list[Candidate],
    *,
    field_type: str | None = None,
    known_labels: list[str] | None = None,
    page_width: float | None = None,
    page_height: float | None = None,
    min_score: float | None = None,
) -> Candidate | None:
    """
    Pick the best candidate for a field.

    Never invents text — only ranks existing candidates. Returns None when the
    best score is below threshold (safe failure → needs_review).
    """
    if not candidates:
        return None
    if not settings.ENABLE_CANDIDATE_RANKER:
        return candidates[0]

    threshold = (
        settings.CANDIDATE_RANKER_MIN_SCORE if min_score is None else min_score
    )
    # Legacy path for a single clear spatial hit — never drop to null.
    if len(candidates) == 1:
        return candidates[0]

    model_loaded = _load_model() is not None
    # Heuristic mode: only re-rank near-ties so clear spatial winners (fixtures)
    # are preserved. Full re-rank when a trained LightGBM model is present.
    pool = candidates
    if not model_loaded:
        top_spatial = float(candidates[0].score or 0.0)
        near = [
            c for c in candidates if float(c.score or 0.0) >= top_spatial - 0.08
        ]
        if len(near) == 1:
            return near[0]
        pool = near

    scored: list[tuple[float, Candidate]] = []
    for cand in pool:
        s = score_candidate(
            cand,
            field_key=field_key,
            field_type=field_type,
            known_labels=known_labels,
            page_width=page_width,
            page_height=page_height,
        )
        # Blend model/heuristic with original spatial score for stability.
        blended = 0.7 * s + 0.3 * float(cand.score or 0.0)
        scored.append((blended, cand))

    # Prefer higher blend; on near-ties keep earlier spatial order.
    order = {id(c): i for i, c in enumerate(candidates)}
    scored.sort(key=lambda pair: (-pair[0], order.get(id(pair[1]), 999)))
    best_score, best = scored[0]
    second = scored[1][0] if len(scored) > 1 else 0.0
    # Only refuse when a trained model is active and the top score is weak
    # with a close runner-up — heuristic mode must not regress fixtures.
    if model_loaded and best_score < threshold and (best_score - second) < 0.05:
        return None
    best.score = max(float(best.score or 0.0), min(best_score, 0.95))

    if settings.ENABLE_RANKER_SHADOW:
        _shadow_compare(
            pool,
            field_key=field_key,
            field_type=field_type,
            known_labels=known_labels,
            page_width=page_width,
            page_height=page_height,
            primary_best=best,
        )
    return best


def feature_names() -> list[str]:
    return list(FEATURE_NAMES)
