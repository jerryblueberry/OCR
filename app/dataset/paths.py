"""Dataset path helpers."""

from __future__ import annotations

from pathlib import Path

from app.dataset import DEFAULT_TRAINING_ROOT


def resolve_training_root(root: Path | None = None) -> Path:
    return (root or DEFAULT_TRAINING_ROOT).resolve()


def aecuscare_root(training_root: Path) -> Path:
    return training_root / "aecuscare"


def annotations_dir(training_root: Path) -> Path:
    return training_root / "annotations"


def manifest_path(training_root: Path) -> Path:
    return annotations_dir(training_root) / "manifest.jsonl"


def document_dir(
    training_root: Path,
    *,
    document_type: str,
    variant: str,
    doc_id: str,
) -> Path:
    safe_type = _safe_segment(document_type)
    safe_variant = _safe_segment(variant or "default")
    safe_id = _safe_segment(doc_id)
    return aecuscare_root(training_root) / safe_type / safe_variant / safe_id


def _safe_segment(value: str) -> str:
    cleaned = "".join(
        ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in value.strip()
    )
    return cleaned[:80] or "unknown"
