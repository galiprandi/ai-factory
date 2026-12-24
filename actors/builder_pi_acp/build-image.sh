#!/usr/bin/env bash
# Build the MP-22 pi-acp builder actor image. Unlike the proprietary host
# harness binaries, pi and pi-acp are pinned public npm packages installed
# inside the image; no host auth or session state enters the build context.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
IMAGE_NAME="${1:-ai-factory-builder-pi-acp:local}"
CONTEXT_DIR="$(mktemp -d)"
trap 'rm -rf "$CONTEXT_DIR"' EXIT
cp "$REPO_ROOT/actors/builder_pi_acp/Dockerfile" "$CONTEXT_DIR/Dockerfile"
mkdir -p "$CONTEXT_DIR/actors/builder_devin"
cp "$REPO_ROOT/actors/builder_devin/dumb_pipe_mcp.py" "$CONTEXT_DIR/actors/builder_devin/dumb_pipe_mcp.py"
docker build -t "$IMAGE_NAME" "$CONTEXT_DIR"
echo "built $IMAGE_NAME"
