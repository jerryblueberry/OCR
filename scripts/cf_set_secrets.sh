#!/usr/bin/env bash
# Set the OCR service's Worker secrets on Cloudflare (one deployment, no values on disk).
#
#   npm run secrets
#
# - Values are read silently from your terminal; they are never echoed, logged,
#   written to a file, or passed on a command line.
# - INTERNAL_API_KEY: press Enter to auto-generate a strong key. It is printed
#   ONCE so you can put the same value into the host (SAASNDIS) server env.
# - DATABASE_URL: paste the Neon connection string as-is; it is converted to the
#   asyncpg form this app needs (postgresql+asyncpg://…?ssl=require).
# - GROQ_API_KEY: optional (only needed when ENABLE_LOCAL_LLM=true).
set -euo pipefail
cd "$(dirname "$0")/.."

command -v python3 >/dev/null || { echo "python3 is required"; exit 1; }

echo "Target: $(grep -o '"account_id": *"[^"]*"' wrangler.jsonc | cut -d'"' -f4) (from wrangler.jsonc)"
echo

read -r -s -p "INTERNAL_API_KEY (Enter = generate): " INTERNAL_API_KEY; echo
GENERATED=0
if [[ -z "$INTERNAL_API_KEY" ]]; then
  INTERNAL_API_KEY="$(openssl rand -hex 32)"
  GENERATED=1
fi

read -r -s -p "DATABASE_URL (Neon connection string): " DATABASE_URL; echo
[[ -n "$DATABASE_URL" ]] || { echo "DATABASE_URL is required"; exit 1; }

read -r -s -p "GROQ_API_KEY (optional, Enter to skip): " GROQ_API_KEY; echo

# Neon gives postgresql://…?sslmode=require&channel_binding=require.
# asyncpg wants the +asyncpg driver and ssl=require (no sslmode/channel_binding).
DATABASE_URL="$(printf '%s' "$DATABASE_URL" | python3 -c '
import re, sys
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
u = sys.stdin.read().strip()
u = re.sub(r"^postgres(ql)?(\+\w+)?://", "postgresql+asyncpg://", u)
p = urlsplit(u)
q = [(k, v) for k, v in parse_qsl(p.query) if k not in ("sslmode", "channel_binding")]
if not any(k == "ssl" for k, _ in q):
    q.append(("ssl", "require"))
print(urlunsplit((p.scheme, p.netloc, p.path, urlencode(q), p.fragment)), end="")
')"

# Build the bulk JSON in memory and stream it over stdin (never touches disk/argv).
INTERNAL_API_KEY="$INTERNAL_API_KEY" DATABASE_URL="$DATABASE_URL" GROQ_API_KEY="$GROQ_API_KEY" \
python3 - <<'PY' | npx wrangler secret bulk
import json, os
d = {"INTERNAL_API_KEY": os.environ["INTERNAL_API_KEY"], "DATABASE_URL": os.environ["DATABASE_URL"]}
if os.environ.get("GROQ_API_KEY"):
    d["GROQ_API_KEY"] = os.environ["GROQ_API_KEY"]
print(json.dumps(d))
PY

echo
echo "Secrets uploaded: INTERNAL_API_KEY, DATABASE_URL$([[ -n "$GROQ_API_KEY" ]] && echo ', GROQ_API_KEY')"
if [[ "$GENERATED" == "1" ]]; then
  echo
  echo "Generated INTERNAL_API_KEY (shown once — set it in the host server env as the OCR API key):"
  echo "  $INTERNAL_API_KEY"
fi
