#!/usr/bin/env python3
"""Seed extraction_examples from all labelled fixture packs for few-shot RAG.

Walks ``tests/fixtures/<document_type>/sample_*.json`` (+ ``.expected.json``).

Usage:
  python scripts/seed_llm_rag_examples.py
  python scripts/seed_llm_rag_examples.py --memory-only
  python scripts/seed_llm_rag_examples.py --types cv,insurance_policy,unknown
  python scripts/seed_llm_rag_examples.py --max-per-type 8
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.llm.embeddings import embed_text  # noqa: E402
from app.llm.rag.store import (  # noqa: E402
    RagExampleRow,
    clear_memory_store,
    ensure_rag_schema_sync,
    insert_example,
    upsert_memory_example,
)
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402
from app.core.config import settings  # noqa: E402
import asyncio  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"

# Built-in unseen/discovery examples when no unknown fixtures exist.
_UNKNOWN_FALLBACK = [
    (
        "Certificate of Attendance\nName: Sam Lee\nIssued 12 March 2024\nRef AT-991",
        {
            "full_name": "Sam Lee",
            "issue_date": "2024-03-12",
            "document_number": "AT-991",
        },
    ),
    (
        "Policy schedule\nPolicyholder Jane Citizen\nPolicy number POL998877\n"
        "Period of insurance 01/07/2024 to 01/07/2025",
        {
            "full_name": "Jane Citizen",
            "document_number": "POL998877",
            "issue_date": "2024-07-01",
            "expiry_date": "2025-07-01",
        },
    ),
]


def _clean_fields(fields: dict) -> dict:
    return {
        k: (v.get("value") if isinstance(v, dict) and "value" in v else v)
        for k, v in (fields or {}).items()
    }


def _iter_type_dirs(types_filter: set[str] | None) -> list[Path]:
    if not FIXTURES.is_dir():
        return []
    out: list[Path] = []
    for type_dir in sorted(FIXTURES.iterdir()):
        if not type_dir.is_dir() or type_dir.name.startswith("_"):
            continue
        if types_filter and type_dir.name not in types_filter:
            continue
        out.append(type_dir)
    return out


def _seed_row(
    *,
    document_type: str,
    text: str,
    fields: dict,
    memory_only: bool,
) -> None:
    row = RagExampleRow(
        document_type=document_type,
        ocr_snippet=(text or "")[:4000],
        fields_json=fields,
        embedding=embed_text(text or ""),
        source="fixture",
    )
    if memory_only:
        upsert_memory_example(row)
    else:
        insert_example(row)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--memory-only",
        action="store_true",
        help="Seed in-process memory only (no Postgres)",
    )
    parser.add_argument(
        "--types",
        type=str,
        default=None,
        help="Comma-separated document types (default: all fixture packs)",
    )
    parser.add_argument(
        "--max-per-type",
        type=int,
        default=12,
        help="Max samples seeded per document type",
    )
    args = parser.parse_args()

    if not args.memory_only:
        ensure_rag_schema_sync()

    clear_memory_store()
    types_filter = None
    if args.types:
        types_filter = {t.strip() for t in args.types.split(",") if t.strip()}

    counts: dict[str, int] = {}
    for type_dir in _iter_type_dirs(types_filter):
        n = 0
        for path in sorted(type_dir.glob("sample_*.json")):
            if path.name.endswith(".expected.json"):
                continue
            if n >= max(1, args.max_per_type):
                break
            expected_path = path.parent / f"{path.stem}.expected.json"
            if not expected_path.exists():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            expected = json.loads(expected_path.read_text(encoding="utf-8"))
            text = data.get("text") or ""
            if not text.strip():
                continue
            fields = _clean_fields(expected.get("fields") or {})
            doc_type = expected.get("document_type") or type_dir.name
            _seed_row(
                document_type=doc_type,
                text=text,
                fields=fields,
                memory_only=args.memory_only,
            )
            n += 1
        if n:
            counts[type_dir.name] = n

    # Ensure unknown pack exists for unseen RAG.
    want_unknown = types_filter is None or "unknown" in types_filter
    if want_unknown and counts.get("unknown", 0) == 0:
        for text, fields in _UNKNOWN_FALLBACK:
            _seed_row(
                document_type="unknown",
                text=text,
                fields=fields,
                memory_only=args.memory_only,
            )
        counts["unknown"] = len(_UNKNOWN_FALLBACK)

    db_count = None
    if not args.memory_only:
        from app.llm.rag.store import _run_async

        async def _count() -> int:
            eng = create_async_engine(settings.DATABASE_URL, echo=False)
            try:
                async with eng.connect() as conn:
                    result = await conn.execute(
                        text("SELECT COUNT(*) FROM extraction_examples")
                    )
                    return int(result.scalar_one())
            finally:
                await eng.dispose()

        try:
            db_count = int(_run_async(_count()))
        except Exception as exc:  # noqa: BLE001
            print(
                json.dumps(
                    {"warning": "db_count_failed", "reason": type(exc).__name__}
                ),
                file=sys.stderr,
            )
            db_count = None

    print(
        json.dumps(
            {
                "seeded_total": sum(counts.values()),
                "by_type": counts,
                "memory_only": args.memory_only,
                "db_row_count": db_count,
            },
            indent=2,
        )
    )
    if not args.memory_only and db_count == 0:
        print(
            "ERROR: Postgres has 0 extraction_examples rows — RAG will show rag=0. "
            "Check DATABASE_URL / ensure_rag_schema.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
