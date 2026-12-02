# AecusCare OCR: Next Steps Guide (for the Cursor agent)

Read the status handoff first. Scaffolding, `/process` endpoint and Postgres storage exist. This guide covers the extraction pipeline, in order, with rules to follow.

## 0. Ground rules (apply to every milestone)

1. **Scope:** Python FastAPI service only. Never connect to the main app's MongoDB. Never add Node/Prisma code.
2. **Human-in-the-loop:** output is suggested values. Node/React shows them for worker/admin confirmation. This service never marks anything as "verified".
3. **Privacy (NDIS docs are sensitive PII):**
   - Never log extracted values, raw OCR text, or full file URLs. Log job id, document type, status, timings only.
   - Download to a temp file, process, then delete it in a `finally` block. Do not keep files on disk.
   - Store only what is needed in `document_extractions`. Add a configurable retention note in README.
4. **Security on `file_url` (SSRF):** allow only `https`, only an allowlisted host list from config (e.g. `res.cloudinary.com` plus your cloud name path prefix), block private/loopback IPs, limit redirects, set connect/read timeouts, enforce max size (e.g. 15 MB) while streaming, and verify file type by magic bytes, not just `mime_type` or extension.
5. **Tests first:** every module gets pytest tests. Use synthetic or fully redacted samples only. Never commit real people's documents.
6. **Small PRs per milestone.** Keep the response contract stable (`document_id`, `document_type`, `extraction_status`, `fields[{value,confidence,source_page}]`, `warnings`). Additive changes only.

## 1. Target architecture

```text
app/
  api/            routes (existing)
  core/           config, auth, logging, errors
  db/             SQLAlchemy models, session, alembic/
  services/
    downloader.py       # safe URL fetch -> temp file
    file_inspector.py   # magic bytes, page count, pdf has text layer?
    pipeline.py         # orchestrates all stages
  ocr/
    base.py             # OCREngine interface (async-friendly)
    tesseract_engine.py
    pdf_text.py         # PyMuPDF text-layer extraction
    preprocess.py       # deskew, grayscale, threshold, DPI normalise
  classifiers/    rules_classifier.py
  extractors/     base.py, first_aid.py, ...
  validators/     dates.py, common.py, per-type validators
  schemas/        pydantic request/response + internal dataclasses
tests/
  fixtures/       synthetic samples
  unit/ integration/
```

Pipeline stages:

```text
download -> inspect -> text (PDF layer, else OCR) -> classify -> extract -> validate -> score -> persist -> respond
```

Internal intermediate object: `PageText(page_number, text, source: "pdf_text"|"ocr", mean_ocr_confidence)`.

## 2. Milestones

- **M2:** Safe download + file inspection
- **M3:** Text extraction (PyMuPDF + Tesseract behind OCREngine)
- **M4:** Rules classifier
- **M5:** First Aid extractor
- **M6:** Validation + confidence
- **M7:** Persist real results + Alembic + GET by id
- **M8:** More document types one at a time
- **M9:** Hardening
- **M10:** Node/React integration

## Current implementation status

- M1: done (health, process stub, Postgres)
- M2 + M3: implemented in this repo (see README)
- M4+: not started
