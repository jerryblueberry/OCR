from app.eval.metrics import (
    SampleResult,
    aggregate,
    overall_field_exact_rate,
    percentile,
    score_field,
    summary_dict,
)


def test_score_field_exact_missing_wrong():
    assert score_field("a", "x", "x").exact
    assert score_field("a", "x", None).missing
    assert score_field("a", "x", "y").wrong
    assert score_field("a", None, None).exact


def test_aggregate_and_overall_rate():
    results = [
        SampleResult(
            document_type="wwcc",
            classification_ok=True,
            fields=[
                score_field("full_name", "A", "A", confidence=0.9),
                score_field("document_number", "1", None, confidence=0.2),
            ],
            latency_ms=10.0,
        ),
        SampleResult(
            document_type="wwcc",
            classification_ok=False,
            fields=[score_field("full_name", "A", "B", confidence=0.8)],
            latency_ms=20.0,
        ),
    ]
    per_type = aggregate(results)
    assert per_type["wwcc"].n == 2
    assert per_type["wwcc"].field_exact == 1
    assert per_type["wwcc"].field_missing == 1
    assert per_type["wwcc"].field_wrong == 1
    assert overall_field_exact_rate(per_type) == 1 / 3
    summary = summary_dict(per_type)
    assert "0.85-0.95" in summary["types"]["wwcc"]["confidence_calibration"]
    assert summary["types"]["wwcc"]["latency_ms_p50"] == 15.0


def test_percentile():
    assert percentile([1, 2, 3, 4], 50) == 2.5
    assert percentile([], 50) is None
