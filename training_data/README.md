# training_data (not for git binaries)

Real and large public datasets live here. **Do not commit originals, OCR JSON, or PII.**

| Path | Purpose |
|------|---------|
| `public_datasets/<name>/SOURCE.md` | Licence, URL, download date (templates are committed) |
| `aecuscare/<document_type>/<variant>/<doc_id>/` | Per-document originals + OCR + ground truth |
| `annotations/manifest.jsonl` | Index of ingested documents |
| `splits/{train,validation,test}.jsonl` | Group-aware splits (D4+) |

Commands:

```bash
python -m app.dataset validate
python -m app.dataset stats
python -m app.dataset ingest --input <folder> --type <document_type> \
  --variant <issuer_or_country> --source-kind team_made \
  --source-ref "internal-template" --licence-or-consent-id "CONSENT-001"
```

See `docs/DATASET_AND_SCENARIO_TRAINING_GUIDE.md`.
