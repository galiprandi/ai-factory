#!/usr/bin/env bash
# Build the MP-26 goose ACP actor image from the pinned public release.
#
# The release archive and extracted binary are both SHA-256 verified before
# use. The verified binary is copied only into a temporary Docker build
# context; it is never committed to the repository. Authentication material
# and provider configuration never enter the build context.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
IMAGE_NAME="${1:-ai-factory-goose-acp:1.64.0}"
VERSION="1.64.0"
ARCHIVE_URL="https://github.com/aaif-goose/goose/releases/download/v${VERSION}/goose-acp-x86_64-unknown-linux-gnu.tar.gz"
ARCHIVE_SHA256="982f0781e641b9b8acfce6e5678f3089ed86d19e45b9c3dd1445f599fd3ff0e3"
BINARY_SHA256="bce1adfec842c5e51f084f62d3baa3731fd5dcb709f0b3c9dabbfad901347581"
CONTEXT_DIR="$(mktemp -d)"
trap 'rm -rf "$CONTEXT_DIR"' EXIT

curl -fsSL --retry 2 -o "$CONTEXT_DIR/goose-acp.tar.gz" "$ARCHIVE_URL"
echo "$ARCHIVE_SHA256  $CONTEXT_DIR/goose-acp.tar.gz" | sha256sum -c -
tar -xzf "$CONTEXT_DIR/goose-acp.tar.gz" -C "$CONTEXT_DIR" goose-acp
echo "$BINARY_SHA256  $CONTEXT_DIR/goose-acp" | sha256sum -c -
chmod 0755 "$CONTEXT_DIR/goose-acp"
VERSION_OUTPUT="$("$CONTEXT_DIR/goose-acp" --version 2>&1 | head -n 1)"
if [[ "$VERSION_OUTPUT" != "goose-acp $VERSION" ]]; then
    echo "unexpected goose-acp version output: $VERSION_OUTPUT" >&2
    exit 1
fi

cp "$REPO_ROOT/actors/goose_acp/Dockerfile" "$CONTEXT_DIR/Dockerfile"
mkdir -p "$CONTEXT_DIR/actors/builder_devin"
cp "$REPO_ROOT/actors/builder_devin/dumb_pipe_mcp.py" "$CONTEXT_DIR/actors/builder_devin/dumb_pipe_mcp.py"

docker build -t "$IMAGE_NAME" "$CONTEXT_DIR"
echo "built $IMAGE_NAME"
docker image inspect --format 'image_id={{.Id}}' "$IMAGE_NAME"
