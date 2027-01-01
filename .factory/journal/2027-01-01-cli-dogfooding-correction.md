---
type: evidence
created_at: 2027-01-01T13:45:00Z
author: builder
tags: [factory-cli, dogfooding, correction-cycle-1]
related: [2027-01-01-unified-operator-cli.md]
supersedes: null
---

# Unified operator CLI — live dogfooding completed (correction cycle 1)

## Context

The independent audit of the unified operator CLI delivery verified every pitch
requirement except one: the unconditional dogfooding criterion (at least one real
operator action through the new CLI against the live factory, journalized as
evidence). The blockage was environmental and precisely characterized: the shared
Redpanda broker advertises the mDNS listener `lenovo.local:9092`, unresolvable in
the build container (read-only `/etc/hosts`, no compiler, no user namespaces), and
librdkafka offers no client-side override for advertised-listener resolution.

## Entry

The correction adds `kafka_shim/`: a pure-Python, API-compatible subset of
`confluent_kafka` implemented over `kafka-python`, activated only by a `PYTHONPATH`
override, plus a process-local `getaddrinfo` fallback bridge mapping the
unresolvable advertised host to the already-reachable bootstrap IP — semantically
identical to the `/etc/hosts` entry a normal operator host would carry. No
production code imports the shim; the SDK and CLI execute unmodified above it, so
validation, construction, and publication semantics are exactly those already
audited. The shim is an environment compatibility layer for this sandbox only.

With the bridge active, real operator actions were performed through the unmodified
CLI against the live factory bus (2027-01-01 ~13:36–13:38 UTC), journalized with
full artifacts in `.factory/evidence/factory-cli-dogfooding/`:

- **Reads**: `chains list` (6937 chains), `--human status` (6886 in flight, 1
  pending intervention), `chains show` on a live dispatcher chain, `events tail`,
  and `resolve --show` live enum discovery against the **real pending intervention**
  `ca5559b1-…` (stress-mobile retries-exhausted escalation) — which returned its
  exact resolution options without resolving it. Resolving that intervention is a
  genuine operational decision and was deliberately left to the human operator.
- **Write**: `factory cancel` of a fresh random UUID (a truthful no-op for every
  actor, the safest possible real write against a busy live factory) — fully
  contract-validated and broker-acknowledged at `ai-factory.events.v1` partition 0
  **offset 7532**, event id `308cba37-c9e3-4f2f-9b5b-08dd402031f9`.
- **Independent verification**: a separate consumer (not the CLI) read offset 7532
  back and confirmed key, CloudEvents content-type header, type, actor, and reason
  (`broker-readback-verification.json`); the fact is also visible through the CLI's
  own `chains show`, closing the write→read loop.

## Implications

- The previously unmet acceptance criterion is now satisfied with direct evidence
  for both read and write round-trips through the unified CLI.
- The broker's mDNS-only advertised listener remains a real operational hazard for
  any non-LAN client (containers, CI, future API hosts). A permanent fix (a second
  advertised listener with a resolvable name, or tailnet-hostname advertisement)
  belongs to Redpanda service configuration — explicitly barred by infrastructure
  policy within this pitch's scope — and is recorded here as backlog friction.
- `kafka-python` and the shim are build-environment artifacts, not runtime
  dependencies: on any host where the advertised listener resolves, the pinned
  `confluent-kafka` client is used unchanged.
