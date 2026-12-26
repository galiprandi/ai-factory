# Evidence: Node 26 baseline in actor image; operator clarifications

Timestamp: 2026-12-26T22:25Z
Type: evidence / operator decisions

## Dispatcher death root cause clarified by the user

The user clarified that the repeated silent dispatcher deaths were not an
unknown internal defect: the dispatcher process was being interrupted
accidentally from the operator side. The user committed to not interrupting it
again. The improvement-backlog item about dispatcher supervision is updated
accordingly: the transient watcher remains as a defensive scaffold, but the
"unknown root cause" framing is closed.

## Actor image toolchain baseline (user-approved operational scaffold)

The user decided that all code actors (builder, auditor, merger, gatekeeper)
share one dev-capable baseline, and approved updating the pinned Node runtime:

- Node LTS bumped from 22.24.0 to **26.15.1** (checksum-verified in the
  Dockerfile: `1866b4e5...a662cd`). fnm was discussed and rejected: a single
  pinned runtime gives better reproducibility for ephemeral containers.
- `libatomic1` added: Node 26 requires it and it is absent from
  `debian:bookworm-slim`.
- `ripgrep` and `unzip` added to the shared baseline. Playwright was
  deliberately NOT baked in: chromium ships in the image (apt), and any pitch
  needing Playwright installs it project-locally pinned, as Impeccable did.
- Rollback tag preserved: `ai-factory-goose-acp:1.64.0-pre-node26`.
- New operational image id: `sha256:f44b020ea4e64778f5ceb4080f205f9b1cb350b384d11511fe66c848a85a14df`.

Smoke verification in runtime-equivalent unprivileged read-only containers:

- `node --version` → v26.15.1; `npm --version` → 11.21.3 (npm/npx TMPDIR
  wrapper unchanged); `rg --version` → 13.0.0; `unzip` → 6.00.
- headless chromium `--dump-dom about:blank` returned the expected DOM with
  exit 0 (with the usual non-fatal dbus warnings inside unprivileged
  containers).

The in-flight UI builder container is unaffected (containers keep their
mounted image); future actor launches pick up the new image automatically.

## PID ceiling formal improvement approved

The user approved converting the browser-capable PID ceiling scaffolding
(catalog 1024 for builder/auditor) into a formal improvement session that
defines capability-specific resource classes with empirically validated
limits. It remains registered in the improvement backlog.

## Status

This is operational scaffolding under explicit user direction. The formal
actor-toolchain/provisioning improvement remains the place to ratify the
durable contract for language runtimes, browser capability, resource classes,
and image provenance.
