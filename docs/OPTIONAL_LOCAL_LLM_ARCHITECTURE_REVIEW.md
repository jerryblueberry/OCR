# Optional Local LLM — Architecture Review

**Pipeline:** `0.20.1`  
**Status:** Phase 1 audit complete. Phases 2–5 scaffolding landed with `ENABLE_LOCAL_LLM=false` by default (see `docs/LOCAL_LLM_RUNBOOK.md`).  
**Date:** 2026-11-11  

**Goal:** Decide whether a small local LLM can improve coverage on free-form documents **without** replacing specialised extractors, LightGBM ranking, grounding, validators, or the compliance engine.

---

## 1. Current pipeline architecture

End-to-end path (as implemented):

```text
POST /process  (app/api/documents.py → process_document)
      │
      ▼
Download + inspect  (app/services/downloader.py, file_inspector)
      │
      ▼
Text / OCR pages  (app/services/pipeline.py → run_text_pipeline)
  • PDF text layer (app/ocr/pdf_text.py)
  • Tesseract / RapidOCR (app/ocr/factory.py, tesseract_engine, rapidocr_engine)
  • Preprocess / photo quality (app/ocr/preprocess.py, photo_quality.py)
  • Optional band recovery (app/recovery/engine.py)
      │
      ▼
Segment + classify  (document_segments, rules_classifier.classify_document)
      │
      ▼
Extract  (document_processor → extract_for_type | run_model)
      │
      ▼
app/platform/runtime.py → extract_with_spec
  1. Specialised extractor (app/extractors/dispatch.py SPECIALIZED)
  2. Generic / label-anchored / candidate ranking (generic.py, label_anchored.py, candidate_ranker.py)
  3. Discovery merge (discovery.py)
  4. Local gap-fill for missing required (local_gapfill.py) — ENABLE_LOCAL_GAPFILL
  5. Global grounding (grounding.py) — ENABLE_GLOBAL_GROUNDING
  6. Field patterns + run_validators (validators/common.py)
  7. decide_status → completed | needs_review | failed
      │
      ▼
Optional MRZ gap-fill in processor
      │
      ▼
Compliance  (app/compliance/engine.py → build_compliance)
      │
      ▼
Host projection + user-facing issues → persist EXTRACTED / NEEDS_REVIEW / FAILED
```

**Internal L4 / L6 (docs):**

| Layer | Meaning in this repo | Code |
|-------|----------------------|------|
| L4 Rank | Choose best OCR-span candidate; never invent | `app/extractors/candidate_ranker.py`, used from `label_anchored.best_candidate` |
| L6 Learn | Fixtures, corrections JSONL, ranker retrain | `app/eval/*`, `scripts/train_candidate_ranker.py`, `data/corrections.jsonl` |

There is **no** LLM in the default path today. Local gap-fill is deterministic (labels / layout / MRZ) and already marks `source: local_gapfill`.

---

## 2. Existing extraction interfaces

### Fields

[`app/schemas/common.py`](../app/schemas/common.py):

- `ExtractedField`: `value`, `raw_text`, `confidence`, `source_page`, `derived`, `bbox`, `source`
- `FieldSource`: `ocr` | `pdf_text` | `discovery` | `recovery` | `derived` | `human_correction` | `local_gapfill` | `local_llm`
- `local_llm` — candidates only; still subject to grounding (never added to grounding skip list)

### Warnings and status

- `WarningItem`: `code`, `message`, `field`, optional `severity` / `user_message`
- `extraction_status`: `completed` | `needs_review` | `failed` (via `decide_status`)
- Blocking codes that force review include `FIELD_MISSING`, `UNGROUNDED_VALUE`, `FIELD_INVALID`, `EXPIRED`, `NAME_MISMATCH`, photo gates, etc.
- Compliance `overall`: `pass` | `review` | `fail` — **orthogonal** to extraction status

### Shared runtime entry

`extract_with_spec(spec, text, source_page, layout, …)` returns `(fields, warnings, status, extras)`.

Both `extract_for_type` and configurable `run_model` share this path — the safest place to attach an optional fallback.

### Existing “fill missing required” pattern

`ENABLE_LOCAL_GAPFILL` + `apply_local_gapfill` already gates on unresolved required fields. An LLM fallback should mirror that gate, not invent a parallel status machine.

---

## 3. Existing document types

Registry YAMLs under [`app/registry/`](../app/registry/) (aliases file excluded):

