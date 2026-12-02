# AecusCare OCR: Document Types, Fields & Consistent Extraction Approach

Companion to `NEXT_STEPS_FOR_CURSOR_AGENT.md`.

## Principle

- One registry (`app/registry/*.yaml`)
- One response envelope
- Canonical snake_case fields
- Vision OCR (OpenCV) → layout text → extract → normalise → validate
- Date `value`s always `dd/mm/yyyy` (never month names / ISO in `value`)
- Add a type with YAML + fixtures + tests

## Vision OCR layer (pipeline `0.12.0`)

Mindee-style path on top of Tesseract (not regex-only on flat text):

1. **OpenCV primary preprocess** — denoise, deskew, autocontrast (`app/ocr/vision_preprocess.py`)
2. **Confidence-gated escalation** — CLAHE / sharpen / adaptive only when mean conf is low
3. **Layout reconstruction** — tokens + lines with boxes; page text keeps newlines (`app/ocr/layout.py`)
4. **PageLayout** passed into extractors (`app/ocr/page_layout.py`) with `right_of` / `below` / `key_value_pairs`
5. **Field `bbox` + `source`** on the API envelope for review UI highlighting
6. Typed extractors still own field schemas; generic + first_aid consume layout when present

Config: `OCR_DESKEW_ENABLED`, `OCR_VISION_ESCALATE`, `OCR_ESCALATE_CONF_THRESHOLD`, `OCR_ESCALATE_MAX_VARIANTS`.

### Phase 1 foundations (done)
- Measurable eval: `python -m app.eval` (exit gate + calibration + optional `--timed`)
- PageLayout retained from OCR/PDF into dispatch
- Human corrections: `PATCH /api/v1/documents/{id}/fields`

### Phase 2 compliance intelligence (done)
- **`compliance` block** — `is_expired`, `days_to_expiry`, `name_matches_worker`, per-type checks, `overall`
- **Issuer `variants:`** in YAML (WWCC states, Kenya vs AU licence) with fingerprint merge
- **Declarative fields** — `anchor` / `normaliser` / field `validators` / `fallbacks` on `FieldSpec`
- **MRZ** parse + checksum (`app/ocr/mrz.py`) → `extras.mrz` + gap-fill
- **QR decode** via OpenCV (`app/ocr/barcodes.py`) → `barcodes[]`
- **Multi-doc page segments** → `document_segments[]`

### Phase 3 — local, lightweight (done; no third-party APIs)
- **Local gap-fill** (`app/extractors/local_gapfill.py`) — fills missing required fields only when grounded in OCR text; `source: local_gapfill` (no cloud LLM)
- **Swappable OCR** (`app/ocr/factory.py`) — `tesseract` default + optional `tesseract_sparse` multi-PSM fallback
- **Adaptive DPI** — OCR at `OCR_DPI_PRIMARY` (220), re-render at `OCR_DPI` (400) only when conf is low
- **Skip band recovery** when primary conf ≥ `RECOVERY_SKIP_CONF_THRESHOLD`
- **Page hashes** stored in DB payload for future page-level cache
- **New types:** `passport`, `vevo`, `vaccination`, `liability_insurance`, `vehicle_registration`, `training_certificate`

### Optional LLM (feature-flagged; default off)
- **Flag:** `ENABLE_LOCAL_LLM=false` — see [`docs/LOCAL_LLM_RUNBOOK.md`](LOCAL_LLM_RUNBOOK.md)
- **Providers:** `LOCAL_LLM_PROVIDER=ollama` (local) or `groq` (`GROQ_API_KEY` in `.env` only)
- **Eligible types only:** `cv`, `unknown` (after specialised + gap-fill; happy path skips LLM)
- **Provenance:** `source: local_llm` or `source: groq`; must pass global grounding + validators
- **Optional RAG:** `ENABLE_LLM_RAG` + JSONB few-shot (scrubbed patterns; only when LLM is invoked)
- **Never:** compliance decisions, `extraction_status=completed`, gov ID types without a design review
- **Architecture:** [`docs/OPTIONAL_LOCAL_LLM_ARCHITECTURE_REVIEW.md`](OPTIONAL_LOCAL_LLM_ARCHITECTURE_REVIEW.md)

### Host onboarding contract (0.12.0)
- Request: `residency_status`, `certification_type_name`, `expected_document_type`, `target_fields`
- Aliases: [`app/registry/document_aliases.yaml`](../app/registry/document_aliases.yaml)
- Projection: Mongo keys in `fields` when `target_fields` set; see [`docs/AECUSCARE_TRAINING_CONTRACT.md`](AECUSCARE_TRAINING_CONTRACT.md)
- Citizen pack scaffold: `tests/fixtures/packs/citizen/`

### Explicitly not included
Cloud LLM APIs, paid OCR SaaS, heavy alternate OCR stacks (Paddle/docTR) — keep the service local and fast.

## Supported NDIS worker onboarding / compliance types

| Type | Status |
|---|---|
| `first_aid_certificate` | Specialized extractor |
| `wwcc` | Specialized extractor (+ name-line recovery) |
| `ndis_worker_screening` | Specialized extractor (`worker_screening_id` + `application_number`) |
| `ndis_orientation_certificate` | Specialized extractor (`full_name` + `completion_date`) |
| `police_check` | Specialized extractor (AFP digital NPC + ACIC) |
| `drivers_licence` | Registry + generic extractor |
| `qualification_certificate` | Registry + generic extractor |
| `visa_grant` | Specialized ImmI / Home Affairs grant notice extractor |
| `insurance_policy` | Specialized motor/policy schedule (RAC and other AU insurers) |
| `unknown` | Discovery extractor — essential fields + `extras` + top candidates |
| `cv` | Specialized CV/resume extractor (experience, education, skills, contact) |

Eval: `python -m app.eval` → see `docs/eval_results.md`.

## Not yet in registry

Passport/VEVO, vaccination, resume — add with the same pattern when samples are available.
