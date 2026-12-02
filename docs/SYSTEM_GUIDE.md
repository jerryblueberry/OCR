# AecusCare OCR — Complete System Guide (v0.20)

Shareable overview of what this service does, how it works, what is implemented, how to test it, and how to read logs. Written for engineers reviewing or integrating the service.

**Pipeline version:** `0.20.1`  
**Stack:** Python 3.12 · FastAPI · Postgres · OpenCV · Tesseract · RapidOCR (ONNX) · LightGBM ranker (optional)  
**Constraint:** local / CPU only — no paid cloud OCR or LLM APIs

> **Accuracy note:** `python -m app.eval` ~100% is on **synthetic fixtures** (regression gate only). Real phone photos and new issuers will not hit 100%. The production goal is **wrong-but-completed &lt; 1%**, with uncertain cases → `needs_review`.

---

## 1. Purpose

This microservice extracts structured fields from Australian-style identity and compliance documents (first aid, WWCC, licences, passports, NDIS certificates, insurance, etc.) for the AecusCare onboarding flow.

| Owns | Does not own |
|---|---|
| Download (allowlisted URL), OCR, classify, extract, validate, compliance checks | Worker auth, Cloudinary uploads, final MongoDB storage |
| Short-term extraction JSON in **Postgres** | Long-term worker document records |
| Review corrections API (`PATCH` fields) | React review UI (Node/React host) |

```text
React onboarding
  → Node (Mongo + Cloudinary)
      → POST file_url to FastAPI :8001
          → download → OCR → classify → extract → validate
          → save row in Postgres
          → return JSON
      → review UI → confirmed values → MongoDB
```

---

## 2. End-to-end pipeline

```text
file_url
  → SSRF allowlist download + SHA-256
  → inspect (PDF/image, page count, text layer?)
  → text path:
        PDF with text  → PyMuPDF text layer (no OCR)
        else           → OpenCV light preprocess → Tesseract
                         if conf low → strong preprocess → RapidOCR (gated)
  → PageLayout (bboxes / lines)
  → classify (YAML keyword rules; host hint locks type when provided)
  → extract (specialised or registry/generic)
  → discovery merge + local gap-fill (grounded in OCR text)
  → MRZ / QR when present
  → validate + compliance
  → optional host projection (snake_case → Mongo camelCase target_fields)
  → completed | needs_review | failed
  → cache by (file hash, pipeline_version, type)
```

**Safe failure rule:** never invent values; never auto-complete when required fields are missing or confidence is too low. Prefer `needs_review`.

---

## 3. What is implemented (by layer)

### 3.1 API & storage
- `POST /api/v1/documents/process` — main entry (API key); optional `model_id` / `model_version`; optional `use_llm` / `use_llm_rag` (see [FRONTEND_PROCESS_TWO_WAYS.md](FRONTEND_PROCESS_TWO_WAYS.md))
- `PATCH /api/v1/documents/{id}/fields` — human corrections
- `GET /api/v1/documents/{id}/ocr` — stored OCR lines + bboxes
- `GET /api/v1/health`
- `/api/v1/models` — configurable extraction-model CRUD, validate, publish, playground (`/test`)
- Postgres `document_extractions` (job id, status, full JSON, retention)
- Postgres `extraction_models` + `model_versions` (declarative schemas, JSONB definitions)
- Result cache by file SHA-256 + `pipeline_version` (+ model key/version when set)

See [EXTRACTION_MODELS.md](EXTRACTION_MODELS.md) for the definition schema and API walkthrough.

### 3.2 Vision / OCR (Phase A)
- Light primary preprocess: denoise, deskew, autocontrast
- Escalation: CLAHE / sharpen / adaptive / glare
- Strong preprocess before fallback: OSD rotation, perspective warp, glare, long-side ≤2000px
- Engines: `tesseract` (primary), `rapidocr` (default fallback), `tesseract_sparse` (optional)
- Adaptive PDF DPI; band recovery; QR/barcode decode; MRZ parser

