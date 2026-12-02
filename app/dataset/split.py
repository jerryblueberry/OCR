"""Group-aware train/validation/test split (issuer + variant + parent_doc_id)."""

from __future__ import annotations

import json
import random
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from app.dataset.models import ManifestEntry
from app.dataset.paths import annotations_dir, manifest_path, resolve_training_root


@dataclass
class SplitReport:
    ok: bool = True
    groups: int = 0
    train: int = 0
    validation: int = 0
    test: int = 0
    challenge: int = 0
    leakage: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def group_key(entry: ManifestEntry) -> str:
    """Leakage unit: same issuer/variant/parent stay together."""
    parent = entry.parent_doc_id or entry.doc_id
    issuer = entry.issuer or "unknown"
    variant = entry.variant or "default"
    return f"{entry.document_type}|{issuer}|{variant}|{parent}"


def assign_splits(
    entries: list[ManifestEntry],
    *,
    train: float = 0.7,
    validation: float = 0.15,
    test: float = 0.15,
    seed: int = 42,
    challenge_fraction: float = 0.0,
) -> tuple[list[ManifestEntry], SplitReport]:
    if abs(train + validation + test - 1.0) > 1e-6:
        raise ValueError("train+validation+test must sum to 1.0")
    if challenge_fraction < 0 or challenge_fraction >= 1:
        raise ValueError("challenge_fraction must be in [0, 1)")

    by_group: dict[str, list[ManifestEntry]] = defaultdict(list)
    for entry in entries:
        by_group[group_key(entry)].append(entry)

    groups = list(by_group.keys())
    rng = random.Random(seed)
    rng.shuffle(groups)

    n = len(groups)
    n_challenge = int(round(n * challenge_fraction)) if challenge_fraction else 0
    rem = n - n_challenge
    n_train = int(round(rem * train))
    n_val = int(round(rem * validation))
    # Remainder to test so counts sum to rem
    n_test = rem - n_train - n_val
    if n_test < 0:
        n_train = max(0, n_train + n_test)
        n_test = 0

    assignment: dict[str, str] = {}
    for i, g in enumerate(groups):
        if i < n_challenge:
            assignment[g] = "challenge"
        elif i < n_challenge + n_train:
            assignment[g] = "train"
        elif i < n_challenge + n_train + n_val:
            assignment[g] = "validation"
        else:
            assignment[g] = "test"

    updated: list[ManifestEntry] = []
    report = SplitReport(groups=n)
    split_of_group = assignment
    for g, members in by_group.items():
        split = split_of_group[g]  # type: ignore[assignment]
        for entry in members:
            data = entry.model_dump()
            data["split"] = split
            updated.append(ManifestEntry.model_validate(data))
        if split == "train":
            report.train += len(members)
        elif split == "validation":
            report.validation += len(members)
        elif split == "test":
            report.test += len(members)
        else:
            report.challenge += len(members)

    report.leakage = validate_no_group_leakage(updated)
    report.ok = len(report.leakage) == 0
    if n < 3:
        report.warnings.append(
            "fewer than 3 groups — splits may be empty; collect more issuer/variant diversity"
        )
    return updated, report


def validate_no_group_leakage(entries: list[ManifestEntry]) -> list[str]:
    """Each group key must appear in at most one split."""
    seen: dict[str, str] = {}
    errors: list[str] = []
    for entry in entries:
        if entry.split is None:
            continue
        g = group_key(entry)
        prev = seen.get(g)
        if prev is None:
            seen[g] = entry.split
        elif prev != entry.split:
            errors.append(f"group_leakage group={g} splits={prev},{entry.split}")
    return errors


def load_manifest(root: Path) -> list[ManifestEntry]:
    path = manifest_path(root)
    if not path.is_file():
        return []
    out: list[ManifestEntry] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(ManifestEntry.model_validate(json.loads(line)))
        except (json.JSONDecodeError, ValidationError):
            continue
    return out


def write_manifest(root: Path, entries: list[ManifestEntry]) -> Path:
    path = manifest_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for entry in entries:
            fh.write(entry.model_dump_json() + "\n")
    return path


def write_split_lists(root: Path, entries: list[ManifestEntry]) -> dict[str, Path]:
    """Write doc_id lists under training_data/splits/."""
    splits_dir = root / "splits"
    splits_dir.mkdir(parents=True, exist_ok=True)
    buckets: dict[str, list[str]] = defaultdict(list)
    for entry in entries:
        if entry.split:
            buckets[entry.split].append(entry.doc_id)
    written: dict[str, Path] = {}
    for name, ids in buckets.items():
        target = splits_dir / f"{name}.txt"
        target.write_text("\n".join(sorted(ids)) + ("\n" if ids else ""), encoding="utf-8")
        written[name] = target
    # Also dump group map for audits (no PII paths).
    group_map = {
        group_key(e): {"split": e.split, "doc_id": e.doc_id, "type": e.document_type}
        for e in entries
    }
    map_path = annotations_dir(root) / "split_groups.json"
    map_path.write_text(json.dumps(group_map, indent=2) + "\n", encoding="utf-8")
    written["groups"] = map_path
    return written


def run_split(
    training_root: Path | None = None,
    *,
    train: float = 0.7,
    validation: float = 0.15,
    test: float = 0.15,
    seed: int = 42,
    challenge_fraction: float = 0.0,
) -> SplitReport:
    root = resolve_training_root(training_root)
    entries = load_manifest(root)
    if not entries:
        report = SplitReport(ok=False)
        report.warnings.append("empty_manifest")
        return report
    updated, report = assign_splits(
        entries,
        train=train,
        validation=validation,
        test=test,
        seed=seed,
        challenge_fraction=challenge_fraction,
    )
    write_manifest(root, updated)
    write_split_lists(root, updated)
    return report