| Type | Specialised extractor | LLM eligibility (initial) |
|------|----------------------|---------------------------|
| `wwcc` | Yes | **Excluded** |
| `ndis_worker_screening` | Yes | **Excluded** |
| `ndis_orientation_certificate` | Yes | **Excluded** |
| `police_check` | Yes | **Excluded** |
| `statutory_declaration` | Yes | **Excluded** |
| `drivers_licence` | Yes | **Excluded** |
| `vaccination` | Yes | **Excluded** |
| `vevo` / `visa_grant` | Yes | **Excluded** |
| `vehicle_registration` | Yes | **Excluded** |
| `first_aid_certificate` | Yes (layout-aware) | **Excluded** |
| `insurance_policy` / `liability_insurance` | Yes | **Excluded** |
| `training_certificate` | Yes | **Excluded** |
| `cv` | Yes (`extract_cv_fields`) | **Eligible** |
| `unknown` | Discovery only → always `needs_review` | **Eligible** |
| `passport` | Generic + MRZ | Excluded for v1 |
| `qualification_certificate` | Generic + enrich | Excluded for v1 (revisit after benchmarks) |

Government / health / clearance documents must keep specialised + compliance paths. Do not enable LLM for them without a separate design review.

---

## 4. Current weak document categories

Evidence from architecture docs and code behaviour:

| Category | Why weak today | LLM relevance |
|----------|----------------|---------------|
| **CV** | Free-form layouts; specialised extractor is conservative; generic merge has CV-specific guards (`_cv_gap_fill_ok`) | Highest — messy OCR + variable section headers |
| **unknown** | No specialised path; discovery essentials only; status forced to `needs_review` | Medium — schema-constrained candidates for review UI only |
| **passport / qualification** | No full specialised extractor | Out of scope for v1; strengthen deterministic extractors first |
| **Weak OCR / photo** | RapidOCR escalate + photo quality → `needs_review` | LLM must not invent text that OCR never saw |

**Gap statement:** Deterministic gap-fill helps structured labels/MRZ. It does **not** reliably map free-form CV sections (skills lists, employment blobs) when labels are non-standard. That is the only gap worth testing with a local LLM — **after** specialised + gapfill fail, and only with mandatory grounding.

---

## 5. Existing validation and grounding mechanisms

### Grounding ([`app/extractors/grounding.py`](../app/extractors/grounding.py))

- `is_grounded(value, flat_lower)` — compact alnum match, token majority, jurisdiction/status aliases
- `apply_global_grounding` — nulls ungrounded values (except `derived` / `human_correction`); emits `UNGROUNDED_VALUE`
- LLM values must **not** skip this. Prefer `source=local_llm` and still run global grounding (do not add `local_llm` to `_SKIP_SOURCES`)

### Gap-fill grounding

Local gap-fill already requires candidates to appear in OCR text before accept.

### Validators

- YAML `pattern` → `FIELD_INVALID` (`_apply_field_patterns`)
- `run_validators` — dates, expiry, DOB, unit codes, required / low confidence
- Declarative model validation in `run_model`

### Compliance ([`app/compliance/engine.py`](../app/compliance/engine.py))

- Runs **after** extraction in `document_processor`
- Aged-care profile rules (police window, NDIS, disclosable → review, etc.)
- LLM must never set compliance outcomes

### Eval gates ([`app/eval/metrics.py`](../app/eval/metrics.py), config)

- `EVAL_MAX_WRONG_COMPLETED` (default 0.01)
- `EVAL_MIN_HIGH_CONF_ACCURACY`
- Real-world: `python -m app.eval --manifest …`
- Synthetic fixtures under `tests/fixtures/<type>/`

---

## 6. Recommended LLM integration point

**Primary hook:** inside `extract_with_spec` in [`app/platform/runtime.py`](../app/platform/runtime.py), **after** `apply_local_gapfill` and **before** (or immediately feeding into) `apply_global_grounding`, patterns, validators, and `decide_status`.

```text
specialised → generic/ranker → discovery → local_gapfill
    → [OPTIONAL local LLM: missing required/eligible fields only]
    → global_grounding
    → patterns + validators + decide_status
    → (processor) compliance
```

**Eligibility gate (all must pass):**

1. `ENABLE_LOCAL_LLM=true`
2. `document_type` in allowlist (`cv`, `unknown` initially)
3. At least one allowed field still unresolved (prefer required; for CV may include high-value optional fields such as `skills` if product later opts in — v1: **required + empty allowlisted keys only as configured**)
4. Provider reachable within timeout

**On failure / timeout / bad JSON:** log non-PII warning (`LOCAL_LLM_UNAVAILABLE` / `LOCAL_LLM_TIMEOUT`), leave fields unchanged, continue — job must not fail solely because the LLM is down.

**Why not earlier:** would bypass specialised extractors and L4 ranking.  
**Why not after compliance:** too late to affect extraction status safely; compliance must remain authoritative on the final field set.

**Candidate contract:** LLM returns proposed `{field, value, evidence_quote}` only. Runtime maps into `ExtractedField(source="local_llm", raw_text=evidence_quote, confidence=conservative)`. Model confidence scores are ignored as correctness proof.

---

## 7. Potential regression risks

