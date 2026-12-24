#!/usr/bin/env bash
# Build the MP-25 gatekeeper actor image.
#
# The Devin CLI binary is proprietary and never committed to the repository.
# This script copies the host's local installation into the build context
# temporarily, builds the image, and removes the copy afterwards. Devin auth
# material is never part of the image: it is injected at job runtime as a
# read-only bind mount by the dispatcher runtime.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
IMAGE_NAME="${1:-ai-factory-gatekeeper-devin:local}"
DEVIN_BIN="${DEVIN_BINARY:-$HOME/.local/share/devin/cli/_versions/current/bin/devin}"
CONTEXT_DIR="$(mktemp -d)"
trap 'rm -rf "$CONTEXT_DIR"' EXIT

if [[ ! -x "$DEVIN_BIN" ]]; then
    echo "devin CLI binary not found at $DEVIN_BIN" >&2
    exit 1
fi

cp "$DEVIN_BIN" "$CONTEXT_DIR/devin"
chmod 0755 "$CONTEXT_DIR/devin"
cp "$REPO_ROOT/actors/gatekeeper_devin/Dockerfile" "$CONTEXT_DIR/Dockerfile"
mkdir -p "$CONTEXT_DIR/actors/gatekeeper_devin"
cp "$REPO_ROOT/actors/gatekeeper_devin/dumb_pipe_mcp.py" "$CONTEXT_DIR/actors/gatekeeper_devin/dumb_pipe_mcp.py"

docker build -t "$IMAGE_NAME" "$CONTEXT_DIR"
echo "built $IMAGE_NAME"
