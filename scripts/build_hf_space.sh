#!/usr/bin/env bash
# Build a Hugging Face Docker Space bundle from this repo (no secrets, no training data).
#
#   scripts/build_hf_space.sh            # writes ./.hf-space/ (git-ignored)
#
# The bundle is a self-contained folder: Dockerfile + app + models + data + a Space
# README with the front matter HF needs. Push it to your Space repo with git (see
# docs/DEPLOY_HUGGINGFACE.md). Secrets are NOT in the bundle; set them in the Space
# settings (INTERNAL_API_KEY, DATABASE_URL, optional GROQ_API_KEY).
set -euo pipefail
cd "$(dirname "$0")/.."

OUT=".hf-space"
rm -rf "$OUT"
mkdir -p "$OUT"

cp Dockerfile .dockerignore requirements.txt "$OUT/"
cp -R app models data "$OUT/"
# Never ship local env files or caches, even if they appear under the copied dirs.
find "$OUT" -name '__pycache__' -type d -prune -exec rm -rf {} +
find "$OUT" \( -name '.env' -o -name '.env.*' \) ! -name '.env.example' -delete

cat > "$OUT/README.md" <<'MD'
---
title: AecusCare OCR
emoji: 📄
colorFrom: blue
colorTo: gray
sdk: docker
app_port: 8080
pinned: false
---

Document intelligence API (OCR + extraction). Protected by `X-API-Key`.
Endpoints: `GET /api/v1/health`, `POST /api/v1/documents/process`,
`PATCH /api/v1/documents/{id}/fields`. Configure secrets in the Space settings.
MD

# Hard guard: fail the build if anything secret-shaped slipped in.
if find "$OUT" -name '.env' | grep -q .; then
  echo "ERROR: .env found in bundle"; exit 1
fi
if grep -RIlE 'gsk_[A-Za-z0-9]{10,}|sk-[A-Za-z0-9]{20,}' "$OUT" >/dev/null 2>&1; then
  echo "ERROR: API-key-shaped string found in bundle"; exit 1
fi

echo "Bundle ready: $OUT ($(du -sh "$OUT" | cut -f1))"
echo "Files: $(find "$OUT" -type f | wc -l | tr -d ' ')"
