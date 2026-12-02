# AecusCare OCR API contract

Frozen for Node/React integration. Additive changes only.

## Auth
- Header: `X-API-Key: <INTERNAL_API_KEY>` or `Authorization: Bearer <INTERNAL_API_KEY>`

## POST `/api/v1/documents/process`

**Frontend agent (two call modes):** [`FRONTEND_PROCESS_TWO_WAYS.md`](FRONTEND_PROCESS_TWO_WAYS.md) — OCR-only vs OCR+LLM request bodies, A/B, and `extras.llm_assist`.

### Request
```json
{
  "file_url": "https://res.cloudinary.com/.../file.pdf",
  "external_document_id": "optional-mongo-id",
  "worker_id": "optional",
  "mime_type": "optional",
  "file_type_hint": "application/pdf",
  "hinted_document_type": "drivers_licence",
  "expected_document_type": "drivers_licence",
  "certification_type_name": "Driving License",
  "residency_status": "Citizen",
  "target_fields": ["licenseNo", "state", "issuedDate", "expiryDate"],
  "locale": "en-AU",
  "worker_registered_name": "optional",
  "worker_display_name": "optional",
  "caller_role": "optional",
  "caller_user_id": "optional",
  "force": false,
  "use_llm": false,
  "use_llm_rag": null,
  "model_id": "optional-extraction-model-key",
  "model_version": 1,
  "workspace_id": "default"
}
```

- `worker_id` / `worker_display_name` / `worker_registered_name`: **target worker** being reviewed or onboarded (worker self-serve and admin). Name match / `NAME_MISMATCH` uses these only. Matching strips honorifics (Mr/Mrs/Ms/Miss/Mx/Dr/Prof) on both sides; `raw_text` keeps the OCR form.
- `caller_role` / `caller_user_id` (optional): host caller observability (e.g. admin). Logged and may appear in `extras`; **never** used for name match.
- `force` (bool, default `false`): when `false`, a completed prior result for the same file SHA-256 + `pipeline_version` + hinted type (and model key/version when set) may be returned from cache.
- `use_llm` (bool, default `false`): **OCR-only by default.** When `true` **and** server `ENABLE_LOCAL_LLM=true`, optional Groq/Ollama gap-fill runs after specialised extractors for types allowed by `LLM_ELIGIBLE_DOCUMENT_TYPES` (default `*` = all types). OCR values are kept; LLM only fills empty fields (grounded). Use `force: true` when A/B-ing or after LLM config changes. Cache keys separate OCR-only vs LLM runs.
- `use_llm_rag` (bool|null): when `use_llm` is true, `null` uses `ENABLE_LLM_RAG`; `true`/`false` overrides few-shot RAG for this request.
- When LLM runs, `extras.llm_assist` summarises provider/stack/RAG counts and accepted field keys (no OCR text / PII). `extras.llm_stack` is `langchain_groq` when LangChain+Groq is used.
- Host onboarding contract: see [`AECUSCARE_TRAINING_CONTRACT.md`](AECUSCARE_TRAINING_CONTRACT.md).
- When `target_fields` is set, `fields` uses **Mongo camelCase** keys (`host_field_mode: true`); OCR internals are in `extras.fields_internal`.
- Without `target_fields`, response stays legacy snake_case (backward compatible).
- `expected_document_type` / `certification_type_name` resolve via `document_aliases.yaml`; extraction locks to the hint.
- `model_id` / `model_version` (optional): use a published configurable extraction model. When omitted, the legacy hint path is unchanged. See [`EXTRACTION_MODELS.md`](EXTRACTION_MODELS.md).

