# Local LLM Benchmark Report

**Pipeline:** `0.20.1`  
**Date:** 2026-11-11  
**Scope:** CV synthetic fixtures (`tests/fixtures/cv/`)  
**Harness:** `scripts/benchmark_local_llm.py`

## Environment

| Item | Value |
|------|--------|
| Host | Developer workstation (audit machine) |
| Ollama | **Not installed** — live Qwen runs deferred |
| OCR app | Existing Python pipeline, `ENABLE_LOCAL_LLM=false` by default |
| Models planned | `qwen2.5:0.5b` (Experiment B), `qwen2.5:1.5b` (Experiment C) |

Live inference was **not** executed in this pass because Ollama/llama.cpp is absent on the audit host. The harness and baseline metrics are recorded so Experiments B/C can be filled in without changing methodology.

## Method

1. **Baseline A:** `ENABLE_LOCAL_LLM=false` — current specialised CV extractor + gapfill + grounding.  
2. **Experiment B/C:** same fixtures with flag on and Ollama model `qwen2.5:0.5b` / `qwen2.5:1.5b`.  
3. Metrics from `app.eval.metrics`: field exact match, Wrong@Completed, needs_review / completed counts, latency P50/P95.  
4. Real vs synthetic remain separate scoreboards when a real-world manifest is available (`python -m app.eval --manifest …`).

```bash
# Baseline only (no model download)
python scripts/benchmark_local_llm.py --baseline-only

# After: docker compose --profile local-llm up -d ollama
#        docker compose --profile local-llm exec ollama ollama pull qwen2.5:0.5b
ENABLE_LOCAL_LLM=true python scripts/benchmark_local_llm.py \
  --base-url http://127.0.0.1:11434 \
  --models qwen2.5:0.5b qwen2.5:1.5b
```

## Baseline A results (this pass)

Command: `python scripts/benchmark_local_llm.py --baseline-only`  
Fixtures: 14 CV samples under `tests/fixtures/cv/`.

| Metric | Baseline A |
|--------|------------|
| Field exact match | **1.0** |
| Wrong@Completed | **0.0** |
| Needs review / completed | 0 / 14 |
| Latency P50 / P95 | 3.3 ms / 233.2 ms |
| Peak RAM / CPU (LLM) | N/A (LLM off) |
| Experiment B (0.5B) | Deferred — Ollama not installed on audit host |
| Experiment C (1.5B) | Deferred — Ollama not installed on audit host |

**Grounding / hallucination (B/C):** not measured until Ollama is available. Unit tests cover rejection of ungrounded LLM values (`tests/unit/test_local_llm_fallback.py`).

## Go / no-go criteria

Proceed to rely on LLM in any environment only if:

1. Wrong@Completed does not regress vs Baseline A on the same holdout.  
2. Field exact match on CV improves **or** needs_review decreases without increasing wrong-completed.  
3. Gov-document fixture suite remains unchanged with flag on (eligibility denylist).  
4. Flag-off path matches Baseline A bit-for-bit on status and field sources (no `local_llm`).

**Current decision:** **Conditional go for isolated integration (Phase 3)** with flag **default off**. **No production enable** until Experiments B/C are measured on a lab host with Ollama and this report’s tables are updated.

## Hardware notes (for later)

| Config | Purpose |
|--------|---------|
| 2 vCPU / 4 GB | Feasibility floor for 0.5B Q4 only |
| 4 vCPU / 8 GB | Recommended starting point |
| 4–6 vCPU / 16 GB | Headroom for 1.5B + OCR co-resident |

Measure model load, cold/warm latency, peak RSS, and safe concurrency (`LOCAL_LLM_MAX_CONCURRENCY`) on the target VPS — do not infer readiness from GGUF file size alone.

## Privacy

- No OCR text or field values are written by the harness summary JSON.  
- Inference must remain on localhost / private Compose network.  
- No Hugging Face hosted inference; no cloud LLM APIs.
