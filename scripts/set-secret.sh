#!/usr/bin/env bash
# Save a secret into .env without showing it on screen.
# Usage: scripts/set-secret.sh [VAR_NAME]   (default: POLYAI_API_KEY)
set -euo pipefail

VAR="${1:-POLYAI_API_KEY}"
ENV_FILE="$(cd "$(dirname "$0")/.." && pwd)/.env"

if [[ ! "$VAR" =~ ^[A-Z_][A-Z0-9_]*$ ]]; then
  echo "Invalid variable name: $VAR" >&2
  exit 1
fi

touch "$ENV_FILE"
chmod 600 "$ENV_FILE"

printf 'Paste %s and press Enter (input is hidden): ' "$VAR"
IFS= read -rs VALUE
echo

# Trim surrounding whitespace and quotes that sometimes come with a paste.
VALUE="$(printf '%s' "$VALUE" | sed -e 's/^[[:space:]"'\'']*//' -e 's/[[:space:]"'\'']*$//')"

if [[ -z "$VALUE" ]]; then
  echo "Nothing pasted. .env not changed." >&2
  exit 1
fi

TMP="$(mktemp)"
VAR="$VAR" VALUE="$VALUE" awk '
  BEGIN { var = ENVIRON["VAR"]; val = ENVIRON["VALUE"]; done = 0 }
  index($0, var "=") == 1 { if (!done) { print var "=" val; done = 1 } ; next }
  { print }
  END { if (!done) print var "=" val }
' "$ENV_FILE" > "$TMP"
mv "$TMP" "$ENV_FILE"
chmod 600 "$ENV_FILE"

echo "Saved $VAR to .env (${#VALUE} characters). The key was not printed."
