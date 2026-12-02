"""Shadow ranker agreement logging (no field values)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import settings
from app.extractors.candidate_ranker import clear_ranker_cache, rank_candidates
from app.extractors.label_anchored import Candidate
from app.observability.metrics import get_metrics, reset_metrics_for_tests


@pytest.fixture(autouse=True)
def _reset() -> None:
    clear_ranker_cache()
    reset_metrics_for_tests()
    yield
    clear_ranker_cache()
    settings.ENABLE_RANKER_SHADOW = False
    settings.CANDIDATE_RANKER_SHADOW_PATH = ""
    reset_metrics_for_tests()


def test_shadow_logs_agreement_when_enabled(tmp_path: Path) -> None:
    primary = Path("models/candidate_ranker.txt")
    if not primary.is_file():
        pytest.skip("primary ranker model missing")

    settings.ENABLE_CANDIDATE_RANKER = True
    settings.CANDIDATE_RANKER_MODEL_PATH = str(primary)
    settings.ENABLE_RANKER_SHADOW = True
    settings.CANDIDATE_RANKER_SHADOW_PATH = str(primary)  # same model → expect agree
    clear_ranker_cache()

    cands = [
        Candidate(raw="Jane Doe", label="name", score=0.8),
        Candidate(raw="Registration Number", label=None, score=0.5),
    ]
    best = rank_candidates("full_name", cands, known_labels=["name"])
    assert best is not None
    snap = get_metrics().snapshot()
    shadow = snap.get("by_ranker_shadow") or {}
    assert shadow.get("agree", 0) + shadow.get("disagree", 0) >= 1


def test_shadow_disabled_by_default() -> None:
    settings.ENABLE_RANKER_SHADOW = False
    cands = [
        Candidate(raw="ABC12D", label="registration number", score=0.9),
        Candidate(raw="MAZDA", label=None, score=0.4),
    ]
    rank_candidates("vehicle_registration", cands)
    snap = get_metrics().snapshot()
    assert (snap.get("by_ranker_shadow") or {}) == {}
