#!/usr/bin/env bash
# Lint, type-check and test every Python package, each with its own settings. CI runs this too.
# First time: uv sync --all-packages && uv run playwright install chromium
set -euo pipefail
cd "$(dirname "$0")/.."
for project in packages/*/pyproject.toml; do
  echo "=== $(basename "$(dirname "$project")")"
  (
    cd "$(dirname "$project")"
    uv run ruff check .
    uv run ruff format --check .
    uv run mypy src
    uv run pytest -q -m "not live and not corpus" --cov --cov-fail-under=80
  )
done
