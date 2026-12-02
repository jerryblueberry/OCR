# Unseen documents + LLM / RAG enhancement roadmap

Production approach: **OCR first → specialised/discovery → optional LLM gap-fill → repair → human confirm → learn**.  
Fine-tune (Phase 5) only after RAG + corrections plateau.

---

## Status

| Phase | Status | What |
|-------|--------|------|
| 0–1 RAG unseen | **Done** | Cross-type few-shot for unknown/unseen |
| 2 Learn from reviewers | **Done** | `ENABLE_LLM_RAG_LEARN_FROM_CORRECTIONS` on PATCH |
| 3 Per-type seed + eval gate | **Done** | Seed all fixture packs; `python -m app.eval --per-type-min-exact` |
| 4 Prompt + repair | **Done** | Type hints, evidence strength, `ENABLE_LLM_FIELD_REPAIR` |
| 5 Optional fine-tune | **Scaffold done** | Export JSONL + [`LLM_FINETUNE.md`](LLM_FINETUNE.md) |

Frontend: [`FRONTEND_PROCESS_TWO_WAYS.md`](FRONTEND_PROCESS_TWO_WAYS.md).

---

## Phase 1 — RAG for unseen

```env
ENABLE_LOCAL_LLM=true
ENABLE_LLM_RAG=true
LLM_RAG_USE_DB=true
LLM_ELIGIBLE_DOCUMENT_TYPES=*
```

```bash
python scripts/seed_llm_rag_examples.py
# or subset:
python scripts/seed_llm_rag_examples.py --types cv,insurance_policy,unknown
```

Request: `{ "use_llm": true, "use_llm_rag": true, "force": true }`

---

## Phase 2 — Learn from reviewers

```env
ENABLE_LLM_RAG_LEARN_FROM_CORRECTIONS=true
```

Confirmed `PATCH /documents/{id}/fields` upserts `source=human_correction` RAG rows.

---

## Phase 3 — Per-type eval + seed packs

Fixtures already live under `tests/fixtures/<type>/`. Seed walks **all** packs.

```bash
python scripts/seed_llm_rag_examples.py --max-per-type 12
python -m app.eval --min-field-exact 0.95 --per-type-min-exact 0.90
# or
bash scripts/eval_gate.sh
# subset:
EVAL_TYPES=cv,insurance_policy bash scripts/eval_gate.sh
```

---

## Phase 4 — Prompt / repair

```env
ENABLE_LLM_FIELD_REPAIR=true
```

- Type-aware guidance in `build_candidate_prompt`  
- Reject candidates whose `evidence_quote` does not support the value  
- After grounding, re-ask LLM only for `UNGROUNDED_VALUE` / `DATE_UNPARSEABLE` / `DATE_INVALID` fields  

---

## Phase 5 — Optional fine-tune

```bash
python scripts/export_finetune_jsonl.py -o data/finetune_export.jsonl
```

See [`LLM_FINETUNE.md`](LLM_FINETUNE.md) for LoRA / shadow / cutover.  
`LLM_SHADOW_MODEL` is observability-only until you point `GROQ_MODEL` / `LOCAL_LLM_MODEL` at the candidate.

---

## Consistency rules

1. OCR / specialised values never overwritten (except explicit Phase-4 repair of bad fields).  
2. LLM never sets `compliance` or auto-`completed` for unknown.  
3. Unseen always `needs_review` until human/host confirms.  
4. Kill switch: `ENABLE_LOCAL_LLM=false`.
