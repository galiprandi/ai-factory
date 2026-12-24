#!/usr/bin/env bash
# Build the MP-22 opencode builder actor image. The host binary is copied
# temporarily into the build context and is never committed.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
IMAGE_NAME="${1:-ai-factory-builder-opencode:local}"
OPENCODE_BIN="${OPENCODE_BINARY:-$HOME/.opencode/bin/opencode}"
CONTEXT_DIR="$(mktemp -d)"
trap 'rm -rf "$CONTEXT_DIR"' EXIT
if [[ ! -x "$OPENCODE_BIN" ]]; then
    echo "opencode binary not found at $OPENCODE_BIN" >&2
    exit 1
fi
cp "$OPENCODE_BIN" "$CONTEXT_DIR/opencode"
chmod 0755 "$CONTEXT_DIR/opencode"
cp "$REPO_ROOT/actors/builder_opencode/Dockerfile" "$CONTEXT_DIR/Dockerfile"
mkdir -p "$CONTEXT_DIR/actors/builder_devin"
cp "$REPO_ROOT/actors/builder_devin/dumb_pipe_mcp.py" "$CONTEXT_DIR/actors/builder_devin/dumb_pipe_mcp.py"
docker build -t "$IMAGE_NAME" "$CONTEXT_DIR"
echo "built $IMAGE_NAME"
