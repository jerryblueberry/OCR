# AecusCare OCR: Dataset, Scenario Training & Evaluation Guide

Pipeline context: **0.19+** — Tesseract + RapidOCR, rules classifier, specialised/generic extractors, LightGBM candidate ranker, grounding/validators, **no default LLM**. Earlier guides still apply (privacy, registry, contract, no PII in logs).

## 1. Hard truths

1. **Synthetic saturation.** 100% field-exact on synthetic fixtures measures regression only. Report **synthetic** and **real** separately; never blend.
2. **Thin types.** Target first real milestone: **100 verified** documents across **5 types** (~20 each), starting with vaccination, vevo, vehicle_registration.
3. **No scraping / no leaked IDs / no production without consent.** Official specimens, team-made fake data on real layouts, or consented/partner samples only.

## 2. Two datasets (strictly separate)

| Dataset | Use | Do not use for |
|---------|-----|----------------|
| **A** Public (FUNSD, SROIE, CORD; DocLayNet/RVL-CDIP optional) | Technique / OCR robustness experiments | Production ranker labels; shipping under unclear licence |
| **B** AecusCare-specific | Train/eval product extractors + ranker | Blending into public experiment scores |

Record licence + URL + download date in `training_data/public_datasets/<name>/SOURCE.md`. FUNSD is **research/non-commercial**.

## 3. Layout (binaries not committed)

```text
training_data/
  public_datasets/{funsd,sroie,cord}/SOURCE.md
  aecuscare/<document_type>/<variant>/<doc_id>/
    original.<pdf|png|jpg|tiff>
    pages/page_001.png
    ocr_tesseract.json
    ocr_rapidocr.json
    ground_truth.json
    metadata.json
  annotations/manifest.jsonl
  splits/{train,validation,test}.jsonl
```

Field states in ground truth: `present | missing_in_document | unreadable | ambiguous | not_applicable`.

## 4. Commands

```bash
python -m app.dataset validate [--root training_data]
python -m app.dataset stats [--root training_data]
python -m app.dataset ingest --input <folder> --type <document_type> \
  --variant <issuer_or_country> --source-kind <kind> \
  --source-ref <ref> --licence-or-consent-id <id>

# Synthetic regression (unchanged gate)
python -m app.eval --min-field-exact 0.95

# Real / labelled (separate report)
python -m app.eval --manifest training_data/annotations/manifest.jsonl \
  --input training_data --report reports/real_world_eval.json \
  --slice document_type,issuer,capture --failures-dir reports/failures
```

Ingest refuses missing source/licence/consent. Logs never include field values or OCR text.

## 5. Eval gates

- **Synthetic:** keep 100% field exact / &lt;1% wrong@completed.
- **Real:** set gates from first measured baseline; wrong@completed target ≤1%; never improve completion by allowing wrong values through.

## 6. Milestones

| ID | Scope |
|----|--------|
| D1 | Schemas, layout, gitignore, validate/stats — **done** |
| D2 | Ingest (dedupe, render, dual OCR, draft GT) — **done** |
| D3 | Annotation + 100 verified docs — workflow + CLI (`verify-status`); see [`ANNOTATION_WORKFLOW.md`](ANNOTATION_WORKFLOW.md); corpus growing |
| D4 | Group splits / leakage — `python -m app.dataset split` / `check-leakage` |
| D5 | Real-world eval baseline — `reports/real_world_baseline.json` + [`eval_results.md`](eval_results.md) |
| D6 | Scenario matrix + `app/testing/augment.py` — **done** |
| D7 | Ranker group-CV + calibration + versioned artifacts — **done** |
| D8 | Failure-driven specialists (vaccination/vevo/vehicle_registration) + classifier regressions — **done** |
| D9–D10 | Live correction cadence / public experiments (deferred) |

## 7. Privacy

Written consent for worker docs; retention_until + purge later; never commit real documents; never paste PII into tickets/chats/external LLMs.