### 3.3 Classification & extraction
- YAML registry per document type (`app/registry/*.yaml`)
- Specialised extractors (e.g. drivers licence, first aid) + generic label-anchored
- Spatial layout (`PageLayout`: right-of / below label)
- Candidate ranker (heuristic; LightGBM if `models/candidate_ranker.txt` exists)
- Local gap-fill for missing required fields (must be grounded in OCR text)
- Document segments for multi-doc PDFs
- Compliance: expiry windows, name match, type-specific rules

### 3.4 Host / Node contract
- Aliases: `expected_document_type`, `certification_type_name`, `residency_status`
- `target_fields` → Mongo camelCase projection (`host_field_mode: true`)
- Docs: `docs/contract.md`, `docs/AECUSCARE_TRAINING_CONTRACT.md`

### 3.5 Eval & training hooks (0.14)
- Fixture exact-match + **wrong-but-completed** + needs_review + high-conf calibration: `python -m app.eval`
- Separate scoreboards by `quality` tag: `synthetic` / `digital_pdf` / `scan` / `phone_photo`
- Issuer holdout CI: `python -m app.eval --issuer-holdout --gate-issuer-holdout`
- Real-sample pack instructions: `tests/fixtures/REAL_SAMPLES.md`
- PATCH corrections → `data/corrections.jsonl` for ranker retrain
- Ranker trainer: `python scripts/train_candidate_ranker.py` (fixtures + corrections)

### 3.6 Safety hardening (0.14)
- Global grounding of extracted values against OCR text (`UNGROUNDED_VALUE`)
- Always-on date cross-checks (issue ≤ expiry, issue not future)
- First-aid unit code whitelist; name mismatch → `needs_review`
- Photo quality gate: `RETAKE_PHOTO` / `BLURRY` / `LOW_RES` / `GLARE` / `CROPPED`
- Production boot refuses `LOG_FIELD_VALUES=true` when `APP_ENV=production|staging`

### 3.7 Configurable extraction models (0.15)
- Declarative `ExtractionModelDefinition` (closed field types / validators) → compiles to `DocumentTypeSpec`
- Registry: draft → publish (immutable); YAML types as built-in published v1
- Schema runtime: specialised-first merge, declarative `FIELD_INVALID`, field candidates
- Playground + CRUD under `/api/v1/models` (backend for future Document AI Studio)
- Docs: [`EXTRACTION_MODELS.md`](EXTRACTION_MODELS.md)

### 3.8 Multi-country field robustness (0.16)
- `country_profile` (`AU` / `KE` / `NZ` / `UK` / `unknown`) on models and YAML; jurisdiction helper in `app/jurisdiction/`
- YAML **variants** compile into platform models (Kenya/AU driving licence, `au_motor`, `au_liability`)
- Driving licence: conditions, issuing body, country-gated state/region, UK stub (country + DVLA without inventing AU state)
- Motor insurance: broader policy # / cover types / insurers; Australia only when grounded
- `liability_insurance` specialised extractor (Certificate of Currency)
- Active field/variant **patterns** → `FIELD_INVALID` on both hint and `model_id` paths
- **Intelligence without an LLM (4GB VPS):** grow synthetic scenario fixtures (issuer / layout / country across WWCC, police, NDIS, passport, visa, insurance, licence, etc.), gate with `python -m app.eval`, retrain LightGBM via `scripts/train_candidate_ranker.py`, refresh expectations with `scripts/generate_scenario_fixtures.py --write`. Scenario pack: `tests/unit/test_scenario_pack.py`
- Deferred: full NZ/UK licence formats; per-segment multi-doc PDF extraction; local LLM only as an optional later fallback

### 3.9 Wide-range scenario + ranker optimisation (0.17)
- Specialised `training_certificate` extractor; richer WWCC (TAS/NSW number patterns), NDIS orientation wording, qualification conferred-upon + cert-number cleanup
- Expanded synthetic fixtures across DL states, insurers, vaccination/VEVO/visa, passports, training, CV
- Grounding aliases for inferred AU/KE/UK/NZ licence issuers and DoTDirect→WA
- Harder LightGBM distractors + deeper training rounds on the expanded fixture pack

