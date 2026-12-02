# AecusCare OCR — End-to-End System Review Document

**Document ID:** `ocr-nov-1-review-doc`  
**Audience:** Engineers, product, partners reviewing or integrating the service  
**Pipeline version:** `0.20.1`  
**Date context:** November 2026  
**Status:** Shareable technical overview (not a black-box “OCR model” pitch)

---

## 0. Executive summary (one minute)

AecusCare Document Intelligence is a **local / CPU FastAPI microservice** that turns identity and compliance document files (PDF/image URLs) into **structured, validated fields** for worker onboarding.

It is **not** a single end-to-end neural OCR product. Intelligence comes from a **governed multi-layer pipeline**:

1. Safe download → OCR → classify → specialised / registry extract → candidate ranking → grounding & validators → status  
2. Learning from **synthetic fixtures + verified real labels + human corrections** (LightGBM ranker)  
3. Fail-safe outcomes: `completed` | `needs_review` | `failed` — **never invent values**

| Principle | Meaning |
|-----------|---------|
| Wrong@completed &lt; 1% | Prefer `needs_review` over a confident wrong answer |
| Synthetic ≠ real | Fixture 100% proves regressions did not break parsers; real accuracy is a separate scoreboard |
| No default LLM | Optional LLM for free-form CV/unknown only; `ENABLE_LOCAL_LLM=false` by default — see `docs/OPTIONAL_LOCAL_LLM_ARCHITECTURE_REVIEW.md` |
| Privacy | No field values / OCR text / full URLs in production logs; no scraped ID corpora |

**Elevator for other agents:**  
“Governed multi-layer extractor for AU compliance docs: OCR → classify → specialised parse → rank candidates → ground → validate. Learning is fixtures + real labels + corrections, not a black-box OCR model. Next precision gain is verified real data + failure-driven extractors.”

---

## 1. Where this service sits in the product

```mermaid
flowchart LR
  subgraph Host["Host application"]
    React[React onboarding UI]
    Node[Node API + MongoDB + Cloudinary]
  end
  subgraph OCR["AecusCare OCR :8001"]
    API[FastAPI]
    PG[(Postgres extractions)]
  end
  Worker[Worker uploads document]
  Worker --> React --> Node
  Node -->|"POST file_url + API key"| API
  API --> PG
  API -->|"JSON fields + status"| Node
  Node -->|"review → confirmed values"| Mongo[(MongoDB worker record)]
```

| This service **owns** | This service **does not own** |
|----------------------|-------------------------------|
| Allowlisted download, OCR, classify, extract, validate, compliance | Worker auth, Cloudinary uploads |
| Short-term extraction JSON in Postgres | Long-term worker document store (Mongo) |
| Corrections API (`PATCH` fields) → ranker training signal | Full React Document AI Studio UI |
| Ops metrics (no PII) | Prometheus/Grafana (optional later) |

---

## 2. Tech stack (what we use)

| Layer | Technology |
|-------|------------|
| Runtime | Python 3.12, FastAPI, uvicorn |
| Database | PostgreSQL (`document_extractions`, `extraction_models`) |
| PDF / images | PyMuPDF (`fitz`), Pillow, OpenCV |
| OCR primary | Tesseract (`eng`) |
| OCR fallback | RapidOCR (ONNX) when confidence is weak |
| Ranking | Heuristic + optional LightGBM (`models/candidate_ranker.txt`) |
| Schemas | YAML document registry + declarative extraction models API |
| Eval | `python -m app.eval` (synthetic) + manifest real-world suite |
| Ops | In-process metrics + `GET /api/v1/ops/*` |

**Hard constraints:** local CPU; no paid cloud OCR/LLM APIs in the default path; SSRF allowlist on downloads (`ALLOWED_FILE_HOSTS`).

---

## 3. Multi-layer architecture (how intelligence is organised)

