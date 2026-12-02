# Eval results (synthetic fixtures)

Command:

```bash
python -m app.eval
python -m app.eval --timed --json
python -m app.eval --min-field-exact 0.95   # non-zero exit on regression
```

Metrics (see `app/eval/metrics.py`):
- Per-type classification exact-match
- Per-field exact / missing / wrong
- Confidence calibration buckets (predicted conf vs exact rate)
- Optional latency p50/p95 with `--timed`

CI gate: `tests/unit/test_eval_cli_gate.py` runs the fixture eval with a minimum overall field exact-match threshold.

Vision golden scans (skew/glare/phone) go under `tests/fixtures/_vision/` when available; `_` dirs are skipped by the text-fixture loader.

## Synthetic suite (regression gate — do not blend with real)

Overall field exact-match on synthetic fixtures: **100%** wrong@completed **0%** review **3%** (pipeline `0.20.0`), covering wide-range + adaptation-seeded scenarios (**120** samples). Ranker trained on fixtures + synthetic correction pairs with group-CV metadata (`models/candidate_ranker.meta.json`).

Re-run after extractor changes and keep overall field exact ≥ 95% unless intentionally changing fixtures.

```bash
python -m app.eval --min-field-exact 0.95
```

## Real-world suite (separate scoreboard)

Use labelled docs under gitignored `training_data/` (field-state ground truth). Never merge into the synthetic number.

```bash
python -m app.eval --manifest training_data/annotations/manifest.jsonl \
  --input training_data --report reports/real_world_baseline.json \
  --slice document_type,issuer,capture --failures-dir reports/failures
```

### First real-world baseline (pipeline 0.20.0)

Seeded via `scripts/seed_team_made_specimens.py` (team-made / `SYNTHETIC-*` consent IDs — not production worker scans).

| Metric | Value |
|--------|------:|
| `n_docs` | 8 |
| overall field exact | 100% |
| wrong@completed | 0% |
| Types present | vaccination, vevo, vehicle_registration, wwcc, drivers_licence |

Report file: `reports/real_world_baseline.json`.

### Expanded real suite + official specimen

- Official Service NSW digital rego sample ingested (`VEHICL_0002`, source documented in `training_data/public_datasets/nsw_digital_rego_sample/SOURCE.md`).
- Hardened `vehicle_registration` extractor from that OCR (name / plate / year-make layout).
- Multi-type team-made stress pack added; live report: `reports/real_world_eval.json`.
- Legitimate source policy: [`REAL_WORLD_DATA_SOURCES.md`](REAL_WORLD_DATA_SOURCES.md) — **no open-web ID scraping**.

Grow toward D3 target (≥100 verified across 5 types) using `docs/ANNOTATION_WORKFLOW.md`.