### 3.10 Adaptation loop + denser training (0.18)
- `scripts/seed_synthetic_corrections.py` seeds `data/corrections.jsonl` with OCR-noise → corrected pairs from fixtures
- Ranker trains on fixtures + corrections, OCR-mild positives, cross-sample hard negatives, `scale_pos_weight`, 120 rounds
- More issuer/layout scenarios (ACT WWVP, NT Ochre, RAC/QBE, flu/hep vaccines, visa 189/820/600, glued first-aid units)
- Live reviewer PATCH path still appends real corrections for continuous adaptation

### 3.11 Dataset foundation + real-world eval (0.19 / D1–D2)
- Guide: [`DATASET_AND_SCENARIO_TRAINING_GUIDE.md`](DATASET_AND_SCENARIO_TRAINING_GUIDE.md)
- JSON schemas + pydantic models in `app/dataset/`; gitignored `training_data/aecuscare/**` binaries
- `python -m app.dataset validate|stats|ingest` (dedupe sha256+phash, dual OCR JSON, draft GT, no PII logs)
- `python -m app.eval --manifest … --report … --slice …` scores real docs **separately** from synthetic fixtures (field states: present / unreadable / missing_in_document / …)

### 3.12 Ops performance overview (0.19.1)
- In-process metrics: HTTP route latency, extraction status/type counts, cache hit rate, pipeline stage p50/p95
- `GET /api/v1/health` — liveness + uptime + request count
- `GET /api/v1/ops/overview?hours=24` — process snapshot + DB window aggregates (**API key required**, no field values/URLs)
- `GET /api/v1/ops/performance?hours=24` — throughput + latency-focused view for dashboards
- Process memory resets on restart; `db_window` uses `timings_ms` from recent rows only

### 3.13 Smart OCR maturity (0.20)
- Architecture one-pager: [`SMART_OCR_ARCHITECTURE.md`](SMART_OCR_ARCHITECTURE.md) · ops runbook: [`RUNBOOK.md`](RUNBOOK.md)
- Specialised extractors for thin types: `vaccination`, `vevo`, `vehicle_registration`
- Dataset: `split` (group-aware) + `verify-status`; annotation checklist for D3 (100 verified docs)
- Scenario matrix + seeded `app/testing/augment.py`; ranker group-CV metadata + shadow path
- Maturity: synthetic gate green · real baseline report · verified corpus growing · ranker versioned

### 3.14 Aged Care Worker Screening compliance (0.20.1)
- Aligns with Guidance Material v2.0 (Mar 2026): police certificate **3-year** freshness, NDIS clearance status/ID/expiry, disclosable outcomes → **review** (no auto-exclusion)
- New type `statutory_declaration`; police variant `sa_aged_care_sector_employment_check`
- Request: `compliance_profile=aged_care` (default), optional `provider_program` for review wording
- Mapping doc: [`AGED_CARE_WORKER_SCREENING_COMPLIANCE.md`](AGED_CARE_WORKER_SCREENING_COMPLIANCE.md)

### 3.15 Not in scope yet (deferred)
- React Document AI Studio UI (Milestone 3)
- Full Label Studio / CVAT product UI (local verify-status CLI is the interim)
- Text/image ML doc-type classifiers voting with rules (Phase C)
- LayoutLM / local LLM fallback (optional flag later)
- Celery/RQ worker queue (plan for production spikes; API still uses `asyncio.to_thread`)
- Full NZ/UK driving-licence number formats (Phase 2)
- Per-segment extraction for multi-document PDFs (Phase 3)
- Prometheus / Grafana export (ops JSON is interim)

---

## 4. Document types (registry)

Examples (see `app/registry/` for the full list):

