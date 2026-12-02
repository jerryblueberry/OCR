# Deploy to Cloudflare (Workers + Containers)

The OCR API (FastAPI + Tesseract + OpenCV + PyMuPDF + RapidOCR) cannot run in the
plain Workers runtime, so it ships as a **container** controlled by a thin
**Worker**. Postgres stays external (Neon); Cloudflare does not host Postgres.

```
Host (SAASNDIS server) ──HTTPS + X-API-Key──▶ Worker (src/index.ts)
                                                 │  Durable Object boots/sleeps
                                                 ▼
                                    Container (Dockerfile, FastAPI :8080) ──▶ Neon Postgres
                                                 └──▶ Cloudinary (file_url), Groq (optional)
```

The host contract is unchanged: `POST /api/v1/documents/process`,
`PATCH /api/v1/documents/{id}/fields`, `X-API-Key` header. Only the base URL changes.

## One-time prerequisites

1. **Workers Paid plan ($5/month)** on the target account — Containers is not available on Free.
   Dashboard → Workers & Pages → Plans.
2. **Docker Desktop running** (Wrangler builds the `linux/amd64` image locally; first build is slow on Apple Silicon).
3. **Neon database** (https://neon.tech): create a project, copy the connection string
   (use the **direct** host, not the `-pooler` one — asyncpg + PgBouncer transaction mode don't mix).
4. `npm install` (installs the pinned Wrangler) and `npx wrangler whoami` shows the intended account.
   The account ID is pinned in `wrangler.jsonc` (`account_id`).

## Deploy

```bash
npm install
npm run deploy          # builds image, pushes it, uploads the Worker
npm run secrets         # prompts silently for secrets; nothing is echoed or written to disk
```

`npm run secrets` sets (Worker secrets, never committed):

| Secret | Required | Notes |
| --- | --- | --- |
| `INTERNAL_API_KEY` | yes | Press Enter to generate. Shown **once**; put the same value in the host server env. |
| `DATABASE_URL` | yes | Paste the Neon string as-is; it is converted to `postgresql+asyncpg://…?ssl=require`. |
| `GROQ_API_KEY` | no | Only with `ENABLE_LOCAL_LLM=true`. |

Until both required secrets exist the Worker answers `500 service_misconfigured` and
**does not start the container** (it never falls back to the app's dev API key).

First deploy: wait a few minutes for Cloudflare to provision the container, then:

```bash
curl https://aecuscare-ocr.aecuscare.workers.dev/edge/health          # edge only, free, never wakes the container
curl https://aecuscare-ocr.aecuscare.workers.dev/api/v1/health        # wakes the container (cold start ~10–60 s)
```

## Configuration (non-secret)

Edit `vars` in `wrangler.jsonc`, then `npm run deploy`. Only the keys listed in
`PASSTHROUGH_VARS` (`src/index.ts`) reach the container; everything else keeps the app default
(`app/core/config.py`). To expose another setting: add it to `vars` **and** `PASSTHROUGH_VARS`.

| Var | Default here | Purpose |
| --- | --- | --- |
| `APP_ENV` | `production` | Enforces privacy guards (field values never logged). |
| `ALLOWED_FILE_HOSTS` | `res.cloudinary.com` | SSRF allow-list for `file_url`. Add your real hosts. |
| `ENABLE_LOCAL_LLM` | `false` | Turn on Groq gap-fill (also needs `GROQ_API_KEY` and `use_llm: true` per request). |
| `ENABLE_LLM_RAG` | `false` | Few-shot RAG (needs reseeding, see `docs/LOCAL_LLM_RUNBOOK.md`). |
| `MAX_FILE_SIZE_MB` | `15` | Upload/download cap. |

## Day-2

```bash
npm run logs                       # live Worker logs
npx wrangler containers list       # container status
npx wrangler secret list           # names only
```

Rotate a secret: `npm run secrets` again (re-enter all values), or
`npx wrangler secret put NAME` for one. Roll back code: Cloudflare dashboard → Worker → Deployments.

## Cost and scaling notes

- The container sleeps after 10 min idle (`IDLE_TIMEOUT_MS`) and is billed only while running
  (`standard-2` = 1 vCPU / 6 GiB). The Worker `/edge/health` route is for uptime probes.
- One shared instance (`INSTANCE_NAME`) serves all traffic — fine for testing. For production
  load, shard by name (e.g. hash of `worker_id`) and set `max_instances` in `wrangler.jsonc`.
- Container disk is **ephemeral**. Durable data is in Postgres. `data/corrections.jsonl` writes are
  lost on restart; rely on the DB/PATCH flow for corrections.
- The Worker/container pair is the whole service; no extra Cloudflare products are required.
