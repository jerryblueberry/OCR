# Running OCR locally (demo / pre-production)

Use this when the OCR service runs on a developer Mac and a host app (SAASNDIS) reaches it on the same machine.

## Start

```bash
./scripts/run-local.sh
```

What it does:

1. Checks `.env` and `.venv`.
2. If Postgres (pgvector) is not listening on `POSTGRES_HOST_PORT` (default `5433`), starts a Docker runtime (OrbStack if installed, otherwise Docker Desktop) and runs `docker compose up -d postgres`.
3. `exec`s `uvicorn app.main:app --host 127.0.0.1 --port 8001` (no `--reload`).

Health check: `curl -s http://127.0.0.1:8001/api/v1/health`

## Network posture (best practice)

- **Loopback only.** The service binds `127.0.0.1`; it is never given its own public tunnel or port-forward.
- **Host app is the only client.** The SAASNDIS backend proxies to OCR server-side and sends `X-API-Key` (`INTERNAL_API_KEY` here must equal `OCR_INTERNAL_API_KEY` there). Browsers never call OCR directly.
- **Keep secrets in `.env`** (gitignored). Do not source it into shells or paste values into logs/chats.
- **Dev vs demo:** use `uvicorn ... --reload` only while editing code. For demos run `run-local.sh` (stable, lower CPU, no file-watcher restarts).

## Sharing a demo

The SAASNDIS demo command (`scripts/demo.sh up|down|restart` in that repo, or `ndis-demo up`) starts OCR through this script when port 8001 is closed, reuses it when already running, and stops it again on `down` only if it started it. It exposes only the web app through a Cloudflare tunnel behind nginx; OCR stays on loopback. Nothing else is needed in this repo.

Docker must be running for Postgres. The container is `restart: unless-stopped`, so it returns when your Docker runtime starts (enable the runtime's start-at-login setting if you want that after a reboot).

### Where the OCR data lives

The existing pgvector data is in the Docker volume `ocr_aecuscare_pg_data`, created by **Docker Desktop**. OrbStack has its own separate volume store, so switching runtimes starts an empty database unless the data is copied over. Before moving it, back it up (for example `pg_dump` on port `5433`) and check the result. Don't delete the Docker Desktop volume until the copy is verified.

## Moving to a real host later

`railway.json` / `Dockerfile` already target Railway. When switching off the Mac: deploy OCR privately (no public ingress, or ingress restricted to the host app), set a non-default `INTERNAL_API_KEY` (the app refuses weak keys in production), and point the host app's `OCR_SERVER_URL` at it.
