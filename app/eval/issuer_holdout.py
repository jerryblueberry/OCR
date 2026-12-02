"""Issuer-held-out eval scaffold for unseen-template generalisation.

Train issuers vs holdout issuer are declared on fixture JSON via optional
``issuer`` / ``holdout_issuer`` metadata. Cases without issuer tags are
ignored by this mode (exact-match CI gate stays in ``app.eval``).
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from app.classifiers.rules_classifier import classify_document
from app.eval.metrics import SampleResult, aggregate, score_field, summary_dict
from app.extractors.dispatch import extract_for_type

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"


def load_issuer_cases() -> list[dict[str, Any]]:
    """Load fixtures that declare an ``issuer`` field (sample or expected)."""
    cases: list[dict[str, Any]] = []
    if not FIXTURES.exists():
        return cases
    for type_dir in sorted(FIXTURES.iterdir()):
        if not type_dir.is_dir() or type_dir.name.startswith("_"):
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
            issuer = (
                sample_data.get("issuer")
                or expected.get("issuer")
                or sample_data.get("meta", {}).get("issuer")
            )
            if not issuer:
                continue
            cases.append(
                {
                    "document_type": type_dir.name,
                    "issuer": str(issuer),
                    "sample": sample_data,
                    "expected": expected,
                }
            )
    return cases


def run_issuer_holdout(
    *,
    holdout_issuer: str | None = None,
) -> dict[str, Any]:
    """
    Score extraction on holdout issuer(s).

    If ``holdout_issuer`` is set, only that issuer is tested and the rest are
    treated as train pool (reported, not scored). If unset, each issuer is
    held out in a leave-one-issuer-out loop and results are averaged.
    """
    cases = load_issuer_cases()
    if not cases:
        return {
            "mode": "issuer_holdout",
            "n_cases": 0,
            "message": "No issuer-tagged fixtures; scaffold only.",
            "overall_field_exact": 1.0,
            "types": {},
        }

    by_issuer: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for case in cases:
        by_issuer[case["issuer"]].append(case)

    issuers = sorted(by_issuer)
    if holdout_issuer:
        test_issuers = [holdout_issuer] if holdout_issuer in by_issuer else []
    else:
        test_issuers = issuers

    all_results: list[SampleResult] = []
    folds: list[dict[str, Any]] = []
    for held in test_issuers:
        train_issuers = [i for i in issuers if i != held]
        results: list[SampleResult] = []
        for case in by_issuer[held]:
            sample = case["sample"]
            expected = case["expected"]
            text = sample["text"]
            expected_type = expected.get("document_type", case["document_type"])
            classification = classify_document(text, sample.get("hinted_document_type"))
            fields, _w, _s, _e = extract_for_type(
                expected_type, text, source_page=1
            )
            sample_result = SampleResult(
                document_type=case["document_type"],
                classification_ok=classification["document_type"] == expected_type,
            )
            for key, expected_value in expected.get("fields", {}).items():
                actual = fields.get(key)
                actual_value = None if actual is None else actual.value
                conf = None if actual is None else actual.confidence
                sample_result.fields.append(
                    score_field(key, expected_value, actual_value, confidence=conf)
                )
            results.append(sample_result)
            all_results.append(sample_result)
        fold_summary = summary_dict(aggregate(results)) if results else {}
        folds.append(
            {
                "holdout_issuer": held,
                "train_issuers": train_issuers,
                "n_test": len(results),
                "summary": fold_summary,
            }
        )

    overall = summary_dict(aggregate(all_results)) if all_results else {
        "overall_field_exact": 1.0,
        "types": {},
    }
    return {
        "mode": "issuer_holdout",
        "n_cases": len(cases),
        "issuers": issuers,
        "folds": folds,
        "overall_field_exact": overall.get("overall_field_exact", 1.0),
        "types": overall.get("types", {}),
    }
