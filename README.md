# AecusCare OCR (Python FastAPI)

Document intelligence microservice for the AecusCare onboarding flow.

Your existing **Node + MongoDB + Cloudinary** app owns worker auth, uploads, and saving confirmed fields.  
This service receives a **Cloudinary file URL**, extracts structured fields, stores the extraction locally in **Postgres**, and returns JSON for the Node backend / React review UI.

```text
React onboarding
  → Node (MongoDB + Cloudinary)
      → POST Cloudinary URL to FastAPI :8001
          → download / OCR / classify / extract (later)
          → save extraction row in Postgres
          → return JSON candidates
      → Node shows review UI and saves confirmed values to MongoDB
```

## What lives where

| System | Responsibility |
|---|---|
| Node + MongoDB (existing app, other folder) | Auth, worker docs metadata, Cloudinary upload |
| **This FastAPI service** | OCR, classification, field extraction |
| **Postgres (Docker here)** | Extraction jobs + extracted JSON for this OCR service |

## Requirements

- Docker Desktop
- Python 3.12 (`/opt/homebrew/bin/python3.12`)
- Tesseract OCR (`brew install tesseract`) for scanned PDFs / images

## Pipeline status (P2-A / P2-B)

`POST /api/v1/documents/process` now:

1. Validates `file_url` (https + host allowlist + public IP only); rejects control characters in paths
2. Downloads once, hashes SHA-256; returns cached result for same hash + `pipeline_version` + type unless `force=true`
3. Extracts text: PyMuPDF text layer first, else Tesseract OCR (parallel registry-driven band recovery when configured)
4. Classifies (ranked `top_candidate_types`) → extracts via specialised/registry extractors → fills gaps with universal discovery → validates
5. Unknown docs still return essential fields + `extras` (`needs_review`)
6. Persists extraction JSON in Postgres; API `extraction_status` is lower-case (`completed` | `needs_review` | `failed`)

**Shareable system guide (architecture, what is built, how to test, logging):**  
[`docs/SYSTEM_GUIDE.md`](docs/SYSTEM_GUIDE.md)

Contract: [`docs/contract.md`](docs/contract.md). Phase 2 guide: [`docs/PHASE2_GENERALISE_AND_HARDEN_GUIDE.md`](docs/PHASE2_GENERALISE_AND_HARDEN_GUIDE.md).

**Retention:** extraction rows are short-term review storage (`RETENTION_DAYS`, default 90). Confirmed values belong in the main Mongo app after human review.

**Privacy:** logs never include full file URLs or raw OCR page text. Field **values** are logged only when `LOG_FIELD_VALUES=true` (local debug). Default audit logs type + field keys + confidence + source.

## Quick start

### 1. Environment

```bash
cd "/Users/sajankoirala/Documents/Sajan Python/OCR"
cp .env.example .env   # if needed
```

Important values in `.env`:

```bash
INTERNAL_API_KEY=replace-with-a-long-random-secret
DATABASE_URL=postgresql+asyncpg://aecuscare:YOUR_PASSWORD@127.0.0.1:5433/aecuscare
POSTGRES_PASSWORD=YOUR_PASSWORD
```

Adminer password = `POSTGRES_PASSWORD` from `.env`.

### 2. Start Postgres + Adminer

```bash
docker compose up -d
docker compose ps
```

| Service | URL |
|---|---|
| Postgres | `127.0.0.1:5433` |
| Adminer | http://127.0.0.1:8080 |

**Adminer login**

| Field | Value |
|---|---|
| System | PostgreSQL |
| Server | `postgres` |
| Username | `aecuscare` |
| Password | value of `POSTGRES_PASSWORD` in `.env` |
| Database | `aecuscare` |

### 3. Python virtualenv + API

