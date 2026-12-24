#!/usr/bin/env bash
# Build the MP-22 agy builder actor image. The host binary is copied
# temporarily into the build context and is never committed.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
IMAGE_NAME="${1:-ai-factory-builder-agy:local}"
AGY_BIN="${AGY_BINARY:-$HOME/.local/bin/agy}"
CONTEXT_DIR="$(mktemp -d)"
trap 'rm -rf "$CONTEXT_DIR"' EXIT
if [[ ! -x "$AGY_BIN" ]]; then
    echo "agy binary not found at $AGY_BIN" >&2
    exit 1
fi
cp "$AGY_BIN" "$CONTEXT_DIR/agy"
chmod 0755 "$CONTEXT_DIR/agy"
cp "$REPO_ROOT/actors/builder_agy/Dockerfile" "$CONTEXT_DIR/Dockerfile"
mkdir -p "$CONTEXT_DIR/actors/builder_devin"
cp "$REPO_ROOT/actors/builder_devin/dumb_pipe_mcp.py" "$CONTEXT_DIR/actors/builder_devin/dumb_pipe_mcp.py"
docker build -t "$IMAGE_NAME" "$CONTEXT_DIR"
echo "built $IMAGE_NAME"
