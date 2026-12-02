# D3 Annotation / verification workflow

## Goal

≥ **100 verified** documents across **5 priority types** (≈20 each), with field-state ground truth and group-aware splits.

| Priority type | Target verified | Notes |
|---------------|-----------------|-------|
| `wwcc` | 20 | AU states diversity |
| `drivers_licence` | 20 | AU states + NZ/UK stubs later |
| `vaccination` | 20 | AIR / COVID / routine |
| `vevo` | 20 | Subclass diversity |
| `vehicle_registration` | 20 | State rego certificates |
| **Total** | **100** | Then grow insurance / police / NDIS |

## Workflow

1. **Collect** — official specimens or team-made synthetics only. Consent ID required for real worker scans. Never scrape ID sites.
2. **Ingest** — `python -m app.dataset ingest …` creates `metadata.json` + draft `ground_truth.json` + OCR sidecars + manifest row (`annotation_status=draft`).
3. **Human review** — open `ground_truth.json`; set each field `state` to `present` | `missing_in_document` | `unreadable` | `ambiguous` | `not_applicable`. Fix values against the page.
4. **Verify** — mark status when review is done:

```bash
python -m app.dataset verify-status --doc-id VACCIN_0001 --status verified --annotator A1
python -m app.dataset verify-status --doc-id VEHICLE_0001 --status disputed --reviewer R1
```

5. **Split** — after a batch of verified docs:

```bash
python -m app.dataset split --train 0.7 --validation 0.15 --test 0.15 --seed 42
```

6. **Eval** — real suite only on verified / held-out splits:

```bash
python -m app.eval --manifest training_data/annotations/manifest.jsonl \
  --input training_data --report reports/real_world_eval.json
```

## Label Studio / CVAT (optional)

Export JSON → map to `ground_truth.json` field states. Keep `licence_or_consent_id` on metadata. Do not commit binaries with real PII.

## Progress check

```bash
python -m app.dataset stats
```

Track `annotation_status=verified` counts per `document_type` until each priority type reaches 20.