| Type key | Typical fields |
|---|---|
| `first_aid_certificate` | name, unit codes, issue/expiry, RTO, certificate number |
| `wwcc` | name, notice number, expiry, state |
| `drivers_licence` | name, licence no, class, dates, conditions, issuing body; AU state or Kenya county |
| `passport` / `vevo` / `visa_grant` | identity + MRZ where applicable |
| `ndis_worker_screening` / `ndis_orientation_certificate` | screening / orientation fields |
| `police_check` | check date, result |
| `insurance_policy` | policy #, cover type, period, insurer, vehicle (AU motor) |
| `liability_insurance` | Certificate of Currency: policy #, cover, limit, insurer, dates |
| `vehicle_registration`, `vaccination`, `training_certificate`, `cv`, `statutory_declaration`, … | per YAML |

Adding a type = new YAML (+ optional specialised extractor). No hard-coded host coupling.

---

## 5. How to test you are ready

Run from the repo root with the venv active.

### 5.1 Automated gates (must be green)

```bash
# Unit tests
python -m pytest -q

# Fixture regression + wrong-but-completed (<1%) + high-conf calibration
python -m app.eval

# Issuer generalisation (gates when fixtures are issuer-tagged)
python -m app.eval --issuer-holdout --gate-issuer-holdout
```

### 5.2 Local services

```bash
docker compose up -d          # Postgres :5433, Adminer :8080
cp .env.example .env          # if needed — set INTERNAL_API_KEY + DB password
source .venv/bin/activate
# System: tesseract installed (brew install tesseract)
uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

Check:
- http://127.0.0.1:8001/api/v1/health
- http://127.0.0.1:8001/docs

### 5.3 Process a real file URL

```bash
# In .env for local debugging of values:
# LOG_EXTRACTION_AUDIT=true
# LOG_FIELD_VALUES=true

curl -s -X POST http://127.0.0.1:8001/api/v1/documents/process \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $INTERNAL_API_KEY" \
  -d '{
    "file_url": "https://res.cloudinary.com/YOUR_CLOUD/.../file.pdf",
    "expected_document_type": "first_aid_certificate",
    "target_fields": ["number", "issuedDate", "expiryDate", "issuer"],
    "force": true
  }' | python -m json.tool
```

**Ready checklist**

- [ ] `pytest` green  
- [ ] `python -m app.eval` ≥ 95% field exact  
- [ ] Health endpoint OK  
- [ ] Process returns `document_type`, `extraction_status`, `fields`, `warnings`, `pipeline_version`  
- [ ] Logs show lean OCR→LLM→FINAL banner (`LOG_LEAN=true`)  
- [ ] Host projection works when `target_fields` set (`host_field_mode: true`)  
- [ ] Digital PDF stays fast; hard photo may log `ocr_fallback_engine`  

---

## 6. Logging — consistent audit trail

### 6.1 Settings

| Env | Default | Meaning |
|---|---|---|
| `LOG_LEAN` | `true` | One compact OCR → LLM → FINAL block per `/process` |
| `LOG_VERBOSE` | `false` | Restore `pipeline_stage` + `extraction_field` lines |
| `LOG_EXTRACTION_AUDIT` | `true` | Verbose audit when `LOG_VERBOSE=true` |
| `LOG_FIELD_VALUES` | `false` | Also emit truncated field **values** (local debug only) |

Production should keep `LOG_FIELD_VALUES=false` (identity documents). Prefer `LOG_LEAN=true`.

### 6.2 Log sequence (typical job)

**Lean (default)** — one banner from `app.request`:

```text
────────────────────────────────────────────
▶ PROCESS  type=cv  use_llm=false  force=true
  id=a1b2c3d4…  host=res.cloudinary.com url_hash=…
── OCR ────────────────────────────────────
  text=pdf_text  pages=2  download=40ms  extract=55ms
  fields  found=6  missing=2
  gaps    phone, address
── LLM ────────────────────────────────────
  skipped  (use_llm=false — OCR only)
── FINAL ──────────────────────────────────
  status=completed  compliance=pass  total=120ms