```mermaid
flowchart TB
  subgraph L0["L0 Ingest"]
    DL[SSRF-safe download]
    Hash[SHA-256 + cache key]
  end
  subgraph L1["L1 Vision / OCR"]
    Inspect[Magic bytes / pages / text layer]
    PdfText[PyMuPDF text layer]
    Pre[OpenCV preprocess]
    Tess[Tesseract]
    Rapid[RapidOCR fallback]
    Layout[PageLayout tokens + lines]
    MRZ[MRZ / QR optional]
  end
  subgraph L2["L2 Classify"]
    Rules[YAML keyword / title rules]
    Hint[Host type hint]
  end
  subgraph L3["L3 Extract"]
    Spec[Specialised extractors]
    Gen[Label-anchored + registry]
    Disc[Discovery merge]
    Gap[Local gap-fill grounded]
  end
  subgraph L4["L4 Rank"]
    Rank[LightGBM / heuristic candidate pick]
  end
  subgraph L5["L5 Safety"]
    Ground[Global grounding]
    Val[Validators + patterns]
    Comp[Compliance rules]
    Status[completed / needs_review / failed]
  end
  subgraph L6["L6 Learn"]
    Fix[Synthetic fixtures]
    Real[training_data verified GT]
    Corr[corrections.jsonl]
    Train[train_candidate_ranker]
  end
  DL --> Hash --> Inspect
  Inspect --> PdfText
  Inspect --> Pre --> Tess --> Rapid
  Tess --> Layout --> Rules
  Hint --> Rules
  Rules --> Spec --> Gen --> Rank --> Disc --> Gap
  Gap --> Ground --> Val --> Comp --> Status
  Fix --> Train
  Real --> Train
  Corr --> Train
  Rank -.-> Train
```

### Layer responsibility matrix

| Layer | Must do | Must **not** do |
|-------|---------|-----------------|
| L0 Ingest | Safe fetch, hash, size limits | Store permanent files; log URLs/PII |
| L1 OCR | Pixels/PDF → text + geometry | Invent text; pick business fields |
| L2 Classify | Document type + top-K candidates | Final field values |
| L3 Extract | Type-specific field candidates | Override failed validators |
| L4 Rank | Choose best **candidate among OCR spans** | Force invalid patterns |
| L5 Ground/validate | Value must appear in OCR; format/compliance | Complete with ungrounded guesses |
| L6 Learn | Improve L3–L4 from labels | Train on synthetic-only and claim “real accuracy” |

**Design rule:** deterministic parsers + validators for fixed formats (licence numbers, WWCC patterns, MRZ). Ranker only where layout varies. Optional LLM last-resort only (off by default).

---

## 4. Request lifecycle (end-to-end)

```text
file_url (+ optional hinted type / model_id / target_fields)
  → SSRF allowlist download + SHA-256
  → inspect (PDF/image, pages, text layer?)
  → text path:
        PDF with usable text  → PyMuPDF text layer (skip OCR)
        else                  → light OpenCV preprocess → Tesseract
                                if conf low → escalate preprocess → RapidOCR
  → PageLayout (bboxes / lines)
  → classify (YAML rules; host hint strengthens / locks type)
  → extract (specialised-first, then registry/generic fill)
  → discovery merge + local gap-fill (must be grounded in OCR)
  → MRZ / QR when present
  → validate + compliance
  → optional host projection (snake_case → Mongo camelCase)
  → status: completed | needs_review | failed
  → persist Postgres + return JSON
  → cache by (file hash, pipeline_version, type [, model])
```

### Status semantics

| Status | Meaning |
|--------|---------|
| `completed` | Required fields present, validators pass, confidence OK |
| `needs_review` | Missing/low-conf/ambiguous/ungrounded/compliance soft-fail — **safe default** |
| `failed` | Hard failure (download, unsupported media, etc.) |

**Production goal:** wrong-but-completed rate ≤ **1%**. Uncertain → review, never invent.

---

## 5. Document types we handle

Registry lives in `app/registry/*.yaml`. Adding a type = YAML (+ optional specialised extractor). No hard-coded host coupling.

| Type key | Display / purpose | Specialised extractor? |
|----------|-------------------|------------------------|
| `first_aid_certificate` | HLTAID / first aid units, RTO, dates | Yes |
| `wwcc` | Working with Children / WWVP / Blue / Ochre | Yes |
| `drivers_licence` | AU states + KE/NZ/UK stubs | Yes |
| `passport` | Identity + MRZ where applicable | Registry / MRZ path |
| `vevo` | Visa entitlement verification | Yes |
| `visa_grant` | ImmI / grant notice | Yes |
| `ndis_worker_screening` | NDIS screening check | Yes |
| `ndis_orientation_certificate` | NDIS orientation module | Yes |
| `police_check` | National police check outcome | Yes |
| `insurance_policy` | Motor / comprehensive policy schedule | Yes |
| `liability_insurance` | Certificate of Currency | Yes |
| `vehicle_registration` | State rego certificate | Yes |
| `vaccination` | AIR / immunisation history | Yes |
| `training_certificate` | Short course / completion cert | Yes |
| `qualification_certificate` | RTO / conferred qualification | Registry + enrich |
| `cv` | Free-form résumé-like text | Yes (conservative) |
| `unknown` | Discovery essentials only | Discovery → always review |

---

