"""D4 group-aware split leakage checks."""

from __future__ import annotations

from app.dataset.models import ManifestEntry
from app.dataset.split import assign_splits, group_key, validate_no_group_leakage


def _entry(
    doc_id: str,
    *,
    document_type: str = "wwcc",
    issuer: str = "nsw",
    variant: str = "default",
    parent: str | None = None,
) -> ManifestEntry:
    return ManifestEntry(
        doc_id=doc_id,
        document_type=document_type,
        issuer=issuer,
        variant=variant,
        rel_dir=f"aecuscare/{document_type}/{variant}/{doc_id}",
        sha256="a" * 64,
        annotation_status="verified",
        synthetic=True,
        parent_doc_id=parent,
    )


def test_group_key_uses_parent() -> None:
    a = _entry("A1", parent="P1")
    b = _entry("A2", parent="P1")
    assert group_key(a) == group_key(b)


def test_assign_splits_no_leakage() -> None:
    entries = [
        _entry("N1", issuer="nsw", parent="NSW_PACK"),
        _entry("N2", issuer="nsw", parent="NSW_PACK"),
        _entry("V1", issuer="vic"),
        _entry("Q1", issuer="qld"),
        _entry("W1", issuer="wa"),
        _entry("S1", issuer="sa"),
    ]
    # Same parent group must share split; independent issuers may diverge.
    updated, report = assign_splits(
        entries, train=0.5, validation=0.25, test=0.25, seed=1
    )
    assert report.ok
    assert validate_no_group_leakage(updated) == []
    nsw_splits = {e.split for e in updated if e.parent_doc_id == "NSW_PACK"}
    assert len(nsw_splits) == 1
