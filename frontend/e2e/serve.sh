#!/usr/bin/env bash
# Starts CodeTortoise on the bundled fixture for end-to-end tests.
set -euo pipefail
DIR=$(mktemp -d)
CMD=${TORTOISE_CMD:-"uv run --project ../backend codetortoise"}
$CMD fixture-demo --dir "$DIR" --port 8799 >/dev/null
sed -i 's/^  workers: 1$/  workers: 1\n  without_ai: full/' "$DIR/tortoise.yaml"     # no model here: the analysis all the same
grep -q 'without_ai: full' "$DIR/tortoise.yaml"
exec $CMD serve --config "$DIR/tortoise.yaml"
