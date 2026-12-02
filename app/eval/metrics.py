"""Eval metrics for fixture/golden-set scoring (no PII in summaries)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Scoreboard buckets — keep separate; never merge into one accuracy number.
QUALITY_BUCKETS = ("synthetic", "digital_pdf", "scan", "phone_photo", "unknown")


@dataclass
class FieldOutcome:
    key: str
    exact: bool
    missing: bool
    wrong: bool
    confidence: float | None = None


@dataclass
class SampleResult:
    document_type: str
    classification_ok: bool
    fields: list[FieldOutcome] = field(default_factory=list)
    latency_ms: float | None = None
    extraction_status: str | None = None
    quality: str = "synthetic"


@dataclass
class TypeStats:
    n: int = 0
    type_ok: int = 0
    field_exact: int = 0
    field_total: int = 0
    field_missing: int = 0
    field_wrong: int = 0
    needs_review: int = 0
    completed: int = 0
    wrong_completed_fields: int = 0
    completed_fields: int = 0
    high_conf_exact: int = 0
    high_conf_total: int = 0
    latency_ms: list[float] = field(default_factory=list)
    conf_bucket_exact: dict[str, int] = field(default_factory=dict)
    conf_bucket_total: dict[str, int] = field(default_factory=dict)

    def record_sample_status(self, status: str | None) -> None:
        if status == "needs_review":
            self.needs_review += 1
        elif status == "completed":
            self.completed += 1

    def record_field(
        self,
        outcome: FieldOutcome,
        *,
        extraction_status: str | None = None,
    ) -> None:
        self.field_total += 1
        if outcome.exact:
            self.field_exact += 1
        elif outcome.missing:
            self.field_missing += 1
        elif outcome.wrong:
            self.field_wrong += 1
        if extraction_status == "completed":
            self.completed_fields += 1
            if outcome.wrong:
                self.wrong_completed_fields += 1
        if outcome.confidence is not None:
            bucket = _conf_bucket(outcome.confidence)
            self.conf_bucket_total[bucket] = self.conf_bucket_total.get(bucket, 0) + 1
            if outcome.exact:
                self.conf_bucket_exact[bucket] = self.conf_bucket_exact.get(bucket, 0) + 1
            if outcome.confidence >= 0.85:
                self.high_conf_total += 1
                if outcome.exact:
                    self.high_conf_exact += 1


def _conf_bucket(confidence: float) -> str:
    if confidence < 0.5:
        return "0.0-0.5"
    if confidence < 0.7:
        return "0.5-0.7"
    if confidence < 0.85:
        return "0.7-0.85"
    if confidence < 0.95:
        return "0.85-0.95"
    return "0.95-1.0"


def score_field(
    key: str,
    expected_value: Any,
    actual_value: Any,
    confidence: float | None = None,
) -> FieldOutcome:
    if expected_value is None:
        if actual_value is None:
            return FieldOutcome(
                key=key, exact=True, missing=False, wrong=False, confidence=confidence
            )
        return FieldOutcome(
            key=key, exact=False, missing=False, wrong=True, confidence=confidence
        )
    if actual_value is None:
        return FieldOutcome(
            key=key, exact=False, missing=True, wrong=False, confidence=confidence
        )
    if actual_value == expected_value:
        return FieldOutcome(
            key=key, exact=True, missing=False, wrong=False, confidence=confidence
        )
    return FieldOutcome(
        key=key, exact=False, missing=False, wrong=True, confidence=confidence
    )


def score_field_state(
    key: str,
    expected_field: dict[str, Any] | Any,
    actual_value: Any,
    confidence: float | None = None,
) -> FieldOutcome:
    """Score using ground-truth field states (real-world eval).

    - present: classic exact/missing/wrong against expected value
    - unreadable / ambiguous: abstention (null) is correct; filling is wrong
    - missing_in_document / not_applicable: null is correct; inventing is wrong
    """
    if not isinstance(expected_field, dict) or "state" not in expected_field:
        return score_field(key, expected_field, actual_value, confidence=confidence)

    state = str(expected_field.get("state") or "")
    if state == "present":
        return score_field(
            key, expected_field.get("value"), actual_value, confidence=confidence
        )
    if state in {"unreadable", "ambiguous", "missing_in_document", "not_applicable"}:
        if actual_value is None:
            return FieldOutcome(
                key=key, exact=True, missing=False, wrong=False, confidence=confidence
            )
        return FieldOutcome(
            key=key, exact=False, missing=False, wrong=True, confidence=confidence
        )
    # Unknown state — treat like classic value compare.
    return score_field(
        key, expected_field.get("value"), actual_value, confidence=confidence
    )


def aggregate(results: list[SampleResult]) -> dict[str, TypeStats]:
    per_type: dict[str, TypeStats] = {}
    for sample in results:
        stats = per_type.setdefault(sample.document_type, TypeStats())
        stats.n += 1
        if sample.classification_ok:
            stats.type_ok += 1
        if sample.latency_ms is not None:
            stats.latency_ms.append(sample.latency_ms)
        stats.record_sample_status(sample.extraction_status)
        for outcome in sample.fields:
            stats.record_field(outcome, extraction_status=sample.extraction_status)
    return per_type


def aggregate_by_quality(results: list[SampleResult]) -> dict[str, TypeStats]:
    """Separate scoreboards by capture quality — never merge into one number."""
    buckets: dict[str, list[SampleResult]] = {q: [] for q in QUALITY_BUCKETS}
    for sample in results:
        key = sample.quality if sample.quality in buckets else "unknown"
        buckets[key].append(sample)
    out: dict[str, TypeStats] = {}
    for quality, samples in buckets.items():
        if not samples:
            continue
        # Flatten type stats into one TypeStats for the quality bucket.
        stats = TypeStats()
        for sample in samples:
            stats.n += 1
            if sample.classification_ok:
                stats.type_ok += 1
            stats.record_sample_status(sample.extraction_status)
            for outcome in sample.fields:
                stats.record_field(outcome, extraction_status=sample.extraction_status)
        out[quality] = stats
    return out


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * (p / 100.0)
    lo = int(rank)
    hi = min(lo + 1, len(ordered) - 1)
    frac = rank - lo
    return ordered[lo] * (1 - frac) + ordered[hi] * frac


def overall_field_exact_rate(per_type: dict[str, TypeStats]) -> float:
    exact = sum(s.field_exact for s in per_type.values())
    total = sum(s.field_total for s in per_type.values())
    return exact / total if total else 1.0


def wrong_completed_rate(per_type: dict[str, TypeStats]) -> float:
    wrong = sum(s.wrong_completed_fields for s in per_type.values())
    total = sum(s.completed_fields for s in per_type.values())
    return wrong / total if total else 0.0


def needs_review_rate(per_type: dict[str, TypeStats]) -> float:
    review = sum(s.needs_review for s in per_type.values())
    n = sum(s.n for s in per_type.values())
    return review / n if n else 0.0


def high_conf_accuracy(per_type: dict[str, TypeStats]) -> float | None:
    exact = sum(s.high_conf_exact for s in per_type.values())
    total = sum(s.high_conf_total for s in per_type.values())
    if total == 0:
        return None
    return exact / total


def _stats_row(stats: TypeStats) -> dict:
    field_acc = stats.field_exact / stats.field_total if stats.field_total else 0.0
    type_acc = stats.type_ok / stats.n if stats.n else 0.0
    calibration = {}
    for bucket in sorted(stats.conf_bucket_total.keys()):
        total = stats.conf_bucket_total[bucket]
        exact = stats.conf_bucket_exact.get(bucket, 0)
        calibration[bucket] = {
            "n": total,
            "exact_rate": exact / total if total else 0.0,
        }
    wcr = (
        stats.wrong_completed_fields / stats.completed_fields
        if stats.completed_fields
        else 0.0
    )
    nrr = stats.needs_review / stats.n if stats.n else 0.0
    hca = (
        stats.high_conf_exact / stats.high_conf_total
        if stats.high_conf_total
        else None
    )
    return {
        "samples": stats.n,
        "classification_exact": type_acc,
        "field_exact": field_acc,
        "field_missing": (
            stats.field_missing / stats.field_total if stats.field_total else 0.0
        ),
        "field_wrong": (
            stats.field_wrong / stats.field_total if stats.field_total else 0.0
        ),
        "field_total": stats.field_total,
        "wrong_but_completed_rate": wcr,
        "needs_review_rate": nrr,
        "high_conf_accuracy": hca,
        "latency_ms_p50": percentile(stats.latency_ms, 50),
        "latency_ms_p95": percentile(stats.latency_ms, 95),
        "confidence_calibration": calibration,
    }


def summary_dict(
    per_type: dict[str, TypeStats],
    *,
    by_quality: dict[str, TypeStats] | None = None,
) -> dict:
    types = {doc_type: _stats_row(stats) for doc_type, stats in sorted(per_type.items())}
    payload: dict[str, Any] = {
        "overall_field_exact": overall_field_exact_rate(per_type),
        "wrong_but_completed_rate": wrong_completed_rate(per_type),
        "needs_review_rate": needs_review_rate(per_type),
        "high_conf_accuracy": high_conf_accuracy(per_type),
        "types": types,
    }
    if by_quality is not None:
        payload["by_quality"] = {
            q: _stats_row(s) for q, s in sorted(by_quality.items())
        }
    return payload


def format_markdown(summary: dict) -> str:
    lines = [
        "# Eval results",
        "",
        f"Overall field exact-match: **{summary['overall_field_exact']:.0%}**",
        f"Wrong-but-completed rate: **{summary.get('wrong_but_completed_rate', 0):.2%}** "
        "(target &lt; 1%)",
        f"Needs-review rate: **{summary.get('needs_review_rate', 0):.0%}**",
    ]
    hca = summary.get("high_conf_accuracy")
    if hca is not None:
        lines.append(
            f"High-confidence (≥0.85) accuracy: **{hca:.0%}** (should be ≥ ~85%)"
        )
    lines.extend(
        [
            "",
            "| Type | Samples | Class exact | Field exact | Missing | Wrong | Wrong@completed | Review | p50 ms | p95 ms |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for doc_type, row in summary["types"].items():
        p50 = row["latency_ms_p50"]
        p95 = row["latency_ms_p95"]
        lines.append(
            "| {} | {} | {:.0%} | {:.0%} | {:.0%} | {:.0%} | {:.2%} | {:.0%} | {} | {} |".format(
                doc_type,
                row["samples"],
                row["classification_exact"],
                row["field_exact"],
                row["field_missing"],
                row["field_wrong"],
                row.get("wrong_but_completed_rate", 0.0),
                row.get("needs_review_rate", 0.0),
                f"{p50:.0f}" if p50 is not None else "-",
                f"{p95:.0f}" if p95 is not None else "-",
            )
        )
    if summary.get("by_quality"):
        lines.extend(["", "## Scoreboards by capture quality (do not merge)"])
        for quality, row in summary["by_quality"].items():
            lines.append(
                f"- **{quality}**: field_exact={row['field_exact']:.0%} "
                f"wrong@completed={row.get('wrong_but_completed_rate', 0):.2%} "
                f"review={row.get('needs_review_rate', 0):.0%} n={row['samples']}"
            )
    lines.append("")
    lines.append("## Confidence calibration (exact rate by predicted confidence)")
    for doc_type, row in summary["types"].items():
        cal = row.get("confidence_calibration") or {}
        if not cal:
            continue
        lines.append(
            f"- **{doc_type}**: "
            + ", ".join(f"{b}={v['exact_rate']:.0%} (n={v['n']})" for b, v in cal.items())
        )
    lines.append("")
    return "\n".join(lines)