## 6. Primary APIs (integration surface)

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/api/v1/documents/process` | Main extraction (API key). Body: `file_url`, optional type hint / `model_id` / `target_fields` |
| `PATCH` | `/api/v1/documents/{id}/fields` | Human corrections → appends training JSONL |
| `GET` | `/api/v1/documents/{id}/ocr` | Stored OCR lines + bboxes |
| `GET` | `/api/v1/health` | Liveness + uptime |
| `GET` | `/api/v1/ops/overview` | Process + DB window aggregates (**no PII**) |
| `GET` | `/api/v1/ops/performance` | Throughput / latency view |
| `*` | `/api/v1/models` | Declarative extraction-model CRUD, publish, playground |

Auth: `X-API-Key` (internal). Host contract details: `docs/contract.md`, `docs/AECUSCARE_TRAINING_CONTRACT.md`.

### Example process flow (conceptual)

```mermaid
sequenceDiagram
  participant Host as Node host
  participant API as FastAPI OCR
  participant OCR as Tesseract/RapidOCR
  participant DB as Postgres
  Host->>API: POST /documents/process file_url + hint
  API->>API: SSRF download + hash
  API->>OCR: preprocess + OCR (if needed)
  API->>API: classify → extract → ground → validate
  API->>DB: store extraction JSON
  API-->>Host: fields + extraction_status + warnings
  Host->>Host: review UI if needs_review
  Host->>API: PATCH corrections (optional)
```

---

## 7. OCR & vision behaviour (detail)

```mermaid
flowchart TD
  A[Inspect media] --> B{PDF text layer usable?}
  B -->|yes| C[PyMuPDF text]
  B -->|no| D[Light preprocess]
  D --> E[Tesseract primary]
  E --> F{Confidence OK?}
  F -->|yes| G[PageLayout]
  F -->|no| H[Escalate: CLAHE / glare / OSD / perspective]
  H --> I[RapidOCR fallback]
  I --> G
  C --> G
  G --> J[Photo quality gate]
  J -->|retake signals| K[warnings RETAKE_PHOTO / BLURRY / GLARE…]
  J --> L[Downstream classify]
```

Notable controls (env / settings): adaptive PDF DPI, deskew, glare escalate, max long side 2000px, band recovery budget, dual-engine confidence threshold.

---

## 8. Classification & extraction behaviour

### Classification
- Keyword + title-phrase scores from YAML (`rules_classifier.py`)
- Host hint boosts the expected type
- Returns `document_type`, confidence, `top_candidate_types`
- Near-miss handling: e.g. WWCC “registration” vs vehicle registration — keywords tuned + regression tests

### Extraction order (platform runtime)
1. **Specialised** extractor if registered for the type  
2. **Generic / label-anchored** fill for remaining nulls  
3. **Candidate ranker** chooses among spatial/label candidates  
4. **Discovery** essentials merge  
5. **Local gap-fill** only with values grounded in OCR text  
6. Patterns → `FIELD_INVALID`; validators + compliance → status  

```mermaid
flowchart LR
  T[Type known] --> S{Specialised?}
  S -->|yes| SP[Specialised fields]
  S -->|no| G[Generic only]
  SP --> G2[Generic fills gaps]
  G --> R[Rank candidates]
  G2 --> R
  R --> D[Discovery + gap-fill]
  D --> GR[Ground]
  GR --> V[Validate]
  V --> ST[Status]
```

---

## 9. Learning & evaluation loop

```mermaid
flowchart TD
  A[Collect specimens / fixtures] --> B[Draft ground truth]
  B --> C[Human verify]
  C --> D[Group split by issuer+variant+parent]
  D --> E{Change?}
  E -->|code/extractor| F[Ship extractor fix]
  E -->|ranker| G[Retrain LightGBM]
  F --> H[Synthetic gate app.eval]
  G --> H
  H --> I[Real gate manifest eval]
  I --> J[Bump pipeline_version]
  J --> K[Ops watch]
  C --> L[PATCH corrections.jsonl]
  L --> G
