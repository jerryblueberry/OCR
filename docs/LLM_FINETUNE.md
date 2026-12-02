# Phase 5 — Optional LLM fine-tune (after RAG plateaus)

Fine-tune is **optional**. Prefer Phases 1–4 (RAG + corrections + prompt/repair) first.
When a stable layout family still fails after seeded RAG and human confirms, export scrubbed instruct JSONL and train offline.

## 1) Export training data

```bash
python scripts/export_finetune_jsonl.py -o data/finetune_export.jsonl
python scripts/export_finetune_jsonl.py --types insurance_policy,cv --include-corrections
```

Each line is ChatML-style `messages` (system/user/assistant) with scrubbed emails/phones/long IDs.
**Review the file** before any upload — scrubbing is best-effort, not a guarantee.

## 2) Train (example: Ollama / local LoRA)

Exact commands depend on your trainer. Conceptual flow:

1. Convert `data/finetune_export.jsonl` to the trainer’s format if needed.  
2. LoRA-tune a small instruct model on **private** hardware.  
3. Serve via Ollama: set `LOCAL_LLM_PROVIDER=ollama` + `LOCAL_LLM_MODEL=<your-tag>`.

Do **not** fine-tune by pasting worker PII into public cloud trainers without a DPA and scrubbing review.

## 3) Shadow before cutover

```env
# Observability only — does not swap the live model by itself
LLM_SHADOW_MODEL=your-finetuned-tag
```

Live traffic still uses `GROQ_MODEL` / `LOCAL_LLM_MODEL`. Compare eval:

```bash
# Baseline (current)
python -m app.eval --types insurance_policy,cv --json --report /tmp/base.json

# Point LOCAL_LLM_MODEL / GROQ_MODEL at the candidate, restart, re-run
python -m app.eval --types insurance_policy,cv --json --report /tmp/candidate.json
```

A/B on `/process` with `force: true` + `use_llm: true` on the same `file_url`.

## 4) Cutover rules

1. Keep `ENABLE_GLOBAL_GROUNDING=true` and validators — fine-tune never bypasses them.  
2. Keep RAG enabled; fine-tune is an accelerator.  
3. Kill switch remains `ENABLE_LOCAL_LLM=false`.  
4. Roll back by restoring `GROQ_MODEL` / `LOCAL_LLM_MODEL`.

## Related

- Ladder: [`UNSEEN_LLM_RAG_ROADMAP.md`](UNSEEN_LLM_RAG_ROADMAP.md)  
- Ops: [`LOCAL_LLM_RUNBOOK.md`](LOCAL_LLM_RUNBOOK.md)
