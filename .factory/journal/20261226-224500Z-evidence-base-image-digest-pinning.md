# Evidence: base image digest pinning for the goose actor image

Timestamp: 2026-12-26T22:45Z
Type: evidence / operational scaffold

## Context

Reviewing the upstream goose Docker image (ghcr.io/aaif-goose/goose) for
baseline inspiration confirmed that its runtime content is deliberately
minimal (libssl3, libdbus, libgomp1, libxcb1, curl, git, ca-certificates only).
Our factory image is already a superset for factory needs; the one upstream
practice worth adopting was pinning the base image by digest.

## Change

`actors/goose_acp/Dockerfile` now pins the base image:

`debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c`

This makes the whole image reproducible: goose-acp (archive+binary SHA-256),
Node (tarball SHA-256), and now the Debian base are all content-addressed.
The floating `debian:bookworm-slim` tag previously allowed the same
Dockerfile to produce different base layers over time.

## Verification

Rebuilt as `ai-factory-goose-acp:1.64.0`; new image id
`sha256:706715898cdc52755a9a09638dd85bd0246119d21169f0fdaed4d0111f44a833`.
Smoke test in a runtime-equivalent unprivileged read-only container: node
v26.15.1, ripgrep 13.0.0, headless chromium `--dump-dom` returns the expected
DOM, and `goose-acp --version` reports 1.64.0.

Rollback tags remain available: `1.64.0-pre-node26` (pre Node 26 baseline).

## Status

Operational scaffold under explicit user approval. The formal
actor-toolchain/provisioning improvement should decide the durable policy for
base image updates (digest rotation cadence, security patch review).