────────────────────────────────────────────
```

**Verbose** (`LOG_VERBOSE=true`) also emits `pipeline_stage`, `extraction_audit`, and per-field lines.

### 6.3 What each field line tells you (verbose mode)

| Token | Meaning |
|---|---|
| `key` | Field name (snake_case internal, or camelCase if host mode) |
| `present` | Whether a value was extracted |
| `conf` | Confidence 0–1 |
| `source` | `ocr` \| `pdf_text` \| `local_gapfill` \| `local_llm` \| `groq` \| `discovery` \| `derived` \| … |
| `derived` | Computed (e.g. first-aid expiry from issue + validity) |
| `value` | Only when `LOG_FIELD_VALUES=true` |

---

## 7. Response shape (essentials)

```json
{
  "document_id": "uuid",
  "document_type": "first_aid_certificate",
  "extraction_status": "completed",
  "fields": {
    "full_name": {
      "value": "Jane Citizen",
      "confidence": 0.85,
      "source_page": 1,
      "bbox": [0.1, 0.2, 0.5, 0.25],
      "source": "ocr"
    }
  },
  "warnings": [{ "code": "…", "message": "…", "field": null }],
  "compliance": { "overall": "pass", "checks": [] },
  "host_field_mode": false,
  "pipeline_version": "0.13.0"
}
```

Statuses: `completed` | `needs_review` | `failed`

---

## 8. Configuration knobs (high signal)

| Area | Keys |
|---|---|
| OCR | `OCR_ENGINE`, `OCR_FALLBACK_ENGINE=rapidocr`, `OCR_FALLBACK_CONF_THRESHOLD` |
| Vision | `OCR_OSD_ENABLED`, `OCR_PERSPECTIVE_ENABLED`, `OCR_GLARE_ESCALATE`, `OCR_MAX_LONG_SIDE` |
| Ranker | `ENABLE_CANDIDATE_RANKER`, `CANDIDATE_RANKER_MODEL_PATH`, `CANDIDATE_RANKER_MIN_SCORE` |
| Shadow ranker | `ENABLE_RANKER_SHADOW`, `CANDIDATE_RANKER_SHADOW_PATH` (agreement logged; no values) |
| Safety | `ALLOWED_FILE_HOSTS`, `MAX_FILE_SIZE_MB`, `MAX_PAGES_PER_DOCUMENT` |
| Logging | `LOG_LEAN`, `LOG_VERBOSE`, `LOG_EXTRACTION_AUDIT`, `LOG_FIELD_VALUES` |

Full examples: `.env.example`. API contract: `docs/contract.md`.

---

## 9. Hosting note (minimal VPS)

- Designed for **CPU-only**; no GPU required  
- Practical minimum: **2 vCPU / 2 GB RAM** (1 GB is tight)  
- Run **one** uvicorn worker; OCR is CPU/RAM heavy per concurrent job  
- Install system `tesseract-ocr`; RapidOCR models load once via ONNX Runtime  

---

## 10. Related docs

| Doc | Audience |
|---|---|
| [contract.md](contract.md) | API integrators (Node/React) |
| [FRONTEND_PROCESS_TWO_WAYS.md](FRONTEND_PROCESS_TWO_WAYS.md) | Frontend: OCR-only vs OCR+LLM process calls |
| [AECUSCARE_TRAINING_CONTRACT.md](AECUSCARE_TRAINING_CONTRACT.md) | Host field / Mongo mapping |
| [FIELD_SCHEMA_AND_EXTRACTION_GUIDE.md](FIELD_SCHEMA_AND_EXTRACTION_GUIDE.md) | Field inventory |
| [PHASE2_GENERALISE_AND_HARDEN_GUIDE.md](PHASE2_GENERALISE_AND_HARDEN_GUIDE.md) | Earlier harden phases |
| This file | Full system review + test + logging |

---

## 11. Review questions for peers

1. Is `needs_review` preferred correctly over risky auto-complete?  
2. Are host `target_fields` mappings complete for Citizen / PR / visa packs?  
3. Are phone-photo failures landing in review with useful warning codes?  
4. Is logging safe for production (`LOG_FIELD_VALUES=false`)?  
5. Is 2GB VPS sizing acceptable for expected onboarding volume?  
