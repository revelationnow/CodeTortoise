#!/usr/bin/env bash
# Starts CodeTortoise on the bundled fixture with no model and no `without_ai`: a review is its changes and comments.
set -euo pipefail
DIR=$(mktemp -d)
CMD=${TORTOISE_CMD:-"uv run --project ../backend codetortoise"}
$CMD fixture-demo --dir "$DIR" --port 8792 >/dev/null
exec $CMD serve --config "$DIR/tortoise.yaml"