```bash
source .venv/bin/activate
uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

Open:

- http://127.0.0.1:8001/
- http://127.0.0.1:8001/api/v1/health
- http://127.0.0.1:8001/docs

On startup the API creates the `document_extractions` table in Postgres.

### 4. Process a Cloudinary URL (from Node)

```bash
curl -X POST http://127.0.0.1:8001/api/v1/documents/process \
  -H "Content-Type: application/json" \
  -H "X-API-Key: replace-with-a-long-random-secret" \
  -d '{
    "file_url": "https://res.cloudinary.com/demo/image/upload/sample.jpg",
    "external_document_id": "mongo_doc_123",
    "worker_id": "worker_456",
    "mime_type": "image/jpeg",
    "hinted_document_type": "first_aid_certificate"
  }'
```

You can also send `Authorization: Bearer <INTERNAL_API_KEY>`.

### Example response shape

```json
{
  "document_id": "uuid-from-ocr-postgres",
  "external_document_id": "mongo_doc_123",
  "document_type": "first_aid_certificate",
  "classification_confidence": null,
  "extraction_status": "needs_review",
  "fields": {
    "full_name": { "value": null, "confidence": null, "source_page": null },
    "course_code": { "value": null, "confidence": null, "source_page": null }
  },
  "warnings": [
    "OCR extraction is not implemented yet. This is a pipeline stub."
  ],
  "file_url": "https://res.cloudinary.com/..."
}
```

## Project layout

```text
OCR/
├── app/
│   ├── main.py
│   ├── api/           # health, documents/process
│   ├── core/          # settings, API key auth
│   ├── db/            # SQLAlchemy async engine
│   ├── models/        # document_extractions table
│   ├── schemas/       # request/response contracts
│   ├── services/      # processing pipeline (OCR later)
│   ├── classifiers/   # document type rules/models later
│   └── extractors/    # First Aid / WWCC parsers later
├── docker-compose.yml
├── requirements.txt
└── .env
```

## Postgres table (OCR service)

`document_extractions`

| Column | Purpose |
|---|---|
| `id` | OCR job id returned as `document_id` |
| `external_document_id` | Mongo/Node document id |
| `worker_id` | Worker reference from Node |
| `file_url` | Cloudinary URL |
| `document_type` | Classified / hinted type |
| `processing_status` | `UPLOADED` … `NEEDS_REVIEW` / `FAILED` |
| `extraction_data` | Full JSON response payload |
| `error_message` | Failure detail |

## Ready-to-go test

```bash
python -m pytest -q
python -m app.eval
# optional: python -m app.eval --issuer-holdout
```

Then start API and hit `/api/v1/health` + one `documents/process` call.  
Full checklist + peer-review guide: [`docs/SYSTEM_GUIDE.md`](docs/SYSTEM_GUIDE.md).

### Logging (understand type + fields)

```bash
# .env — local debugging of extracted values
LOG_EXTRACTION_AUDIT=true
LOG_FIELD_VALUES=true
```

Look for `extraction_audit` and `extraction_field` lines in the uvicorn console.

## Roadmap

1. **Done** — API + Postgres + download/OCR pipeline  
2. **Done** — Registry extractors (First Aid, WWCC, NDIS, licence, passport, …)  
3. **Done** — Vision layout, compliance, host projection, local gap-fill  
4. **Done (0.13)** — RapidOCR fallback + candidate ranker  
5. **Next** — Node review UI integration; optional classify ML / retrain loop  

### Consistent extraction architecture

```text
download → inspect → OCR (+ RapidOCR if conf low)
                 → classify (YAML rules; host hint locks type)
                 → extract → ranker → gap-fill → validate → compliance
                 → host target_fields projection → respond
```

- Registry: `app/registry/`
- Guides: `docs/SYSTEM_GUIDE.md`, `docs/FIELD_SCHEMA_AND_EXTRACTION_GUIDE.md`, `docs/contract.md`
- Eval: `python -m app.eval`

## Daily commands

```bash
docker compose up -d
source .venv/bin/activate
uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```
