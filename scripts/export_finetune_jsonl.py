#!/usr/bin/env python3
"""Phase 5: export scrubbed instruct JSONL for optional LoRA / fine-tune.

Sources (priority):
  1) Labelled fixtures under tests/fixtures/<type>/
  2) Optional corrections JSONL (field-level; OCR snippet may be absent)

PII scrubbing is best-effort (emails, phones, long digit runs). Review before
uploading to any training host.

Usage:
  python scripts/export_finetune_jsonl.py -o data/finetune_export.jsonl
  python scripts/export_finetune_jsonl.py --types cv,insurance_policy --max-per-type 20
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from app.llm.prompts.candidate_extraction import build_candidate_prompt  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"

_EMAIL = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
_PHONE = re.compile(r"(?<!\d)(?:\+?61|0)\s*\d(?:[\s\-]?\d){7,10}(?!\d)")
_LONG_DIGITS = re.compile(r"\b\d{8,}\b")


def scrub(text: str) -> str:
    out = _EMAIL.sub("[EMAIL]", text or "")
    out = _PHONE.sub("[PHONE]", out)
    out = _LONG_DIGITS.sub("[ID]", out)
    return out


def _clean_fields(fields: dict) -> dict:
    clean = {}
    for k, v in (fields or {}).items():
        if isinstance(v, dict) and "value" in v:
            clean[k] = v.get("value")
        else:
            clean[k] = v
    return clean


def _record(
    *,
    document_type: str,
    text: str,
    fields: dict,
    source: str,
) -> dict:
    allowed = sorted(fields.keys())
    prompt = build_candidate_prompt(
        document_id="train",
        document_type=document_type,
        ocr_text=scrub(text),
        allowed_fields=allowed,
        max_input_chars=settings.LOCAL_LLM_MAX_INPUT_CHARS,
        already_extracted={},
    )
    candidates = [
        {
            "field": key,
            "value": value,
            "evidence_quote": scrub(str(value))[:200] if value is not None else "",
        }
        for key, value in fields.items()
        if value is not None and value != ""
    ]
    completion = json.dumps(
        {
            "document_type": document_type,
            "candidates": candidates,
            "missing_fields": [],
            "warnings": [],
        },
        ensure_ascii=False,
    )
    return {
        "messages": [
            {"role": "system", "content": "Extract grounded JSON field candidates."},
            {"role": "user", "content": prompt},
            {"role": "assistant", "content": completion},
        ],
        "meta": {
            "document_type": document_type,
            "source": source,
            "field_count": len(candidates),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path(settings.FINETUNE_EXPORT_PATH),
    )
    parser.add_argument("--types", type=str, default=None)
    parser.add_argument("--max-per-type", type=int, default=30)
    parser.add_argument(
        "--include-corrections",
        action="store_true",
        help="Also append rows derived from CORRECTIONS_JSONL_PATH (field-level)",
    )
    args = parser.parse_args()

    types_filter = None
    if args.types:
        types_filter = {t.strip() for t in args.types.split(",") if t.strip()}

    rows: list[dict] = []
    counts: dict[str, int] = {}
    if FIXTURES.is_dir():
        for type_dir in sorted(FIXTURES.iterdir()):
            if not type_dir.is_dir() or type_dir.name.startswith("_"):
                continue
            if types_filter and type_dir.name not in types_filter:
                continue
            n = 0
            for path in sorted(type_dir.glob("sample_*.json")):
                if path.name.endswith(".expected.json"):
                    continue
                if n >= args.max_per_type:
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
                dtype = expected.get("document_type") or type_dir.name
                rows.append(
                    _record(
                        document_type=dtype,
                        text=text,
                        fields=fields,
                        source="fixture",
                    )
                )
                n += 1
            if n:
                counts[type_dir.name] = n

    if args.include_corrections:
        corr_path = Path(settings.CORRECTIONS_JSONL_PATH)
        if corr_path.is_file():
            by_doc: dict[str, dict] = {}
            for line in corr_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                doc_id = row.get("document_id") or "unknown"
                bucket = by_doc.setdefault(
                    doc_id,
                    {
                        "document_type": row.get("document_type") or "unknown",
                        "fields": {},
                        "snippet": "",
                    },
                )
                field = row.get("field")
                if field:
                    bucket["fields"][field] = row.get("corrected_value")
                raw = row.get("ocr_raw_text") or ""
                if raw and len(raw) > len(bucket["snippet"]):
                    bucket["snippet"] = str(raw)
            for doc_id, bucket in by_doc.items():
                if types_filter and bucket["document_type"] not in types_filter:
                    continue
                snippet = bucket["snippet"] or " ".join(
                    f"{k}: {v}" for k, v in bucket["fields"].items() if v is not None
                )
                rows.append(
                    _record(
                        document_type=bucket["document_type"],
                        text=snippet,
                        fields=bucket["fields"],
                        source="human_correction",
                    )
                )
            counts["corrections"] = counts.get("corrections", 0) + 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(
        json.dumps(
            {
                "exported": len(rows),
                "by_type": counts,
                "output": str(args.output),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