```

### Two scoreboards — never blend

| Suite | Command | What it proves |
|-------|---------|----------------|
| **Synthetic** | `python -m app.eval --min-field-exact 0.95` | Refactors did not break extractors (~120 fixtures) |
| **Real** | `python -m app.eval --manifest training_data/annotations/manifest.jsonl …` | Behaviour on verified / team-made corpus |
| **Ops** | `GET /api/v1/ops/performance` | Latency / throughput (no PII) |

**Current honest snapshot (pipeline 0.20.0):**
- Synthetic: ~**100%** field exact, **0%** wrong@completed, ~**3%** needs_review (fixture pack)  
- Real baseline seed: **8** team-made verified docs, report `reports/real_world_baseline.json` — **not** production phone-photo accuracy  
- D3 target: ≥ **100 verified** docs across 5 priority types (see annotation workflow)

### Ranker training

```bash
python scripts/seed_synthetic_corrections.py   # optional
python scripts/train_candidate_ranker.py --group-cv --calibrate
# → models/candidate_ranker.txt
# → models/ranker_<pipeline>_<datahash>.txt + .meta.json
```

**Shadow promotion:** set `ENABLE_RANKER_SHADOW=true` and `CANDIDATE_RANKER_SHADOW_PATH=…` to log old vs new agreement (field-level, **no values**) before swapping the primary model.

---

## 10. Dataset & annotation (real corpus)

```text
training_data/
  aecuscare/<type>/<variant>/<doc_id>/
    original.*  pages/  ocr_*.json  metadata.json  ground_truth.json
  annotations/manifest.jsonl
  splits/{train,validation,test}.txt
```

Binaries are **gitignored**. Consent / licence IDs required on ingest. Never scrape ID websites; never commit real worker PII.

| CLI | Purpose |
|-----|---------|
| `python -m app.dataset ingest …` | Deduped ingest + draft GT + dual OCR sidecars |
| `python -m app.dataset verify-status …` | Mark draft / verified / disputed |
| `python -m app.dataset split …` | Group-aware train/val/test (issuer+variant+parent) |
| `python -m app.dataset check-leakage` | Fail if a group appears in two splits |
| `python -m app.dataset stats` | Counts by type / issuer / verification |

Field states in ground truth: `present` | `missing_in_document` | `unreadable` | `ambiguous` | `not_applicable`.

---

## 11. Use cases (product)

### UC1 — Worker uploads WWCC during onboarding
1. Host stores file on Cloudinary; calls OCR with `file_url` + hint `wwcc`.  
2. Pipeline OCR → classify WWCC → specialised WWCC extractor → validate expiry.  
3. Return `completed` with name, number, expiry, state — or `needs_review` if OCR weak.  
4. Reviewer confirms in host UI; optional `PATCH` feeds corrections JSONL.

### UC2 — Motor insurance policy schedule
1. Hint `insurance_policy` or auto-classify from “policy number / period of insurance”.  
2. Extract policy #, cover, period, insurer, rego if present.  
3. Soft expiry / grounding warnings; host projects camelCase via `target_fields`.

### UC3 — VEVO / visa grant for work rights
1. Distinguish `vevo` vs `visa_grant` via keywords (VEVO vs ImmI grant notice).  
2. Extract subclass, grant number, expiry, conditions / entitlements.  
3. Compliance soft-check on expiry.

### UC4 — Poor phone photo of first-aid certificate
1. Photo quality gate may emit `BLURRY` / `GLARE` / `RETAKE_PHOTO`.  
2. Escalated preprocess + RapidOCR fallback.  
3. Prefer `needs_review` if unit codes or dates ungrounded — do not guess HLTAID codes.

### UC5 — Declarative custom model (future Studio)
1. Create draft model via `/api/v1/models`, validate, publish immutable version.  
2. Process with `model_id` / `model_version`.  
3. Same grounding + validators apply.

### UC6 — Continuous improvement after production miss
1. Failure appears as wrong field or review.  
2. Add fixture regression **or** verified real specimen.  
3. Fix specialised extractor **or** retrain ranker (not both blind).  
4. Pass synthetic + real gates; bump `PIPELINE_VERSION`.

---

## 12. Scenario matrix (capture conditions)

Scenario recipes live in `tests/scenarios/matrix.yaml`; seeded transforms in `app/testing/augment.py`.

| Scenario ID | Capture stress | Soft expect |
|-------------|----------------|-------------|
| `clean_digital` | Clean digital PDF/image | `completed` |
| `mild_skew` | Flatbed mild rotation | `completed` |
| `phone_skew` | Phone skew + mild blur/glare | `completed` |
| `glare_hotspot` | Flash / window glare | `needs_review` |
| `heavy_compression` | Messaging recompress | `needs_review` |
| `blurry_phone` | Motion blur | `needs_review` |
| `low_contrast_scan` | Faded photocopy | `completed` |

Synthetic fixture pack (~120) also covers issuer/layout diversity: AU DL states, WWCC variants (TAS/NSW/ACT/NT), insurers, vaccines, VEVO subclasses, visas, passports, training certs, CVs — gated by `tests/unit/test_scenario_pack.py`.

---

## 13. Safety, privacy, compliance

| Control | Behaviour |
|---------|-----------|
| SSRF | Host allowlist; timeouts; redirect limit |
| Grounding | Extracted value must match OCR text (`UNGROUNDED_VALUE`) |
| Date logic | Issue ≤ expiry; issue not future |
| Photo gate | Retake / blur / glare / crop warnings |
| Logging | Audit keys + conf by default; values off in staging/prod |
| Retention | Configurable `RETENTION_DAYS` on extraction rows |
| Data | Consent IDs on real corpus; no PII in tickets/external LLMs |
| Aged care screening | Police **3-year** validity; NDIS clearance checks; disclosable → review only; see [`AGED_CARE_WORKER_SCREENING_COMPLIANCE.md`](AGED_CARE_WORKER_SCREENING_COMPLIANCE.md) |

---

## 14. Ops & run commands (reviewer quick start)

```bash
# API
uvicorn app.main:app --host 0.0.0.0 --port 8001 --reload

