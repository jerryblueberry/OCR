#!/usr/bin/env bash
# Production-like local run of the OCR API (no --reload, loopback only).
#
# - Binds 127.0.0.1 only: never exposed directly. The host app (SAASNDIS backend)
#   calls it server-side with X-API-Key, so it needs no public URL or tunnel.
# - Ensures the pgvector Postgres container (docker compose) is up first.
# - Safe to run from launchd / another script: no TTY, exec's uvicorn so signals work.
#
# Usage:  ./scripts/run-local.sh        (OCR_PORT=8001 by default)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PORT="${OCR_PORT:-8001}"
log() { printf '[ocr %s] %s\n' "$(date +%H:%M:%S)" "$*"; }
fail() { printf '[ocr %s] ERROR: %s\n' "$(date +%H:%M:%S)" "$*" >&2; exit 1; }
port_open() { nc -z 127.0.0.1 "$1" >/dev/null 2>&1; }

[ -f .env ] || fail ".env missing (copy .env.example)"
[ -x .venv/bin/uvicorn ] || fail ".venv missing. Run: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
port_open "$PORT" && fail "Port $PORT already in use"

# Read only the non-secret port from .env (do not source the file).
PG_PORT="$(grep -E '^POSTGRES_HOST_PORT=' .env | head -1 | cut -d= -f2 | tr -d '[:space:]"')"
PG_PORT="${PG_PORT:-5433}"

if ! port_open "$PG_PORT"; then
  command -v docker >/dev/null || fail "Postgres is not on :$PG_PORT and docker is not installed"
  if ! docker info >/dev/null 2>&1; then
    # Prefer OrbStack, then Docker Desktop. Whichever starts first is used.
    runtime_app=""
    for app in OrbStack Docker; do
      if [ -d "/Applications/$app.app" ]; then runtime_app="$app"; break; fi
    done
    [ -n "$runtime_app" ] || fail "No Docker runtime found (install OrbStack or Docker Desktop)"
    log "Starting $runtime_app..."
    open -ga "$runtime_app" || fail "Could not start $runtime_app"
    for _ in $(seq 1 120); do docker info >/dev/null 2>&1 && break; sleep 1; done
    docker info >/dev/null 2>&1 || fail "$runtime_app did not become ready in 120s"
  fi
  log "Starting Postgres (docker compose up -d postgres)"
  docker compose up -d postgres >/dev/null
  for _ in $(seq 1 60); do port_open "$PG_PORT" && break; sleep 1; done
  port_open "$PG_PORT" || fail "Postgres did not open :$PG_PORT"
fi

log "Starting OCR API on 127.0.0.1:$PORT"
exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "$PORT" --log-level info
