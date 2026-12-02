"""Real-world eval path uses field-state GT and stays suite-separated."""

from __future__ import annotations

import json
from pathlib import Path

from app.eval.real_world import compare_baseline, run_manifest_eval


def test_manifest_eval_empty_ok(tmp_path: Path):
    man = tmp_path / "manifest.jsonl"
    man.write_text("", encoding="utf-8")
    summary = run_manifest_eval(manifest=man, input_root=tmp_path)
    assert summary["suite"] == "real_world"
    assert summary["n_docs"] == 0


def test_manifest_eval_scores_state_gt(tmp_path: Path):
    root = tmp_path / "training_data"
    rel = "aecuscare/vaccination/air/VACC_0001"
    doc = root / rel
    doc.mkdir(parents=True)
    gt = {
        "document_type": "vaccination",
        "fields": {
            "full_name": {"state": "present", "value": "Nobody"},
            "vaccine_name": {"state": "unreadable"},
        },
    }
    (doc / "ground_truth.json").write_text(json.dumps(gt), encoding="utf-8")
    (doc / "metadata.json").write_text(
        json.dumps(
            {
                "doc_id": "VACC_0001",
                "document_type": "vaccination",
                "capture": {"origin": "synthetic", "conditions": ["clean"]},
            }
        ),
        encoding="utf-8",
    )
    (doc / "ocr_tesseract.json").write_text(
        json.dumps(
            {
                "full_text": (
                    "Australian Immunisation Register Name Nobody "
                    "COVID-19 Vaccine Dose 1 Vaccine COMIRNATY "
                    "Date given 01 Feb 2022 Issued by Services Australia"
                )
            }
        ),
        encoding="utf-8",
    )
    man = root / "annotations" / "manifest.jsonl"
    man.parent.mkdir(parents=True)
    man.write_text(
        json.dumps(
            {
                "doc_id": "VACC_0001",
                "document_type": "vaccination",
                "rel_dir": rel,
                "sha256": "a" * 64,
                "annotation_status": "draft",
                "synthetic": True,
                "issuer": "services_australia",
                "capture_origin": "synthetic",
                "capture_conditions": ["clean"],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    summary = run_manifest_eval(
        manifest=man,
        input_root=root,
        slice_keys=["document_type", "issuer"],
        failures_dir=tmp_path / "failures",
    )
    assert summary["suite"] == "real_world"
    assert summary["n_docs"] == 1
    assert "vaccination" in summary["types"]


def test_compare_baseline_detects_regression():
    current = {"overall_field_exact": 0.9, "wrong_but_completed_rate": 0.02}
    baseline = {"overall_field_exact": 0.95, "wrong_but_completed_rate": 0.01}
    msgs = compare_baseline(current, baseline)
    assert any("field_exact" in m for m in msgs)
    assert any("wrong@completed" in m for m in msgs)
