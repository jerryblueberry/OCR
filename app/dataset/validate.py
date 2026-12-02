"""Schema + referential validation for training_data."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from app.dataset.models import DocumentMetadata, GroundTruth, ManifestEntry
from app.dataset.paths import (
    aecuscare_root,
    manifest_path,
    resolve_training_root,
)


@dataclass
class ValidationReport:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    checked_docs: int = 0
    checked_manifest: int = 0


def validate_training_root(root: Path | None = None) -> ValidationReport:
    training_root = resolve_training_root(root)
    report = ValidationReport(ok=True)
    if not training_root.exists():
        report.ok = False
        report.errors.append(f"training root missing: {training_root}")
        return report

    man = manifest_path(training_root)
    entries: list[ManifestEntry] = []
    if man.exists():
        for line_no, line in enumerate(
            man.read_text(encoding="utf-8").splitlines(), start=1
        ):
            line = line.strip()
            if not line:
                continue
            try:
                raw = json.loads(line)
                entries.append(ManifestEntry.model_validate(raw))
            except (json.JSONDecodeError, ValidationError) as exc:
                report.ok = False
                report.errors.append(f"manifest L{line_no}: {type(exc).__name__}")
        report.checked_manifest = len(entries)
    else:
        report.warnings.append("manifest.jsonl not present yet")

    seen_sha: set[str] = set()
    for entry in entries:
        if entry.sha256 in seen_sha:
            report.ok = False
            report.errors.append(f"duplicate sha256 in manifest: {entry.doc_id}")
        seen_sha.add(entry.sha256)
        doc_dir = training_root / entry.rel_dir
        if not doc_dir.is_dir():
            report.ok = False
            report.errors.append(f"missing doc dir for {entry.doc_id}")
            continue
        meta_path = doc_dir / "metadata.json"
        gt_path = doc_dir / "ground_truth.json"
        if not meta_path.is_file():
            report.ok = False
            report.errors.append(f"missing metadata.json for {entry.doc_id}")
            continue
        if not gt_path.is_file():
            report.ok = False
            report.errors.append(f"missing ground_truth.json for {entry.doc_id}")
            continue
        try:
            meta = DocumentMetadata.model_validate(
                json.loads(meta_path.read_text(encoding="utf-8"))
            )
            GroundTruth.model_validate(json.loads(gt_path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, ValidationError) as exc:
            report.ok = False
            report.errors.append(f"{entry.doc_id}: {type(exc).__name__}")
            continue
        if meta.doc_id != entry.doc_id:
            report.ok = False
            report.errors.append(f"{entry.doc_id}: metadata.doc_id mismatch")
        if meta.sha256 != entry.sha256:
            report.ok = False
            report.errors.append(f"{entry.doc_id}: sha256 mismatch vs manifest")
        originals = list(doc_dir.glob("original.*"))
        if not originals:
            report.ok = False
            report.errors.append(f"{entry.doc_id}: missing original.*")
        report.checked_docs += 1

    # Orphan dirs under aecuscare without manifest (warn only).
    ac = aecuscare_root(training_root)
    if ac.exists():
        for meta_file in ac.rglob("metadata.json"):
            doc_dir = meta_file.parent
            rel = doc_dir.relative_to(training_root).as_posix()
            if not any(e.rel_dir == rel for e in entries):
                report.warnings.append(f"orphan doc dir not in manifest: {rel}")

    return report


def validate_metadata_dict(data: dict) -> DocumentMetadata:
    return DocumentMetadata.model_validate(data)


def validate_ground_truth_dict(data: dict) -> GroundTruth:
    return GroundTruth.model_validate(data)