### Response
```json
{
  "document_id": "uuid",
  "external_document_id": null,
  "document_type": "drivers_licence",
  "document_title_detected": "Driving Licence",
  "classification_confidence": 0.95,
  "extraction_status": "needs_review",
  "status_user_message": "We need you to review this document before it can be confirmed.",
  "fields": {
    "full_name": {
      "value": "...",
      "raw_text": "...",
      "confidence": 0.85,
      "source_page": 1,
      "derived": false,
      "bbox": [0.12, 0.08, 0.55, 0.11],
      "source": "ocr"
    }
  },
  "warnings": [
    {
      "code": "EXPIRED",
      "message": "Document expired",
      "field": "expiry_date",
      "severity": "fail",
      "user_message": "This document looks expired. Please upload a current certificate."
    }
  ],
  "issues": [
    {
      "code": "EXPIRED",
      "severity": "fail",
      "field": "expiry_date",
      "message": "Document expired",
      "user_message": "This document looks expired. Please upload a current certificate.",
      "source": "warning"
    }
  ],
  "file_url": "https://...",
  "name_match_score": null,
  "cache_hit": false,
  "top_candidate_types": [
    {"document_type": "drivers_licence", "score": 12, "confidence": 0.95, "display_name": "Driving Licence"}
  ],
  "extras": {
    "dates": [{"value": "21/01/2024", "role": "expiry", "raw_text": "21 January 2024", "confidence": 0.8}],
    "candidate_names": [],
    "id_tokens": [],
    "emails": [],
    "phones": [],
    "amounts": []
  },
  "corrections": [],
  "compliance": {
    "is_expired": false,
    "days_to_expiry": 120,
    "name_matches_worker": true,
    "name_match_score": 0.8,
    "checks": [
      {
        "code": "DOC_IN_DATE",
        "passed": true,
        "message": "...",
        "field": "expiry_date",
        "severity": "info",
        "user_message": "Looks good."
      }
    ],
    "overall": "pass",
    "matched_variant": null,
    "user_summary": "Screening checks look OK for this document."
  },
  "document_segments": [
    {"document_type": "first_aid_certificate", "page_numbers": [1], "classification_confidence": 0.9}
  ],
  "barcodes": [],
  "matched_variant": null,
  "extraction_model": null,
  "extraction_model_version": null,
  "ocr_engine": "tesseract",
  "ranker_version": "heuristic_v1",
  "field_candidates": {},
  "pipeline_version": "0.16.0"
}
```

### Field envelope (additive)
- `bbox`: optional normalised `[x0, y0, x1, y1]` in `0..1` relative to the source page (for review UI highlight). `null` when unknown.
- `source`: optional `ocr` | `pdf_text` | `discovery` | `recovery` | `derived` | `human_correction` | `local_gapfill` | `local_llm` | `groq`.
- `extraction_model` / `extraction_model_version`: set when `model_id` was used.
- `ocr_engine` / `ranker_version` / `pipeline_version`: processing stamps for audit.
- `field_candidates`: map of field → top alternative `{value, raw_text, confidence, label, bbox, page}` for review UI.

### User-facing errors (frontend)
- Prefer **`issues[]`** for banners / toasts: each has `code`, `severity` (`info`|`warn`|`fail`), optional `field`, technical `message`, and **`user_message`** (safe to show; no PII).
- `warnings[]` and `compliance.checks[]` also include `user_message` (and warnings include `severity`).
- `status_user_message` summarises `extraction_status`; `compliance.user_summary` summarises overall compliance.
- Frontend can map `field` → highlight the matching key in `fields` / host `target_fields`.