# Synthetic regression (must stay green)
python -m app.eval --min-field-exact 0.95
python -m pytest -q

# Real scoreboard (separate)
python -m app.eval --manifest training_data/annotations/manifest.jsonl \
  --input training_data --report reports/real_world_baseline.json

# Ranker
python scripts/train_candidate_ranker.py --group-cv --calibrate
```

Health: `GET /api/v1/health`  
Ops: `GET /api/v1/ops/overview?hours=24` · `GET /api/v1/ops/performance?hours=24`

---

## 15. Maturity & roadmap (honest)

| Area | Today (0.20) | Next |
|------|--------------|------|
| Synthetic gate | Strong (~120 fixtures) | Keep ≥95% on every change |
| Real verified corpus | Seeded baseline; thin vs D3 target | Grow to 100 docs × 5 types |
| Thin types | Vaccination / VEVO / vehicle rego specialised | Expand from real failures |
| Ranker | Group-CV + versioned artifacts + shadow | Promote only after shadow agree |
| Doc-type ML | Rules only | Optional light n-gram vote later |
| Layout model | Light PageLayout | DocLayNet-style only if data justifies |
| LLM | Off | Optional local flag for CV/unknown only |
| Multi-doc PDF | Segments exist | Per-segment extract production-grade |
| Country packs | AU primary; NZ/UK stubs | Fill as specimens arrive |
| Observability | Ops JSON | Optional Prometheus |

---

## 16. What to ask stakeholders for

- Official specimens and consented redacted scans  
- Issuer / layout / state diversity  
- Annotation time for verification (D3)  
- **Not:** scraped ID images, production dumps without consent, blended “accuracy” headlines  

---

## 17. Related documents (deeper dives)

| Doc | Role |
|-----|------|
| [`SYSTEM_GUIDE.md`](SYSTEM_GUIDE.md) | Living system guide + version history |
| [`SMART_OCR_ARCHITECTURE.md`](SMART_OCR_ARCHITECTURE.md) | One-pager layers + metrics split |
| [`RUNBOOK.md`](RUNBOOK.md) | Operator commands |
| [`ANNOTATION_WORKFLOW.md`](ANNOTATION_WORKFLOW.md) | D3 verification path |
| [`DATASET_AND_SCENARIO_TRAINING_GUIDE.md`](DATASET_AND_SCENARIO_TRAINING_GUIDE.md) | Dataset D1–D10 |
| [`eval_results.md`](eval_results.md) | Synthetic vs real scoreboard notes |
| [`AGED_CARE_WORKER_SCREENING_COMPLIANCE.md`](AGED_CARE_WORKER_SCREENING_COMPLIANCE.md) | Guidance v2.0 → OCR compliance mapping |
| [`EXTRACTION_MODELS.md`](EXTRACTION_MODELS.md) | Declarative models API |
| [`contract.md`](contract.md) | Host ↔ OCR contract |
| `reports/real_world_baseline.json` | First real-suite report artifact |

---

## 18. Review checklist (for external reviewers)

- [ ] Understand this is **multi-layer**, not one OCR neural net  
- [ ] Accept **needs_review** as success when uncertainty is high  
- [ ] Treat synthetic 100% and real metrics as **separate**  
- [ ] Confirm privacy: no PII in logs / no scraped IDs  
- [ ] Confirm integration: Node owns Mongo; OCR owns Postgres extraction jobs  
- [ ] Confirm next precision lever: **verified real data + failure-driven extractors**  
- [ ] Confirm ranker changes need shadow → gate → pipeline bump  

---

*End of `ocr-nov-1-review-doc.md` — AecusCare OCR pipeline `0.20.0`.*
