# AecusCare OCR Runbook

## Start API (dev)

```bash
cd "/path/to/OCR"
source .venv/bin/activate
# DATABASE_URL + INTERNAL_API_KEY in .env
uvicorn app.main:app --host 0.0.0.0 --port 8001 --reload
```

Health: `GET http://127.0.0.1:8001/api/v1/health`  
Ops (API key): `GET /api/v1/ops/overview?hours=24` · `GET /api/v1/ops/performance?hours=24`  
Process: `POST /api/v1/documents/process` with `X-API-Key`

## Synthetic regression gate

```bash
python -m app.eval --min-field-exact 0.95
python -m pytest tests/unit/test_scenario_pack.py -q
```

## Dataset (real / team-made — binaries gitignored)

```bash
python -m app.dataset validate
python -m app.dataset stats
python -m app.dataset ingest --input <folder> --type vaccination --variant air_team \
  --source-kind team_made --source-ref internal --licence-or-consent-id TEAM-001 \
  --synthetic --country AU --issuer services_australia
python -m app.dataset split --train 0.7 --validation 0.15 --test 0.15
python -m app.dataset verify-status --doc-id <ID> --status verified --annotator A1
```

## Real-world eval (separate scoreboard)

```bash
python -m app.eval --manifest training_data/annotations/manifest.jsonl \
  --input training_data --report reports/real_world_baseline.json \
  --slice document_type,issuer,capture --failures-dir reports/failures
```

## Ranker train / shadow

```bash
python scripts/seed_synthetic_corrections.py   # optional seed
python scripts/train_candidate_ranker.py --group-cv --calibrate
# writes models/candidate_ranker.txt + models/ranker_<pipeline>_<hash>.txt + .meta.json

# Shadow mode (agreement only — no field values):
# ENABLE_RANKER_SHADOW=true
# CANDIDATE_RANKER_SHADOW_PATH=models/ranker_0.20.0_<hash>.txt
# Ops snapshot includes by_ranker_shadow.{agree,disagree}
```

## Privacy

Never log field values, OCR text, or full file URLs. Never commit real worker documents. See `docs/DATASET_AND_SCENARIO_TRAINING_GUIDE.md`.
