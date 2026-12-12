#!/usr/bin/env bash
# Start the LiteLLM gateway with keys from .env (never printed).
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a
if [[ -z "${ANTHROPIC_API_KEY:-}" ]]; then
  echo "ANTHROPIC_API_KEY is empty. Run: ./scripts/set-secret.sh ANTHROPIC_API_KEY" >&2
  exit 1
fi
exec .venv/bin/litellm --config litellm_config.yaml --host 127.0.0.1 --port "${LITELLM_PORT:-4000}"
