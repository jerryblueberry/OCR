# Admin Document Intelligence Alignment (OCR ↔ SAASNDIS) Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make OCR on `:8001` reachable with matching API key, and guarantee additive contract behaviour so SAASNDIS admin Extract / Enhance / Submit OCR review works — without breaking worker self-serve fields or inventing Mongo/admin endpoints in OCR.

**Architecture:** Keep the existing `POST /api/v1/documents/process` + `PATCH /api/v1/documents/{id}/fields` surface. Host sends **target worker** identity in the body (`worker_id`, `worker_registered_name` / `worker_display_name`). OCR continues to authenticate only via shared `INTERNAL_API_KEY`. Optional `caller_role` / `caller_user_id` are additive observability only and must never drive name match.

**Tech Stack:** FastAPI, Postgres (`document_extractions`), existing host projection (`target_fields` → camelCase), lean request logs, optional Groq LLM/RAG.

## Global Constraints

- Do **not** break or rename existing request/response fields.
- Do **not** add Mongo WorkerProfile / admin JWT / DocumentIntelligenceReview in OCR.
- Browser never receives `INTERNAL_API_KEY`.
- Name match uses payload `worker_registered_name` / `worker_display_name` only — never `caller_user_id`.
- Host continues to call `/api/v1/documents/process` (no new `/admin/...` route required).
- Changes are **additive** (optional fields, logging, docs, tests, PATCH key aliasing if needed).

---

## Gap analysis (current OCR vs host needs)

| Host need | Current OCR status |
|-----------|-------------------|
| Reachable `http://127.0.0.1:8001` | **Down now** (`curl` → connection failure) → host 503 |
| Shared API key | `.env` has `INTERNAL_API_KEY`; must equal host `OCR_INTERNAL_API_KEY` |
| `POST .../process` with target worker | **Exists** — `ProcessDocumentRequest` + `worker_id` column |
| Name match from payload | **Exists** — `resolved_worker_name()` → compliance |
| `target_fields` → camelCase + `host_field_mode` | **Exists** — `host_response` / projection |
| `extras.fields_internal` | **Exists** |
| `document_id` UUID persisted | **Exists** |
| `extras.llm_assist` when `use_llm` | **Exists** |
| `PATCH .../fields` | **Exists** — merges by key as stored in `fields` |
| Optional `caller_role` / `caller_user_id` | **Missing** — add optional + log only |
| Contract doc “Admin via host proxy” | **Missing** — add section |
| PATCH camelCase when `host_field_mode` | **Mostly OK** if stored `fields` are camelCase; verify + alias snake↔camel if patch key missing |
| Meta warning UX (`TEXT_SOURCE`/`PAGES`) | Noise for admin banner — optional filter/catalog polish (non-blocking) |

---

## Files to touch

| File | Responsibility |
|------|----------------|
| `.env` / run scripts | Boot Postgres + uvicorn `:8001`; key parity note |
| `app/schemas/common.py` | Optional `caller_role`, `caller_user_id` on `ProcessDocumentRequest` |
| `app/api/documents.py` | Log caller metadata; ensure `worker_id` always persisted |
| `app/services/corrections.py` | If needed: resolve camelCase ↔ snake_case patch keys using `extras.fields_internal` / host aliases |
| `app/models/document_extraction.py` | Only if storing caller fields (prefer JSONB `extraction_data` extras first — **no migration** if possible) |
| `docs/contract.md` | “Admin via host proxy” section |
| `docs/FRONTEND_PROCESS_TWO_WAYS.md` | Short admin Extract/Enhance pointer (additive) |
| `tests/unit/...` | Name-match uses registered name; optional caller ignored for match; PATCH camelCase |

---

## Task 1: Unblock host 503 (runtime)

**Goal:** OCR answers on `:8001` with matching key.

- [x] Confirm Docker Postgres up (`docker compose up -d` / existing `5433` mapping from `.env`).
- [x] Confirm `DATABASE_URL` connects.
- [x] Start API: `uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload`.
- [x] Verify `curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8001/api/v1/health` → `200` (or `/docs` → `200`).
- [ ] Diff OCR `INTERNAL_API_KEY` vs SAASNDIS `OCR_INTERNAL_API_KEY` (values must match; do not commit secrets).
- [x] Smoke `POST /api/v1/documents/process` with `X-API-Key` + target `worker_id` / `worker_display_name` → `200` + `document_id`.

