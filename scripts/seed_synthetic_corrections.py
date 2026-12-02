#!/usr/bin/env python3
"""Seed data/corrections.jsonl with synthetic reviewer adaptations from fixtures.

Creates (ocr_value wrong → corrected_value right) rows so the LightGBM ranker
learns common OCR / label-spill mistakes without waiting for live PATCH traffic.

Usage (from repo root):
  python scripts/seed_synthetic_corrections.py
  python scripts/seed_synthetic_corrections.py --append
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
OUT = ROOT / "data" / "corrections.jsonl"

_DATE_RE = re.compile(
    r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{2,4}|\d{4}-\d{2}-\d{2}"
)


def _ocr_noise(value: str) -> list[str]:
    """Plausible OCR misreads of a correct value."""
    out: list[str] = []
    if not value:
        return out
    swapped = (
        value.replace("0", "O")
        .replace("1", "l")
        .replace("5", "S")
        .replace("8", "B")
    )
    if swapped != value:
        out.append(swapped)
    if " " in value:
        out.append(value.replace(" ", ""))
        out.append(re.sub(r"\s+", "  ", value))
    if len(value) > 4:
        out.append(value[:-1])  # truncation
        out.append(value + value[-1])  # duplication
    if _DATE_RE.fullmatch(value.strip()):
        out.extend(["November", "VEMBER", "01/01/1990"])
    if any(ch.isdigit() for ch in value):
        out.append(re.sub(r"\d", "0", value)[:24])
        out.append("TASMANIA")
    if re.search(r"[A-Za-z]", value):
        out.append(value.upper()[: min(12, len(value))][::-1])
        out.append("Certificate of Completion")
        out.append("Applicant Name")
    # Dedupe / drop equals
    seen = {value.lower()}
    unique: list[str] = []
    for item in out:
        item = item.strip()
        if not item or item.lower() in seen:
            continue
        seen.add(item.lower())
        unique.append(item)
    return unique[:6]


def _iter_expected() -> list[tuple[str, str, str, str]]:
    """(document_type, sample_stem, field, correct_value)."""
    rows: list[tuple[str, str, str, str]] = []
    if not FIXTURES.exists():
        return rows
    for type_dir in sorted(FIXTURES.iterdir()):
        if not type_dir.is_dir() or type_dir.name.startswith("_"):
            continue
        for expected_path in sorted(type_dir.glob("*.expected.json")):
            data = json.loads(expected_path.read_text(encoding="utf-8"))
            doc_type = data.get("document_type") or type_dir.name
            stem = expected_path.name.replace(".expected.json", "")
            for key, value in (data.get("fields") or {}).items():
                if value is None or isinstance(value, list):
                    continue
                text = str(value).strip()
                if len(text) < 2:
                    continue
                rows.append((doc_type, stem, key, text))
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--append",
        action="store_true",
        help="Append to existing corrections.jsonl instead of rewriting",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=OUT,
        help="Output JSONL path",
    )
    args = parser.parse_args(argv)

    now = datetime.now(timezone.utc).isoformat()
    lines: list[str] = []
    for doc_type, stem, field, correct in _iter_expected():
        for noise in _ocr_noise(correct):
            row = {
                "at": now,
                "document_id": f"synthetic::{doc_type}::{stem}",
                "document_type": doc_type,
                "pipeline_version": "synthetic-seed",
                "field": field,
                "ocr_value": noise,
                "ocr_raw_text": noise,
                "ocr_confidence": 0.45,
                "ocr_source": "synthetic_noise",
                "bbox": None,
                "corrected_value": correct,
                "corrected_raw_text": correct,
                "reviewer_id": "synthetic-seed",
            }
            lines.append(json.dumps(row, ensure_ascii=False))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if args.append and args.out.exists() else "w"
    with args.out.open(mode, encoding="utf-8") as fh:
        for line in lines:
            fh.write(line + "\n")
    print(f"Wrote {len(lines)} synthetic corrections → {args.out} (mode={mode})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
