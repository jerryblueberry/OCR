# Optional LLM Runbook (Ollama / Groq)

OCR-first candidate fallback for **any document type** when `use_llm=true` (default allowlist `LLM_ELIGIBLE_DOCUMENT_TYPES=*`). **Disabled by default** (`ENABLE_LOCAL_LLM=false`).  
Not a chatbot — proposes grounded field candidates on `POST /process` after specialised extractors. OCR/specialised values are kept; LLM only gap-fills empties.

## Security

- Put API keys only in `.env` (see `.env.example`). **Never commit keys.**
- If a Groq key was pasted in chat, email, or tickets: **rotate it in the Groq console** and update `.env`.
- When `LOCAL_LLM_PROVIDER=groq`, OCR snippets for eligible types are sent to Groq’s cloud API.

## Fast path (default) — A/B comparison

| Layer | Role |
|-------|------|
| `ENABLE_LOCAL_LLM` in `.env` | Master kill switch / capability (keys configured) |
| `use_llm` in `POST /process` body | Per-request opt-in (**default `false`** = OCR only) |

**Scenario A (fast OCR):** `use_llm: false` — specialised extractors only; no Groq call.  
**Scenario B (OCR + LLM):** `use_llm: true` + `ENABLE_LOCAL_LLM=true` — LLM gap-fills any still-empty fields (all types by default).

```json
{ "file_url": "https://res.cloudinary.com/.../insurance.pdf", "hinted_document_type": "insurance_policy", "use_llm": false, "force": true }
{ "file_url": "https://res.cloudinary.com/.../insurance.pdf", "hinted_document_type": "insurance_policy", "use_llm": true, "force": true }
```

Compare `extras.llm_*`, timings, and field `source` (`groq` vs specialised). Use `force: true` so cache does not mix the two.

## Groq (recommended for testing now)

```env
ENABLE_LOCAL_LLM=true
LLM_ELIGIBLE_DOCUMENT_TYPES=*
LOCAL_LLM_PROVIDER=groq
GROQ_API_KEY=your_rotated_key_here
GROQ_MODEL=openai/gpt-oss-20b
GROQ_MODEL_FALLBACKS=openai/gpt-oss-20b,qwen/qwen3.8-27b,openai/gpt-oss-120b
GROQ_BASE_URL=https://api.groq.com/openai/v1
LOCAL_LLM_TIMEOUT_MS=15000
LOCAL_LLM_MAX_TOKENS=1024
LOCAL_LLM_MAX_INPUT_CHARS=12000
LOCAL_LLM_MAX_CONCURRENCY=1
ENABLE_LLM_RAG=false
LOG_FIELD_VALUES=false
```

To restrict types again (e.g. free-form only): `LLM_ELIGIBLE_DOCUMENT_TYPES=cv,unknown`.

Restart the API after changing env. Provenance on accepted fields: `source=groq`.  
Keep `LOG_FIELD_VALUES=false` outside local debug (PII).

**Note:** Groq free-tier model IDs change. If logs show `LOCAL_LLM_UNAVAILABLE` / `model_not_found`, list models via Groq and update `GROQ_MODEL`. The app also tries `GROQ_MODEL_FALLBACKS` automatically.

**RAG without pgvector:** few-shot examples use JSONB embeddings on stock Postgres. The Compose image can still be `pgvector/pgvector:pg16` for future vector indexes, but RAG no longer requires the extension.

## Ollama sidecar (local)

```bash
docker compose --profile local-llm up -d ollama
docker compose --profile local-llm exec ollama ollama pull qwen2.5:0.5b
```

```env
ENABLE_LOCAL_LLM=true
LOCAL_LLM_PROVIDER=ollama
LOCAL_LLM_MODEL=qwen2.5:0.5b
LOCAL_LLM_BASE_URL=http://127.0.0.1:11434
```

## Few-shot RAG + LangChain (optional)

Uses Postgres **JSONB** embeddings + local hashing embedder (no cloud embed API), scored with in-process cosine similarity. The Compose image may still be `pgvector/pgvector:pg16` for a future vector index, but **runtime retrieval does not require the extension**. Prompts receive **scrubbed** few-shot patterns (IDs/emails/names redacted; field values `<REDACTED>`). LangChain + ChatGroq JSON mode when `ENABLE_LANGCHAIN_GROQ=true` (default for `LOCAL_LLM_PROVIDER=groq`).

1. Postgres up (`docker compose up -d`).
2. Seed fixtures (re-run after embedding/scrub changes):

```bash
python scripts/seed_llm_rag_examples.py
```

3. Enable:

```env
ENABLE_LLM_RAG=true
LLM_RAG_TOP_K=3
LLM_RAG_USE_DB=true
ENABLE_LANGCHAIN_GROQ=true
```

Or per request: `"use_llm": true, "use_llm_rag": true`.

RAG runs **only when** the LLM fallback is invoked — never on every process call.

### Response telemetry (`extras.llm_assist`)

No OCR/PII values — safe for UI:

```json
{
  "requested": true,
  "invoked": true,
  "provider": "groq",
  "stack": "langchain_groq",
  "rag_examples": 2,
  "accepted_fields": ["full_name"],
  "rejected_fields": [],
  "skipped_reason": null
}
```

## Eligibility

Default `LLM_ELIGIBLE_DOCUMENT_TYPES=*` — any type when `use_llm=true`.  
OCR/specialised values are kept; LLM only gap-fills empties.  
Unknown/unseen docs pool RAG across `LLM_RAG_UNSEEN_FALLBACK_TYPES` + classifier candidates.

Continual learning (optional): `ENABLE_LLM_RAG_LEARN_FROM_CORRECTIONS=true` promotes confirmed PATCH fields into the RAG store.

Full ladder (Phases 1–5): [`UNSEEN_LLM_RAG_ROADMAP.md`](UNSEEN_LLM_RAG_ROADMAP.md).  
Fine-tune export: [`LLM_FINETUNE.md`](LLM_FINETUNE.md).

```bash
python scripts/seed_llm_rag_examples.py          # all fixture packs
bash scripts/eval_gate.sh                        # per-type release gate
python scripts/export_finetune_jsonl.py           # Phase 5 dataset
```

```env
ENABLE_LLM_FIELD_REPAIR=true
ENABLE_LLM_RAG_LEARN_FROM_CORRECTIONS=false
```

## Rollback

1. `ENABLE_LOCAL_LLM=false` + restart — immediate rollback.  
2. For Ollama: `docker compose --profile local-llm stop ollama`.

## Failure modes

| Condition | Behaviour |
|-----------|-----------|
| Provider down / bad key | `LOCAL_LLM_UNAVAILABLE` (`info`); OCR continues |
| Timeout | `LOCAL_LLM_TIMEOUT` (`info`); OCR continues |
| Bad JSON | `LOCAL_LLM_INVALID_OUTPUT` (`info`); no field write |
| Ungrounded value | `LOCAL_LLM_UNGROUNDED` (`warn`); candidate rejected |
| Busy | `LOCAL_LLM_BUSY` (`info`); skip LLM |
| Accepted candidate | `LOCAL_LLM_CANDIDATE` (`info`); still grounded/validated |

## Benchmark

```bash
python scripts/benchmark_local_llm.py --baseline-only
```

Keep Wrong@Completed and gov-doc fixtures unchanged with the flag off.