**Done when:** Host admin Extract no longer gets network 503 solely because OCR is down.

---

## Task 2: Optional admin caller fields (additive, no break)

**Goal:** Accept observability fields without changing name-match behaviour.

- [x] Add to `ProcessDocumentRequest` (optional, default `None`):
  - `caller_role: str | None` (e.g. `"admin"`)
  - `caller_user_id: str | None` (admin Mongo id)
- [x] In `process_document`, if present: lean-log `caller_role` / short `caller_user_id` hash or truncated id — **never** full URL / field values.
- [x] Stash into `response.extras` or `extraction_data` under non-PII keys (`caller_role`, `caller_user_id`) if easy; **do not** add required DB columns unless necessary.
- [x] Unit test: name match score uses `worker_registered_name`, unchanged when `caller_user_id` differs.

**Done when:** Request with/without caller fields both succeed; worker path unchanged.

---

## Task 3: Harden process contract for admin target worker

**Goal:** Guarantees host review UI already expects.

- [x] Assert `worker_id` from payload is written on `DocumentExtraction.worker_id` (already in API — add regression test).
- [x] Assert `resolved_worker_name()` prefers `worker_display_name` then `worker_registered_name`.
- [x] With `target_fields`, response has `host_field_mode: true` and camelCase `fields`; internals in `extras.fields_internal`.
- [x] Document that missing `worker_display_name` yields `name_match_score: 0` / `NAME_MISMATCH` — host must always send target worker name for admin.

**Done when:** Tests cover target-worker name match + `worker_id` persistence.

---

## Task 4: PATCH camelCase host keys (admin Submit)

**Goal:** Admin Submit with `{ "number": {...}, "expiryDate": {...} }` works after host-mode process.

- [x] Load stored extraction; if `host_field_mode` and patch key missing in `fields` but present in `fields_internal` via alias, map patch key → host field key (or create host key envelope).
- [x] Prefer: patch applies to **response.fields keys as stored** (already camelCase after process). Verify round-trip test:
  1. Process with `target_fields: ["number","expiryDate"]`
  2. PATCH `expiryDate`
  3. Persisted fields keep camelCase + `source: human_correction`
- [x] Keep snake_case PATCH working for non-host-mode workers.

**Done when:** Both camelCase (admin) and snake_case (legacy) PATCH paths pass tests.

---

## Task 5: Docs only (contract + admin note)

- [x] `docs/contract.md`: section **Admin via host proxy** — same endpoints; body carries target worker; optional `caller_*`; no OCR admin auth.
- [x] Link from `FRONTEND_PROCESS_TWO_WAYS.md` to that section (admin Extract = Way 1, Enhance = Way 2 with `force/use_llm`).

**Done when:** Host/OCR agents can follow one pasteable contract without inventing new routes.

---

## Task 6: Acceptance smoke (OCR + note for SAASNDIS)

- [x] Wrong API key → `401`.
- [x] Process Way 1 (`use_llm: false`) → `document_id`, fields with `value`/`confidence`/`source`, compliance block.
- [x] Process Way 2 (`use_llm: true`, `force: true`) → `extras.llm_assist` when LLM enabled.
- [x] PATCH with `reviewer_id` + camelCase fields → `200`.
- [x] Name match: same doc with correct vs wrong `worker_display_name` changes `NAME_MISMATCH` / `compliance.name_matches_worker`.

Then SAASNDIS: admin Extract on a cert should stop returning 503.

---

## Out of scope (explicit)

- Mongo reviews, admin JWT, apply-to-WorkerProfile, eligibility engine.
- New `/admin/documents/process` alias (unnecessary).
- Changing existing field names or removing worker self-serve behaviour.
- Fixing expired-document compliance for old PDFs (correct behaviour).

---

## Implementation order

1. Task 1 (runtime) — unblocks host immediately  
2. Task 3 tests + Task 4 PATCH verify  
3. Task 2 optional caller fields  
4. Task 5 docs  
5. Task 6 smoke  

---

## Risk notes

- **Key mismatch** still looks like auth failure (401), not 503 — teach host ops to distinguish.
- **503** = TCP/connection (OCR down / wrong port / firewall).
- Storing caller only in JSONB avoids migrations and keeps worker schema stable.
