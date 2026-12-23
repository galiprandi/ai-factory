#!/usr/bin/env bash
# Repository-owned offline validation for the ai-factory codebase.
# The suite itself hard-disables Python-level network access; this script only
# selects the repository interpreter and executes the offline unittest runner.
set -euo pipefail

cd "$(dirname "$0")"

if [[ -x .venv/bin/python ]]; then
    PYTHON=.venv/bin/python
else
    PYTHON="${PYTHON:-python3}"
fi

exec "$PYTHON" tests/no_network_runner.py
