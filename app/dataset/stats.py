"""Aggregate counts for training_data (no field values)."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from pydantic import ValidationError

from app.dataset.models import ManifestEntry
from app.dataset.paths import manifest_path, resolve_training_root


def collect_stats(root: Path | None = None) -> dict:
    training_root = resolve_training_root(root)
    man = manifest_path(training_root)
    by_type: Counter[str] = Counter()
    by_issuer: Counter[str] = Counter()
    by_source: Counter[str] = Counter()
    by_status: Counter[str] = Counter()
    by_origin: Counter[str] = Counter()
    by_condition: Counter[str] = Counter()
    synthetic = 0
    real = 0
    total = 0

    if not man.exists():
        return {
            "root": str(training_root),
            "total": 0,
            "by_document_type": {},
            "by_issuer": {},
            "by_source_kind": {},
            "by_annotation_status": {},
            "by_capture_origin": {},
            "by_capture_condition": {},
            "synthetic": 0,
            "real": 0,
        }

    for line in man.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = ManifestEntry.model_validate(json.loads(line))
        except (json.JSONDecodeError, ValidationError):
            continue
        total += 1
        by_type[entry.document_type] += 1
        by_issuer[entry.issuer or "unknown"] += 1
        by_source[entry.source_kind or "unknown"] += 1
        by_status[entry.annotation_status] += 1
        by_origin[entry.capture_origin or "unknown"] += 1
        for cond in entry.capture_conditions or []:
            by_condition[cond] += 1
        if entry.synthetic:
            synthetic += 1
        else:
            real += 1

    return {
        "root": str(training_root),
        "total": total,
        "by_document_type": dict(by_type.most_common()),
        "by_issuer": dict(by_issuer.most_common()),
        "by_source_kind": dict(by_source.most_common()),
        "by_annotation_status": dict(by_status.most_common()),
        "by_capture_origin": dict(by_origin.most_common()),
        "by_capture_condition": dict(by_condition.most_common()),
        "synthetic": synthetic,
        "real": real,
    }