| Risk | Mitigation |
|------|------------|
| Wrong@Completed rises if hallucinated values pass grounding loosely | Strict grounding; conservative confidence; prefer `needs_review` on doubt; keep `EVAL_MAX_WRONG_COMPLETED` gate |
| Gov/clearance docs polluted by LLM | Hard eligibility denylist; never call provider for excluded types |
| Compliance “pass” on invented clearance | LLM never writes compliance; engine unchanged |
| Disabled flag still changes behaviour | Default `ENABLE_LOCAL_LLM=false`; zero calls when false; regression suite compares baseline |
| Timeout kills OCR job | Catch timeout/errors; soft-continue |
| PII in logs / external APIs | Local-only provider; never log full OCR/prompts; `LOG_FIELD_VALUES` remains false in prod |
| Compose/network exposure | Ollama on internal network / localhost bind; Compose `profiles: [local-llm]` |
| Duplicate field schema definitions | Reuse registry YAML field keys only |
| Concurrent CPU starvation | `LOCAL_LLM_MAX_CONCURRENCY=1` initially |

---

## 8. Resource requirements

| Item | Guidance |
|------|----------|
| Inference | Ollama sidecar or llama.cpp; **CPU-only** first |
| Models to benchmark | Qwen2.5-0.5B-Instruct (primary), Qwen2.5-1.5B-Instruct (secondary), GGUF Q4 |
| Suggested host | Start 4 vCPU / 8 GB RAM; measure peak RSS with OCR + Postgres co-resident |
| Compose today | Only `postgres` + `adminer` in [`docker-compose.yml`](../docker-compose.yml) — API/OCR run outside Compose; LLM must be **optional** profile |
| App image | Do **not** bake model weights into the OCR app image for v1 |
| Concurrency | Start at 1; raise only after hardware benchmarks |

Rough Q4 expectations (order-of-magnitude, verify on target VPS): 0.5B ~0.5–1.5 GB RSS; 1.5B ~1.5–3+ GB — plus Tesseract/RapidOCR/Python heap.

---

## 9. Implementation recommendations (Phases 2–5)

### Phase 2 — Offline experiment (no app wiring required)

1. Run Ollama or llama.cpp on a workstation/lab host (not in the production OCR container).
2. Pull `qwen2.5:0.5b` and `qwen2.5:1.5b` (or equivalent GGUF Q4).
3. Feed **existing OCR text** from CV / unknown fixtures and any verified real-world holdout OCR store.
4. Score: field exact match, grounding pass rate, false extraction / hallucination rate, latency P50/P95, peak RAM, CPU.
5. Deliverable: `docs/LOCAL_LLM_BENCHMARK_REPORT.md`.
6. **Go/no-go:** measurable coverage gain on eligible types **and** no Wrong@Completed risk vs baseline on holdout.

### Phase 3 — Isolated integration (flag default off)

- Config keys: `ENABLE_LOCAL_LLM`, `LOCAL_LLM_PROVIDER`, `LOCAL_LLM_MODEL`, `LOCAL_LLM_BASE_URL`, `LOCAL_LLM_TIMEOUT_MS`, `LOCAL_LLM_MAX_TOKENS`, `LOCAL_LLM_MAX_INPUT_CHARS`, `LOCAL_LLM_MAX_CONCURRENCY`
- Package: `app/llm/` — `base` Protocol, `providers/ollama.py`, prompts, candidate schema, `fallback_service.py`
- Wire single call site in `extract_with_spec`; extend `FieldSource` with `local_llm`
- Unit tests: flag off ≡ no provider call; ungrounded candidate rejected; excluded types never invoke

### Phase 4 — Evaluation

- Baseline A (flag off) vs B (0.5B) vs C (1.5B) on identical holdout
- Mandatory: Wrong@Completed not regress; gov fixtures unchanged; disabled == baseline

### Phase 5 — Deployment

- Optional `ollama` service with `profiles: [local-llm]`, named volume, no public publish of 11434 (or bind `127.0.0.1` only if host-run)
- Resource limits + non-blocking health
- Runbook: enable profile + flag; rollback = flag false / omit profile

### Acceptance checklist (program-level)

- [ ] Existing pipeline functional with flag off  
- [ ] LLM disabled by default  
- [ ] Only eligible categories invoke LLM  
- [ ] Gov/compliance docs keep specialised path  
- [ ] Every LLM candidate grounded or rejected  
- [ ] Validators + compliance remain authoritative  
- [ ] LLM cannot set `extraction_status=completed` by itself  
- [ ] Timeout / unavailable = soft continue  
- [ ] No external LLM APIs; no PII in inference logs  
- [ ] Wrong@Completed gate held  

---

## Verdict

**There is a plausible gap** for **CV** (and secondarily **unknown**) after deterministic specialised + local gap-fill. There is **no** justification to put a local LLM on NDIS / WWCC / police / licences / vaccination / other structured IDs.

Proceed to offline benchmarks (Phase 2), then a **feature-flagged** candidate fallback behind grounding — only if benchmarks show coverage gain without Wrong@Completed regression. Prefer not introducing LLM “for its own sake” if Phase 2 is flat or negative.
