#!/usr/bin/env bash
# Build the MP-30 Reactor container image from the repository tree.
#
# The image satisfies the repository asset contract
# (contracts/assets/assets.v1.json, identity "reactor"). The default tag is a
# pinned version tag — never a floating tag — so a declaration referencing
# this image is stable desired truth. The build context is the repository
# root (minus .dockerignore exclusions), matching the dispatcher image
# build convention; no network access is needed at validate time because
# image builds are operational steps outside ./validate.sh.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
IMAGE_REF="${1:-ai-factory-reactor:v1.0.0}"

docker build -f "$REPO_ROOT/actors/reactor/Dockerfile" -t "$IMAGE_REF" "$REPO_ROOT"
echo "built $IMAGE_REF"
docker image inspect --format 'image_id={{.Id}}' "$IMAGE_REF"
