"""Score extractors against labelled fixtures without logging PII values."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from app.classifiers.rules_classifier import classify_document
from app.core.config import settings
from app.eval.issuer_holdout import run_issuer_holdout
from app.eval.metrics import (
    SampleResult,
    aggregate,
    aggregate_by_quality,
    format_markdown,
    score_field,
    summary_dict,
)
from app.eval.real_world import compare_baseline, run_manifest_eval
from app.extractors.dispatch import extract_for_type

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
DEFAULT_MIN_FIELD_EXACT = 0.95


def _quality_tag(sample: dict, expected: dict) -> str:
    meta = sample.get("meta") or expected.get("meta") or {}
    q = (
        sample.get("quality")
        or expected.get("quality")
        or meta.get("quality")
        or "synthetic"
    )
    return str(q)


def _load_cases(
    types_filter: set[str] | None = None,
) -> list[tuple[str, dict, dict]]:
    cases: list[tuple[str, dict, dict]] = []
    if not FIXTURES.exists():
        return cases
    for type_dir in sorted(FIXTURES.iterdir()):
        if not type_dir.is_dir() or type_dir.name.startswith("_"):
            continue
        if types_filter and type_dir.name not in types_filter:
            continue
        for sample in sorted(type_dir.glob("*.json")):
            if sample.name.endswith(".expected.json"):
                continue
            expected_path = sample.with_name(
                sample.name.replace(".json", ".expected.json")
            )
            if not expected_path.exists():
                continue
            sample_data = json.loads(sample.read_text(encoding="utf-8"))
            expected = json.loads(expected_path.read_text(encoding="utf-8"))
            cases.append((type_dir.name, sample_data, expected))
    return cases


def run_eval(
    *,
    timed: bool = False,
    min_field_exact: float = DEFAULT_MIN_FIELD_EXACT,
    max_wrong_completed: float | None = None,
    min_high_conf_accuracy: float | None = None,
    types_filter: set[str] | None = None,
    per_type_min_exact: float | None = None,
) -> tuple[dict, int]:
    cases = _load_cases(types_filter=types_filter)
    if not cases:
        print("No fixtures found.")
        return {"overall_field_exact": 1.0, "types": {}, "suite": "synthetic"}, 0

    max_wc = (
        settings.EVAL_MAX_WRONG_COMPLETED
        if max_wrong_completed is None
        else max_wrong_completed
    )
    min_hca = (
        settings.EVAL_MIN_HIGH_CONF_ACCURACY
        if min_high_conf_accuracy is None
        else min_high_conf_accuracy
    )

    results: list[SampleResult] = []
    for doc_type, sample, expected in cases:
        text = sample["text"]
        expected_type = expected.get("document_type", doc_type)
        started = time.perf_counter()
        classification = classify_document(text, sample.get("hinted_document_type"))
        fields, _warnings, status, _extras = extract_for_type(
            expected_type,
            text,
            source_page=1,
        )
        elapsed = (time.perf_counter() - started) * 1000

        sample_result = SampleResult(
            document_type=doc_type,
            classification_ok=classification["document_type"] == expected_type,
            latency_ms=elapsed if timed else None,
            extraction_status=status,
            quality=_quality_tag(sample, expected),
        )
        for key, expected_value in expected.get("fields", {}).items():
            actual = fields.get(key)
            actual_value = None if actual is None else actual.value
            conf = None if actual is None else actual.confidence
            sample_result.fields.append(
                score_field(key, expected_value, actual_value, confidence=conf)
            )
        results.append(sample_result)

    per_type = aggregate(results)
    by_quality = aggregate_by_quality(results)
    summary = summary_dict(per_type, by_quality=by_quality)
    summary["suite"] = "synthetic"

    exit_code = 0
    if summary["overall_field_exact"] + 1e-9 < min_field_exact:
        exit_code = 1
    if summary.get("wrong_but_completed_rate", 0) > max_wc + 1e-12:
        exit_code = 1
    hca = summary.get("high_conf_accuracy")
    if hca is not None and hca + 1e-9 < min_hca:
        exit_code = 1
    failing_types: list[str] = []
    if per_type_min_exact is not None:
        for dtype, stats in (summary.get("types") or {}).items():
            exact = float(stats.get("field_exact") or 0.0)
            if exact + 1e-9 < per_type_min_exact:
                failing_types.append(dtype)
                exit_code = 1
        summary["per_type_min_exact"] = per_type_min_exact
        summary["failing_types"] = failing_types
    return summary, exit_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AecusCare OCR fixture / real-world eval")
    parser.add_argument(
        "--timed",
        action="store_true",
        help="Record per-sample wall latency (p50/p95 in summary)",
    )
    parser.add_argument(
        "--min-field-exact",
        type=float,
        default=DEFAULT_MIN_FIELD_EXACT,
        help="Fail (exit 1) if overall field exact-match is below this",
    )
    parser.add_argument(
        "--max-wrong-completed",
        type=float,
        default=None,
        help="Fail if wrong-but-completed rate exceeds this (default from settings)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print JSON summary instead of markdown table",
    )
    parser.add_argument(
        "--issuer-holdout",
        action="store_true",
        help="Run issuer-held-out generalisation eval",
    )
    parser.add_argument(
        "--holdout-issuer",
        type=str,
        default=None,
        help="Specific issuer to hold out (requires --issuer-holdout)",
    )
    parser.add_argument(
        "--gate-issuer-holdout",
        action="store_true",
        help="Exit 1 if issuer-holdout field exact is below --min-field-exact",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="Real-world mode: path to annotations/manifest.jsonl",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Root containing rel_dir paths from the manifest (default: training_data)",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Write JSON report to this path",
    )
    parser.add_argument(
        "--slice",
        type=str,
        default="document_type",
        help="Comma-separated slice keys: document_type,issuer,capture",
    )
    parser.add_argument(
        "--failures-dir",
        type=Path,
        default=None,
        help="Write redacted failure stubs for wrong@completed cases",
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        default=None,
        help="Compare report against a previous JSON baseline; exit 1 on regression",
    )
    parser.add_argument(
        "--types",
        type=str,
        default=None,
        help="Comma-separated fixture types to score (default: all)",
    )
    parser.add_argument(
        "--per-type-min-exact",
        type=float,
        default=None,
        help="Fail if any included type's field exact is below this (Phase 3 gate)",
    )
    args = parser.parse_args(argv)

    if args.manifest is not None:
        input_root = args.input
        if input_root is None:
            input_root = Path(__file__).resolve().parents[2] / "training_data"
        slice_keys = [s.strip() for s in args.slice.split(",") if s.strip()]
        summary = run_manifest_eval(
            manifest=args.manifest,
            input_root=input_root,
            timed=args.timed,
            slice_keys=slice_keys,
            failures_dir=args.failures_dir,
        )
        print("AecusCare OCR eval (real-world / manifest) — separate from synthetic")
        print("=" * 64)
        if args.json:
            printable = {k: v for k, v in summary.items() if k != "markdown"}
            print(json.dumps(printable, indent=2))
        else:
            print(summary.get("markdown") or format_markdown(summary))
            print(f"\nCompletion rate: {summary.get('completion_rate', 0):.0%}")
            print(f"Docs scored: {summary.get('n_docs', 0)}")
        if args.report is not None:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            to_save = {k: v for k, v in summary.items() if k != "markdown"}
            args.report.write_text(json.dumps(to_save, indent=2) + "\n", encoding="utf-8")
        exit_code = 0
        if args.baseline is not None and args.baseline.is_file():
            baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
            regressions = compare_baseline(summary, baseline)
            if regressions:
                for msg in regressions:
                    print(f"REGRESSION: {msg}", file=sys.stderr)
                exit_code = 1
        if summary.get("n_docs", 0) == 0:
            print("REAL_WORLD: no scorable manifest docs", file=sys.stderr)
        return exit_code

    if args.issuer_holdout:
        summary = run_issuer_holdout(holdout_issuer=args.holdout_issuer)
        print("AecusCare OCR issuer-holdout eval")
        print("=" * 48)
        print(json.dumps(summary, indent=2))
        if args.gate_issuer_holdout:
            exact = float(summary.get("overall_field_exact") or 0.0)
            n = int(summary.get("n_cases") or 0)
            if n == 0:
                print(
                    "ISSUER_HOLDOUT: no issuer-tagged fixtures — scaffold only",
                    file=sys.stderr,
                )
                return 0
            if exact + 1e-9 < args.min_field_exact:
                print(
                    f"REGRESSION: issuer-holdout field exact {exact:.1%} "
                    f"< min {args.min_field_exact:.1%}",
                    file=sys.stderr,
                )
                return 1
        return 0

    types_filter = None
    if args.types:
        types_filter = {t.strip() for t in args.types.split(",") if t.strip()}
    summary, exit_code = run_eval(
        timed=args.timed,
        min_field_exact=args.min_field_exact,
        max_wrong_completed=args.max_wrong_completed,
        types_filter=types_filter,
        per_type_min_exact=args.per_type_min_exact,
    )
    if not summary["types"]:
        return 0

    print("AecusCare OCR eval (synthetic fixtures)")
    print("=" * 48)
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(format_markdown(summary))
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    if exit_code != 0:
        print(
            f"REGRESSION: exact={summary['overall_field_exact']:.1%} "
            f"wrong@completed={summary.get('wrong_but_completed_rate', 0):.2%} "
            f"high_conf={summary.get('high_conf_accuracy')}",
            file=sys.stderr,
        )
        failing = summary.get("failing_types") or []
        if failing:
            print(
                f"REGRESSION: types below per-type gate: {','.join(failing)}",
                file=sys.stderr,
            )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
