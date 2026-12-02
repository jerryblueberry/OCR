"""Retrieve few-shot examples for LLM candidate prompts (LangChain-ready)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.llm.embeddings import embed_text
from app.llm.rag.store import RagExampleRow, search_similar, upsert_memory_example


@dataclass
class FewShotExample:
    document_type: str
    ocr_snippet: str
    fields: dict[str, Any]
    score: float | None = None


def _parse_type_list(raw: str) -> list[str]:
    return [p.strip() for p in (raw or "").split(",") if p.strip()]


def _rag_types_for_request(
    document_type: str,
    *,
    candidate_types: list[str] | None = None,
    unseen: bool = False,
) -> list[str]:
    """
    Known types: search that type only.
    Unknown/unseen: pool classifier candidates + configured fallback types.
    """
    dtype = (document_type or "unknown").strip().lower() or "unknown"
    if not unseen and dtype not in {"unknown", ""}:
        return [dtype]

    pooled: list[str] = []
    for item in candidate_types or []:
        if item and item not in pooled:
            pooled.append(item)
    for item in _parse_type_list(settings.LLM_RAG_UNSEEN_FALLBACK_TYPES):
        if item not in pooled:
            pooled.append(item)
    if "unknown" not in pooled:
        pooled.insert(0, "unknown")
    return pooled


def _ensure_fixture_memory(document_type: str) -> None:
    """Lazy-load synthetic fixtures into memory when store is empty (dev/demo)."""
    from app.llm.rag.store import _MEMORY

    if any(r.document_type == document_type for r in _MEMORY):
        return
    if document_type not in {"cv", "unknown"}:
        return
    root = Path(__file__).resolve().parents[3]
    if document_type == "cv":
        fixture_dir = root / "tests" / "fixtures" / "cv"
        if not fixture_dir.is_dir():
            return
        for path in sorted(fixture_dir.glob("sample_*.json"))[:8]:
            if path.name.endswith(".expected.json"):
                continue
            expected_path = path.parent / f"{path.stem}.expected.json"
            if not expected_path.exists():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            expected = json.loads(expected_path.read_text(encoding="utf-8"))
            text = data.get("text") or ""
            fields = expected.get("fields") or {}
            clean = {
                k: (v.get("value") if isinstance(v, dict) and "value" in v else v)
                for k, v in fields.items()
            }
            upsert_memory_example(
                RagExampleRow(
                    document_type="cv",
                    ocr_snippet=text[:4000],
                    fields_json=clean,
                    embedding=embed_text(text),
                    source="fixture",
                )
            )
        return

    # Minimal unknown/discovery-shaped examples for unseen docs.
    samples = [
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
    for text, fields in samples:
        upsert_memory_example(
            RagExampleRow(
                document_type="unknown",
                ocr_snippet=text,
                fields_json=fields,
                embedding=embed_text(text),
                source="fixture",
            )
        )


def retrieve_few_shot_examples(
    *,
    document_type: str,
    ocr_text: str,
    top_k: int | None = None,
    candidate_types: list[str] | None = None,
    unseen: bool = False,
) -> list[FewShotExample]:
    """Caller must already decide RAG is allowed (see ``rag_allowed``)."""
    types = _rag_types_for_request(
        document_type,
        candidate_types=candidate_types,
        unseen=unseen or document_type in {"unknown", ""},
    )
    try:
        for dtype in types[:6]:
            _ensure_fixture_memory(dtype)
    except Exception:  # noqa: BLE001
        pass
    k = top_k if top_k is not None else settings.LLM_RAG_TOP_K
    rows: list[RagExampleRow] = search_similar(
        document_type=types[0],
        document_types=types,
        query_text=ocr_text,
        top_k=k,
    )
    out: list[FewShotExample] = []
    for row in rows:
        out.append(
            FewShotExample(
                document_type=row.document_type,
                ocr_snippet=row.ocr_snippet[:2000],
                fields=row.fields_json,
            )
        )
    return out


def retrieve_as_langchain_documents(
    *,
    document_type: str,
    ocr_text: str,
    top_k: int | None = None,
    candidate_types: list[str] | None = None,
    unseen: bool = False,
) -> list[Any]:
    """LangChain Document list for chains / debugging."""
    from app.llm.chains.candidate_chain import examples_to_langchain_docs

    return examples_to_langchain_docs(
        retrieve_few_shot_examples(
            document_type=document_type,
            ocr_text=ocr_text,
            top_k=top_k,
            candidate_types=candidate_types,
            unseen=unseen,
        )
    )