### Phase 3 (local only — no third-party model APIs)
- Missing required fields may be filled by **local gap-fill** (layout/labels/MRZ) with `source: local_gapfill` and warning `LOCAL_GAPFILL`.
- Optional **LLM** fallback (`ENABLE_LOCAL_LLM`, default off) may propose candidates with `source: local_llm` or `source: groq` after OCR + specialised extractors. Default allowlist is all types (`LLM_ELIGIBLE_DOCUMENT_TYPES=*`). Unknown / unsupported (unseen) types use discovery + the same LLM gap-fill on the `unknown` schema and always return `needs_review`. Optional few-shot RAG (`ENABLE_LLM_RAG`) injects similar verified examples when the LLM is invoked. Candidates must pass grounding and existing validators; the LLM never overwrites filled OCR fields and never sets `extraction_status` or compliance. See `extras.extraction_context` (`unseen_document`, `type_source`, `mode`) and [`FRONTEND_PROCESS_TWO_WAYS.md`](FRONTEND_PROCESS_TWO_WAYS.md) for production request/response practice.
- OCR engines are local (`OCR_ENGINE=tesseract`, gated `OCR_FALLBACK_ENGINE=rapidocr`; `tesseract_sparse` still available).
- Adaptive DPI + recovery skip improve latency without external calls.

### Phase A/B (0.13 — local ML/CV under rules)
- Strong preprocess (OSD, perspective warp, glare) runs only before fallback OCR.
- RapidOCR (ONNX) is the default confidence-gated second engine.
- Candidate ranker (heuristic; optional LightGBM at `CANDIDATE_RANKER_MODEL_PATH`) ranks label/layout candidates; never invents text.
- Env knobs: `OCR_OSD_ENABLED`, `OCR_PERSPECTIVE_ENABLED`, `OCR_GLARE_ESCALATE`, `OCR_MAX_LONG_SIDE`, `ENABLE_CANDIDATE_RANKER`, `CANDIDATE_RANKER_MIN_SCORE`.
- Issuer-held-out eval: `python -m app.eval --issuer-holdout`.

### Phase 0.14 — safety metrics & real-world gates
- Eval tracks **wrong-but-completed** (target &lt; 1%), needs_review rate, high-conf calibration, and separate `quality` scoreboards.
- Global grounding (`UNGROUNDED_VALUE`); always-on date cross-checks; `NAME_MISMATCH` → review.
- Photo quality gate: `RETAKE_PHOTO` / `BLURRY` / `LOW_RES` / `GLARE` / `CROPPED`.
- PATCH corrections append to `data/corrections.jsonl` for ranker retrain.
- `APP_ENV=production` refuses boot if `LOG_FIELD_VALUES=true`.
- Real-sample pack guide: `tests/fixtures/REAL_SAMPLES.md`.

### Phase 0.15 — configurable extraction models
- Declarative models in Postgres (`extraction_models` / `model_versions`); YAML types exposed as built-in published v1.
- CRUD / validate / publish under `/api/v1/models`; playground `POST /api/v1/models/{key}/test`.
- `GET /api/v1/documents/{id}/ocr` returns stored page texts + line bboxes.
- Declarative field failures emit blocking `FIELD_INVALID`.
- Full guide: [`EXTRACTION_MODELS.md`](EXTRACTION_MODELS.md).

### Compliance (Phase 2)
- `compliance.overall`: `pass` | `review` | `fail`
- Includes expiry windows, fuzzy worker name match, and per-type rules (police freshness, first-aid units, WWCC format, insurance covers today, visa status).
- `document_segments`: consecutive same-type page groups for multi-document PDFs.
- `barcodes`: QR payloads decoded via OpenCV (when present on scanned pages).
- `extras.mrz`: ICAO MRZ parse result when MRZ lines are detected.

### PATCH `/api/v1/documents/{document_id}/fields`
Human correction feedback loop (same API key auth).

```json
{
  "fields": {
    "full_name": { "value": "Corrected Name", "raw_text": "optional" }
  },
  "reviewer_id": "optional"
}
```

Merges values into stored extraction, appends `corrections[]` history, sets `extraction_status` to `completed` and DB status to `CONFIRMED`.

After a host-mode process (`target_fields` → camelCase `fields`), PATCH keys should match the stored keys (`expiryDate`, `number`, …). Snake_case internals (`expiry_date`) are also accepted and mapped onto the host key when `host_field_mode` is true.

### Admin via host proxy

