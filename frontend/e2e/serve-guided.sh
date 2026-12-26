#!/usr/bin/env bash
# Starts a CodeTortoise whose reviews are followed by a guided read (spec 2026-12-24-guided-read), written by the fake model of
# fake_llm.py. No animated scenes: the page doesn't show them yet. Its Swarm is the same script's.
set -euo pipefail
DIR=$(mktemp -d)
CMD=${TORTOISE_CMD:-"uv run --project ../backend codetortoise"}
$CMD fixture-demo --dir "$DIR" --port 8791 >/dev/null
cat >> "$DIR/tortoise.yaml" <<YAML
llm:
  base_url: http://127.0.0.1:8797/v1
  model: fake
  upfront_flows: 0
  upfront_stories: 0
  upfront_findings: 0
  budget:
    scenes_per_review: 0
swarm:
  url: http://127.0.0.1:8797
YAML
export TORTOISE_LLM_KEY=fake
exec $CMD serve --config "$DIR/tortoise.yaml"
