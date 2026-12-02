#!/usr/bin/env python3
"""Offline local-LLM benchmark against CV fixtures (Ollama optional).

Usage:
  # Baseline only (no Ollama) — always safe:
  python scripts/benchmark_local_llm.py --baseline-only

  # Live Ollama (requires ollama serve + pulled model):
  ENABLE_LOCAL_LLM=true python scripts/benchmark_local_llm.py \\
    --model qwen2.5:0.5b --base-url http://127.0.0.1:11434

Does not download models. Does not write PII to stdout beyond field keys/metrics.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import settings  # noqa: E402
from app.eval.metrics import FieldOutcome, SampleResult, TypeStats, aggregate  # noqa: E402
from app.extractors.dispatch import extract_for_type  # noqa: E402


def _load_cv_fixtures() -> list[tuple[Path, dict, dict]]:
    fixture_dir = ROOT / "tests" / "fixtures" / "cv"
    rows: list[tuple[Path, dict, dict]] = []
    for path in sorted(fixture_dir.glob("sample_*.json")):
        if path.name.endswith(".expected.json"):
            continue
        expected_path = path.with_suffix(".expected.json")
        if not expected_path.exists():
            # some use sample_01.expected.json alongside sample_01.json
            expected_path = path.parent / f"{path.stem}.expected.json"
        if not expected_path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        expected = json.loads(expected_path.read_text(encoding="utf-8"))
        rows.append((path, data, expected))
    return rows


def _score_sample(
    *,
    document_type: str,
    fields: dict,
    status: str,
    expected: dict,
    latency_ms: float,
    quality: str,
) -> SampleResult:
    exp_fields = expected.get("fields") or expected.get("expected_fields") or {}
    sample = SampleResult(
        document_type=document_type,
        classification_ok=True,
        latency_ms=latency_ms,
        extraction_status=status,
        quality=quality,
    )
    for key, exp_val in exp_fields.items():
        if isinstance(exp_val, dict) and "value" in exp_val:
            exp_val = exp_val["value"]
        got = fields.get(key)
        got_val = got.value if got is not None else None
        conf = got.confidence if got is not None else None
        if got_val is None and exp_val is None:
            sample.fields.append(
                FieldOutcome(key=key, exact=True, missing=False, wrong=False, confidence=conf)
            )
        elif got_val is None:
            sample.fields.append(
                FieldOutcome(key=key, exact=False, missing=True, wrong=False, confidence=conf)
            )
        elif _values_equal(got_val, exp_val):
            sample.fields.append(
                FieldOutcome(key=key, exact=True, missing=False, wrong=False, confidence=conf)
            )
        else:
            sample.fields.append(
                FieldOutcome(key=key, exact=False, missing=False, wrong=True, confidence=conf)
            )
    return sample


def _values_equal(got: object, exp: object) -> bool:
    if isinstance(got, list) and isinstance(exp, list):
        return [str(x).strip().lower() for x in got] == [
            str(x).strip().lower() for x in exp
        ]
    return str(got).strip().lower() == str(exp).strip().lower()


def run_config(label: str, *, enable_llm: bool, model: str, base_url: str) -> dict:
    settings.ENABLE_LOCAL_LLM = enable_llm
    if enable_llm:
        settings.LOCAL_LLM_MODEL = model
        settings.LOCAL_LLM_BASE_URL = base_url

    samples: list[SampleResult] = []
    llm_calls = 0
    llm_errors = 0
    for _path, data, expected in _load_cv_fixtures():
        text = data.get("text") or ""
        hinted = data.get("hinted_document_type") or "cv"
        t0 = time.perf_counter()
        fields, warnings, status, extras = extract_for_type(
            hinted, text, source_page=1
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0
        if extras.get("local_llm_accepted") is not None or extras.get("local_llm_error"):
            llm_calls += 1
        if extras.get("local_llm_error"):
            llm_errors += 1
        samples.append(
            _score_sample(
                document_type=hinted,
                fields=fields,
                status=status,
                expected=expected,
                latency_ms=latency_ms,
                quality=data.get("quality") or "synthetic",
            )
        )
        _ = warnings  # keep interface; metrics ignore warning text (may contain values)

    stats: dict[str, TypeStats] = aggregate(samples)
    cv = stats.get("cv") or TypeStats()
    wrong_completed = 0.0
    if cv.completed_fields:
        wrong_completed = cv.wrong_completed_fields / cv.completed_fields
    field_em = (cv.field_exact / cv.field_total) if cv.field_total else 0.0
    lat = sorted(cv.latency_ms)
    p50 = lat[len(lat) // 2] if lat else None
    p95 = lat[int(len(lat) * 0.95)] if lat else None
    return {
        "label": label,
        "enable_llm": enable_llm,
        "model": model if enable_llm else None,
        "n": cv.n,
        "field_exact_match": round(field_em, 4),
        "wrong_at_completed": round(wrong_completed, 4),
        "needs_review": cv.needs_review,
        "completed": cv.completed,
        "latency_p50_ms": round(p50, 1) if p50 is not None else None,
        "latency_p95_ms": round(p95, 1) if p95 is not None else None,
        "llm_related_docs": llm_calls,
        "llm_errors": llm_errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-only", action="store_true")
    parser.add_argument("--model", default=settings.LOCAL_LLM_MODEL)
    parser.add_argument("--base-url", default=settings.LOCAL_LLM_BASE_URL)
    parser.add_argument(
        "--models",
        nargs="*",
        default=None,
        help="Additional models to compare when not --baseline-only",
    )
    args = parser.parse_args()

    results = [
        run_config("baseline_A", enable_llm=False, model=args.model, base_url=args.base_url)
    ]
    if not args.baseline_only:
        models = args.models or [args.model, "qwen2.5:1.5b"]
        # de-dupe preserve order
        seen: set[str] = set()
        ordered: list[str] = []
        for m in models:
            if m not in seen:
                seen.add(m)
                ordered.append(m)
        for i, model in enumerate(ordered):
            label = f"experiment_{chr(ord('B') + i)}"
            results.append(
                run_config(
                    label, enable_llm=True, model=model, base_url=args.base_url
                )
            )

    print(json.dumps({"results": results}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
