#!/usr/bin/env bash
# Starts a CodeTortoise whose guided reads get animated scenes, and whose creator can have them drawn again (spec
# 2026-12-27-issue-then-solution §5): the fake model of fake_llm.py is the strong model too.
set -euo pipefail
DIR=${SCENES_DIR:-$(mktemp -d)} PORT=${SCENES_PORT:-8790}          # a test whose code changes has a server of its own
CMD=${TORTOISE_CMD:-"uv run --project ../backend codetortoise"}
$CMD fixture-demo --dir "$DIR" --port "$PORT" >/dev/null
cat >> "$DIR/tortoise.yaml" <<YAML
llm:
  base_url: http://127.0.0.1:8797/v1
  model: fake
  upfront_flows: 0
  upfront_stories: 0
  upfront_findings: 0
  budget:
    scenes_per_review: 48
  strong:
    base_url: http://127.0.0.1:8797/v1
    model: fake-strong
YAML
export TORTOISE_LLM_KEY=fake TORTOISE_STRONG_KEY=fake
exec $CMD serve --config "$DIR/tortoise.yaml"
