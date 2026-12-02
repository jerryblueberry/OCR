# Deploy to Hugging Face Spaces (free trial)

Free Docker Space: 2 vCPU, 16 GB RAM, no card required. It pauses after a period of
inactivity and its disk is not persistent. Durable data lives in Postgres (Neon).

Use this for trials with **synthetic documents only**. A free third-party host
receives everything you send it, including identity documents.

## 1. Create the database (Neon, free)

1. Create a project at https://neon.tech and copy the connection string.
2. Make the URL asyncpg-compatible, then keep it for step 3:
   `postgresql+asyncpg://USER:PASSWORD@HOST/DB?ssl=require`
   (replace `postgresql://` with `postgresql+asyncpg://`, and replace `sslmode=require`
   with `ssl=require`. Use the direct host, not the `-pooler` one.)

## 2. Create the Space (you, in the browser)

1. https://huggingface.co/new-space
2. Owner `SajanKoi46`, name `aecuscare-ocr`, **SDK: Docker**, hardware **CPU basic (free)**,
   visibility **Private**.

## 3. Set secrets (Space → Settings → Variables and secrets)

| Name | Type | Value |
| --- | --- | --- |
| `INTERNAL_API_KEY` | Secret | a long random string (`openssl rand -hex 32`). The host server uses the same value. |
| `DATABASE_URL` | Secret | the asyncpg URL from step 1 |
| `APP_ENV` | Variable | `production` |
| `GROQ_API_KEY` | Secret | optional, only if `ENABLE_LOCAL_LLM=true` |

## 4. Push the code

```bash
scripts/build_hf_space.sh                     # builds ./.hf-space (no secrets, no training data)
cd .hf-space
git init -b main
git remote add origin https://huggingface.co/spaces/SajanKoi46/aecuscare-ocr
git add -A && git commit -m "Deploy OCR API"
git push -u origin main                       # first push asks for your HF token (write access)
```

Use a Hugging Face token with **write** access (https://huggingface.co/settings/tokens) as the
password. Hugging Face builds the Dockerfile and starts the Space.

## 5. Check it

```bash
curl https://SajanKoi46-aecuscare-ocr.hf.space/api/v1/health
```

The first build takes several minutes (apt, pip, models). A request without `X-API-Key`
should return `401`.

## Updating

Re-run `scripts/build_hf_space.sh`, then copy changes into `.hf-space` and push, or re-run the
script after `rm -rf .hf-space/.git` and push again.
