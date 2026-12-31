---
type: correction
created_at: 2026-12-29T22:00:00Z
author: builder
tags: [mp30, provisioner, harness, rerun-readiness, correction]
related: [20261229T211500Z-claim-mp30-correction-cycle-1]
supersedes: null
---

# Correction — MP-30 harness rerun-readiness: two further harness defects found and fixed after the claim

## Context

The claim entry `20261229T211500Z-claim-mp30-correction-cycle-1.md` stated
that the next real-Docker harness run should produce the `status: pass`
artifact with "no code change expected to be required". Tracing every harness
phase against the provisioner semantics and against the durable smoke-topic
state left behind by the two committed failure artifacts disproved that
statement for the harness itself. This entry corrects the record.

## Entry

Two additional harness defects (commit `b773187`) would have made even a
Docker-capable rerun fail:

1. **Phase 5 convergence ordering.** The harness stopped the Provisioner
   BEFORE publishing its pre-foreign retraction, then waited for the managed
   container to disappear. Nothing was running to consume and reconcile the
   retraction, so the wait could only time out. The retraction is now
   published while the second instance is still running; the removal fact and
   the gone container are observed; only then is the service stopped before
   the foreign-conflict fixture is created.
2. **Durable-bus rerun robustness.** The smoke topic is an append-only log
   and the failed runs left an accepted-but-unretracted reactor declaration.
   Desired state is the replay-derived latest-declaration-wins projection, so
   a rerun's startup reconciliation would create the container from the
   LEFTOVER declaration, and the harness could no longer attribute the
   created/started facts to its own declaration. The harness now
   preconditions the durable bus (replay; retract any leftover desired state
   through bus facts only — no container is ever touched, and a leftover
   live container still fails the preflight by design), and every fact
   assertion is attributed to the run's own triggering events (correlation
   with the run's declaration/retraction ids, healthy facts matched to the
   live container id, restart facts required to be new since the kill),
   with phase 1 asserting the acceptance → created → started → healthy
   order by log position.

The provisioner service itself needed no further change; the substrate
casing defect (`4b4f0d5`) and the unmanaged-image inventory (`9398694`) stand
as claimed.

Additional environment fact recorded for the operator: this correction
container cannot run the harness on either axis — no Docker binary, socket,
reachable Docker API, or capabilities (already recorded), AND the broker
advertises itself as `lenovo.local:9092`, a name this container cannot
resolve (bootstrap metadata is reachable via `host.docker.internal:9092`,
but data-plane replay/produce connect to the advertised listener and fail
with `_RESOLVE`). The broker's advertised-listener configuration is shared
Redpanda infrastructure and must not be mutated from here.

## Implications

- A harness rerun must happen from an environment with Docker access AND
  resolvable broker advertised hostname (like the prior session's builder
  container, which recorded `bootstrap_servers: lenovo.local:9092` and passed
  the docker preflight).
- The rerun is now deterministic against the currently dirty smoke topic:
  leftover desired state is retracted through the bus before the run begins.

## Evidence

- Commit `b773187` on the delivery branch.
- Broker metadata observed read-only from this container:
  `broker 0 lenovo.local 9092`; replay of `ai-factory.smoke.v1` fails with
  `KafkaException ... _RESOLVE` ("Host resolution failure").
- `./validate.sh` after the harness changes: 646 tests OK (`skipped=11`).
