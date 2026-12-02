#!/usr/bin/env bash
# Phase 3 release gate: overall + per-type field exact on synthetic fixtures.
set -euo pipefail
cd "$(dirname "$0")/.."
# shellcheck disable=SC1091
source .venv/bin/activate

MIN_OVERALL="${MIN_FIELD_EXACT:-0.95}"
MIN_PER_TYPE="${PER_TYPE_MIN_EXACT:-0.90}"
TYPES="${EVAL_TYPES:-}"

ARGS=(--min-field-exact "$MIN_OVERALL" --per-type-min-exact "$MIN_PER_TYPE")
if [[ -n "$TYPES" ]]; then
  ARGS+=(--types "$TYPES")
fi

echo "eval_gate overall>=${MIN_OVERALL} per_type>=${MIN_PER_TYPE} types=${TYPES:-all}"
python -m app.eval "${ARGS[@]}"
