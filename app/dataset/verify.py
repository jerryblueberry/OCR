"""Mark training docs verified / disputed and sync manifest."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError

from app.dataset.models import DocumentMetadata, ManifestEntry
from app.dataset.paths import aecuscare_root, manifest_path, resolve_training_root
from app.dataset.split import load_manifest, write_manifest


def verify_document(
    *,
    doc_id: str,
    status: str,
    annotator: str | None = None,
    reviewer: str | None = None,
    training_root: Path | None = None,
) -> dict:
    if status not in {"draft", "verified", "disputed"}:
        return {"ok": False, "error": "invalid_status"}
    root = resolve_training_root(training_root)
    meta_path = _find_metadata(root, doc_id)
    if meta_path is None:
        return {"ok": False, "error": "doc_not_found"}
    try:
        meta = DocumentMetadata.model_validate(
            json.loads(meta_path.read_text(encoding="utf-8"))
        )
    except (json.JSONDecodeError, ValidationError) as exc:
        return {"ok": False, "error": f"metadata_invalid:{type(exc).__name__}"}

    data = meta.model_dump()
    ann = data.setdefault("annotation", {})
    ann["status"] = status
    if annotator:
        ann["annotator"] = annotator
    if reviewer:
        ann["reviewer"] = reviewer
    if status == "verified":
        ann["verified_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    updated = DocumentMetadata.model_validate(data)
    meta_path.write_text(updated.model_dump_json(indent=2) + "\n", encoding="utf-8")

    entries = load_manifest(root)
    changed = False
    new_entries: list[ManifestEntry] = []
    for entry in entries:
        if entry.doc_id != doc_id:
            new_entries.append(entry)
            continue
        payload = entry.model_dump()
        payload["annotation_status"] = status  # type: ignore[assignment]
        new_entries.append(ManifestEntry.model_validate(payload))
        changed = True
    if changed:
        write_manifest(root, new_entries)
    else:
        return {"ok": False, "error": "manifest_entry_missing", "doc_id": doc_id}

    return {
        "ok": True,
        "doc_id": doc_id,
        "status": status,
        "annotator": annotator,
        "reviewer": reviewer,
    }


def count_verified_by_type(training_root: Path | None = None) -> dict[str, int]:
    root = resolve_training_root(training_root)
    counts: dict[str, int] = {}
    for entry in load_manifest(root):
        if entry.annotation_status != "verified":
            continue
        counts[entry.document_type] = counts.get(entry.document_type, 0) + 1
    return counts


def _find_metadata(root: Path, doc_id: str) -> Path | None:
    base = aecuscare_root(root)
    if not base.is_dir():
        return None
    for path in base.rglob("metadata.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if data.get("doc_id") == doc_id:
            return path
    # Manifest-relative lookup
    man = manifest_path(root)
    if man.is_file():
        for line in man.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = ManifestEntry.model_validate(json.loads(line))
            except (json.JSONDecodeError, ValidationError):
                continue
            if entry.doc_id != doc_id:
                continue
            candidate = root / entry.rel_dir / "metadata.json"
            if candidate.is_file():
                return candidate
    return None
