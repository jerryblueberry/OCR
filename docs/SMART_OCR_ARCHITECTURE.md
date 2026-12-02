# Smart OCR Architecture (one-pager)

**Pipeline:** `0.20.1` · Local / CPU · No default LLM

AecusCare is a **governed multi-layer extractor**, not a single end-to-end OCR neural net. Each layer has one job and fails safe (`needs_review`).

## Layers

| Layer | Job | Primary code |
|-------|-----|----------------|
| L0 Ingest | SSRF-safe download, hash, cache | `app/services/downloader.py` |
| L1 OCR | Pixels/PDF → text + geometry | `app/ocr/` |
| L2 Classify | Document type + top-K | `app/classifiers/rules_classifier.py` |
| L3 Extract | Type-specific fields | `app/extractors/` + `app/platform/runtime.py` |
| L4 Rank | Best candidate among labels | `app/extractors/candidate_ranker.py` |
| L5 Ground + validate | Value in OCR; formats; compliance | `app/extractors/grounding.py`, `app/validators/` |
| L6 Learn | Fixtures + real labels + corrections | `scripts/`, `training_data/`, PATCH JSONL |

## Product loop

```text
ingest → draft GT → human verify → group split →
change extractor OR retrain ranker →
synthetic gate + real gate → bump pipeline → ops watch
```

## Metrics (never blend)

| Suite | Command | Proves |
|-------|---------|--------|
| Synthetic | `python -m app.eval` | Refactors did not break extractors |
| Real | `python -m app.eval --manifest …` | Behaviour on held-out / verified docs |
| Ops | `GET /api/v1/ops/performance` | Latency / throughput (no PII) |

## Design rules

1. Deterministic parsers + validators for fixed formats (MRZ, licence numbers, WWCC patterns).
2. Ranker only orders **candidates**; it never overrides failed grounding/validators.
3. Synthetic 100% ≠ real-world accuracy. Grow verified `training_data/`.
4. Optional LLM: off by default; CV/unknown only; must still pass grounding. See `docs/OPTIONAL_LOCAL_LLM_ARCHITECTURE_REVIEW.md` and `docs/LOCAL_LLM_RUNBOOK.md`.