SAASNDIS (or any host) admin Document Intelligence does **not** call a separate OCR admin API and does **not** send admin JWT to OCR.

| Concern | Who owns it |
|---------|-------------|
| Browser → host | Host session / admin auth |
| Host → OCR | Shared `INTERNAL_API_KEY` only |
| Target worker identity | Request body: `worker_id`, `worker_display_name` / `worker_registered_name` |
| Admin caller (optional) | `caller_role`, `caller_user_id` — logging / extras only |
| Review UI Apply to WorkerProfile | Host + Mongo — out of OCR scope |

Same endpoints:

1. **Extract (Way 1):** `POST /api/v1/documents/process` with `use_llm: false`, `target_fields`, target worker name.
2. **Enhance (Way 2):** same endpoint with `use_llm: true`, `force: true` (and optional `use_llm_rag`).
3. **Submit corrections:** `PATCH /api/v1/documents/{document_id}/fields` with camelCase host keys + `reviewer_id`.

If the host gets **503**, OCR is unreachable (process down / wrong port). **401** means API key mismatch — not the same as 503.

Details for request bodies: [`FRONTEND_PROCESS_TWO_WAYS.md`](FRONTEND_PROCESS_TWO_WAYS.md).

### Smart discovery
- Classifier always returns ranked `top_candidate_types` (max 5).
- Every request runs type-agnostic discovery; results fill missing fields and populate `extras`.
- `document_type: "unknown"` still returns discovered essentials and `needs_review`.

### Date fields
All date field `value`s are canonical **`dd/mm/yyyy`** (zero-padded, e.g. `21/01/2024`).
OCR may read “January 21, 2024” or “21 Jan 2024”; that stays in `raw_text` only.
Do not store month-name or ISO forms in `value` — Node/UI/DB should use `value` as-is for display and persistence.

### Type-specific field names
Prefer the semantic field for each document type.

For `ndis_worker_screening`:
- `worker_screening_id` — canonical Worker Screening ID from the clearance letter
- `application_number` — Application ID / number
- `document_number` — derived mirror of `worker_screening_id` (`derived: true`) for generic clients

For `visa_grant` (ImmI / Home Affairs grant notice):
- `visa_grant_number` — canonical visa grant number
- `visa_subclass`, `grant_date`, `passport_number`, `application_id`, `transaction_reference`
- `document_number` — derived mirror of `visa_grant_number` (`derived: true`)

For `insurance_policy` (RAC / NRMA / other AU motor schedules):
- `policy_number` — canonical policy number
- `cover_type`, `issue_date` / `expiry_date` (period of insurance), vehicle fields
- `document_number` — derived mirror of `policy_number` (`derived: true`)
- Never return full payment card numbers

For `cv` (resume / curriculum vitae):
- `full_name`, `email`, `phone`, `linkedin_url`, `location`
- `professional_summary`, `skills[]`, `languages[]`, `certifications[]`
- `work_experience[]` objects: `title`, `company`, `start_date`, `end_date`, `highlights`
- `education[]` objects: `qualification`, `institution`, `start_date`, `end_date`

### `extraction_status` (API enum — lower-case snake)
| Value | Meaning |
|---|---|
| `completed` | Required fields present and validators passed |
| `needs_review` | Missing/low-confidence fields or soft validator warnings |
| `failed` | Download/OCR/unsupported failure |

DB internal processing statuses may differ (`EXTRACTED`, `NEEDS_REVIEW`, …); clients must use **`extraction_status`** from this response.

### Warnings
Stable `code` strings (e.g. `FIELD_MISSING`, `EXPIRED`, `TEXT_SOURCE`, `CACHE_HIT`). Messages are human-readable; never treat them as PII-free for logging of field **values**.

## GET `/api/v1/health`
Liveness; may include DB check.

## Logging rules
- Never log OCR text, field values, or full file URLs.
- Allowed: document_id, status, warning codes, field counts, stage timings_ms, host + short URL hash.
