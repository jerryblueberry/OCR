"""Real-world / manifest eval — kept separate from synthetic fixture scoring."""

from __future__ import annotations

import hashlib
import json
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.classifiers.rules_classifier import classify_document
from app.dataset.models import GroundTruth, ManifestEntry
from app.eval.metrics import (
    SampleResult,
    aggregate,
    format_markdown,
    score_field_state,
    summary_dict,
)
from app.extractors.dispatch import extract_for_type
from app.ocr.factory import get_ocr_engine


def run_manifest_eval(
    *,
    manifest: Path,
    input_root: Path,
    timed: bool = False,
    slice_keys: list[str] | None = None,
    failures_dir: Path | None = None,
) -> dict[str, Any]:
    entries = _load_manifest(manifest)
    results: list[SampleResult] = []
    slice_buckets: dict[str, list[SampleResult]] = defaultdict(list)
    failures: list[dict[str, Any]] = []
    slice_keys = slice_keys or ["document_type"]

    for entry in entries:
        doc_dir = input_root / entry.rel_dir
        gt_path = doc_dir / "ground_truth.json"
        meta_path = doc_dir / "metadata.json"
        if not gt_path.is_file():
            continue
        try:
            ground = GroundTruth.model_validate(
                json.loads(gt_path.read_text(encoding="utf-8"))
            )
        except (json.JSONDecodeError, ValidationError):
            continue
        meta = {}
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                meta = {}

        text = _load_text(doc_dir)
        expected_type = ground.document_type or entry.document_type
        started = time.perf_counter()
        classification = classify_document(text, hinted_document_type=expected_type)
        fields, _warnings, status, _extras = extract_for_type(
            expected_type, text, source_page=1
        )
        elapsed = (time.perf_counter() - started) * 1000

        quality = (
            (meta.get("capture") or {}).get("origin")
            or entry.capture_origin
            or "unknown"
        )
        sample = SampleResult(
            document_type=expected_type,
            classification_ok=classification["document_type"] == expected_type,
            latency_ms=elapsed if timed else None,
            extraction_status=status,
            quality=str(quality),
        )
        wrong_keys: list[str] = []
        for key, expected_field in ground.fields.items():
            actual = fields.get(key)
            actual_value = None if actual is None else actual.value
            conf = None if actual is None else actual.confidence
            outcome = score_field_state(
                key,
                expected_field.model_dump(),
                actual_value,
                confidence=conf,
            )
            sample.fields.append(outcome)
            if outcome.wrong:
                wrong_keys.append(key)
        results.append(sample)

        slice_label = _slice_label(entry, meta, slice_keys)
        slice_buckets[slice_label].append(sample)

        if wrong_keys and status == "completed":
            failures.append(
                {
                    "doc_id": entry.doc_id,
                    "document_type": expected_type,
                    "status": status,
                    "wrong_field_count": len(wrong_keys),
                    "wrong_field_keys_hash": hashlib.sha256(
                        ",".join(sorted(wrong_keys)).encode()
                    ).hexdigest()[:16],
                }
            )

    per_type = aggregate(results)
    summary = summary_dict(per_type)
    summary["suite"] = "real_world"
    summary["n_docs"] = len(results)
    summary["completion_rate"] = _completion_rate(results)
    summary["slices"] = {
        label: summary_dict(aggregate(samples))
        for label, samples in sorted(slice_buckets.items())
    }

    if failures_dir is not None:
        failures_dir.mkdir(parents=True, exist_ok=True)
        (failures_dir / "failures.json").write_text(
            json.dumps(failures, indent=2) + "\n", encoding="utf-8"
        )
        summary["failures_written"] = len(failures)

    summary["markdown"] = format_markdown(summary)
    return summary


def compare_baseline(current: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """Return regression messages (empty if current is not worse)."""
    messages: list[str] = []
    cur_exact = float(current.get("overall_field_exact") or 0.0)
    base_exact = float(baseline.get("overall_field_exact") or 0.0)
    if cur_exact + 1e-9 < base_exact:
        messages.append(
            f"field_exact regression {cur_exact:.3f} < baseline {base_exact:.3f}"
        )
    cur_wrong = float(current.get("wrong_but_completed_rate") or 0.0)
    base_wrong = float(baseline.get("wrong_but_completed_rate") or 0.0)
    if cur_wrong > base_wrong + 1e-12:
        messages.append(
            f"wrong@completed regression {cur_wrong:.4f} > baseline {base_wrong:.4f}"
        )
    return messages


def _load_manifest(path: Path) -> list[ManifestEntry]:
    entries: list[ManifestEntry] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(ManifestEntry.model_validate(json.loads(line)))
        except (json.JSONDecodeError, ValidationError):
            continue
    return entries


def _load_text(doc_dir: Path) -> str:
    for name in ("ocr_tesseract.json", "ocr_rapidocr.json"):
        path = doc_dir / name
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        text = data.get("full_text")
        if isinstance(text, str) and text.strip():
            return text
    # Fallback: OCR first rendered page.
    pages = sorted((doc_dir / "pages").glob("page_*.png")) if (doc_dir / "pages").is_dir() else []
    if pages:
        engine = get_ocr_engine("tesseract")
        result = engine.extract_text(pages[0].read_bytes())
        return result.text or ""
    return ""


def _slice_label(entry: ManifestEntry, meta: dict, keys: list[str]) -> str:
    parts: list[str] = []
    capture = meta.get("capture") or {}
    for key in keys:
        if key == "document_type":
            parts.append(entry.document_type)
        elif key == "issuer":
            parts.append(entry.issuer or meta.get("issuer") or "unknown")
        elif key == "capture":
            origin = entry.capture_origin or capture.get("origin") or "unknown"
            conds = entry.capture_conditions or capture.get("conditions") or []
            parts.append(f"{origin}+{'+'.join(conds) if conds else 'na'}")
        else:
            parts.append(str(meta.get(key) or "unknown"))
    return "|".join(parts)


def _completion_rate(results: list[SampleResult]) -> float:
    if not results:
        return 0.0
    completed = sum(1 for r in results if r.extraction_status == "completed")
    return completed / len(results)
