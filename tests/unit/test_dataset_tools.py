"""Dataset D1/D2 tests — synthetic files only; assert no PII in logs."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from app.dataset.hashutil import average_phash, sha256_file
from app.dataset.ingest import ingest_folder
from app.dataset.models import GroundTruth, GroundTruthField
from app.dataset.stats import collect_stats
from app.dataset.validate import validate_training_root
from app.eval.metrics import score_field_state
from PIL import Image

SAMPLE_INBOX = (
    Path(__file__).resolve().parents[1] / "fixtures" / "_dataset_sample" / "inbox"
)


@pytest.fixture()
def tmp_training_root(tmp_path: Path) -> Path:
    root = tmp_path / "training_data"
    (root / "aecuscare").mkdir(parents=True)
    (root / "annotations").mkdir(parents=True)
    return root


def test_ground_truth_present_requires_value():
    with pytest.raises(Exception):
        GroundTruthField(state="present", value=None)


def test_score_field_state_abstention_semantics():
    ok = score_field_state("x", {"state": "unreadable"}, None)
    assert ok.exact and not ok.wrong
    bad = score_field_state("x", {"state": "unreadable"}, "guess")
    assert bad.wrong
    miss_ok = score_field_state("x", {"state": "missing_in_document"}, None)
    assert miss_ok.exact
    miss_bad = score_field_state("x", {"state": "missing_in_document"}, "invented")
    assert miss_bad.wrong
    present = score_field_state(
        "x", {"state": "present", "value": "Jane"}, "Jane"
    )
    assert present.exact


def test_phash_stable_for_same_image(tmp_path: Path):
    img_path = tmp_path / "a.png"
    Image.new("RGB", (64, 64), color=(200, 200, 200)).save(img_path)
    h1 = average_phash(Image.open(img_path))
    h2 = average_phash(Image.open(img_path))
    assert h1 == h2
    assert len(h1) >= 4


def test_ingest_requires_consent(tmp_training_root: Path):
    with pytest.raises(ValueError):
        ingest_folder(
            input_dir=SAMPLE_INBOX,
            document_type="vaccination",
            variant="air_sample",
            source_kind="",
            source_ref="x",
            licence_or_consent_id="y",
            training_root=tmp_training_root,
        )


def test_ingest_validate_stats_and_no_pii_logs(
    tmp_training_root: Path, caplog: pytest.LogCaptureFixture
):
    assert SAMPLE_INBOX.is_dir()
    assert any(SAMPLE_INBOX.glob("*.png"))

    with caplog.at_level(logging.INFO):
        result = ingest_folder(
            input_dir=SAMPLE_INBOX,
            document_type="vaccination",
            variant="air_sample",
            source_kind="synthetic",
            source_ref="tests/fixtures/_dataset_sample",
            licence_or_consent_id="SYNTHETIC-CI-001",
            training_root=tmp_training_root,
            country="AU",
            issuer="services_australia",
            synthetic=True,
            contains_real_pii=False,
            capture_origin="synthetic",
            capture_conditions=["clean"],
        )

    assert result.ingested >= 1
    assert not result.errors

    # Logs must not contain OCR field values from the sample image.
    joined = " ".join(r.getMessage() for r in caplog.records)
    for banned in ("Jane Citizen", "COMIRNATY", "12 Aug 1990", "Services Australia"):
        assert banned not in joined

    report = validate_training_root(tmp_training_root)
    assert report.ok, report.errors
    assert report.checked_docs >= 1

    stats = collect_stats(tmp_training_root)
    assert stats["total"] >= 1
    assert stats["by_document_type"].get("vaccination", 0) >= 1

    # Dedupe on second ingest
    again = ingest_folder(
        input_dir=SAMPLE_INBOX,
        document_type="vaccination",
        variant="air_sample",
        source_kind="synthetic",
        source_ref="tests/fixtures/_dataset_sample",
        licence_or_consent_id="SYNTHETIC-CI-001",
        training_root=tmp_training_root,
        synthetic=True,
    )
    assert again.skipped_dupes >= 1
    assert again.ingested == 0


def test_sha256_file(tmp_path: Path):
    p = tmp_path / "x.bin"
    p.write_bytes(b"abc")
    assert sha256_file(p) == sha256_file(p)
