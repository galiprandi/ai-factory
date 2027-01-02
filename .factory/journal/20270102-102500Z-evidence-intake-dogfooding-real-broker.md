---
type: evidence
created_at: 2027-01-02T10:25:00Z
author: builder
tags: [reactor, intake, dogfooding, real-broker, correction]
related: [20270102-091000Z-evidence-intake-bypass-root-cause-and-enforced-registration-path]
supersedes: null
---

# Correction cycle 1: real-broker dogfooding evidence for the enforced intake path

## Context

The first delivery was rejected on exactly one unmet acceptance criterion:
post-fix, a fresh intake submission must demonstrably produce registration
and release facts in its causal chain on the real bus. The original delivery
had self-authorized a deferral of that evidence to post-merge operational
verification; the audit correctly ruled that a written acceptance criterion
cannot be deferred. This correction produces the evidence pre-merge through
the established isolated smoke-topic harness evidence class
(`mp28_reactor_harness.py` pattern) — real broker, isolated topic, zero
operational-topic writes.

## Entry

### Broker reachability correction of the original container claim

The original journal claimed the builder working copy had no broker access.
That claim was true of the *audit's* container and true for the canonical
`lenovo.local:9092` advertised address in this container — but the broker is
reachable here at `host.docker.internal:9092` at TCP level, and the
repository already carries the sanctioned compatibility layer for exactly
this environment class: `kafka_shim/` (documented in `docs/operations.md`),
whose DNS fallback bridge maps the unresolvable advertised mDNS host onto the
reachable bootstrap IP. The missing pieces were mechanical, not
credential-level: two service-surface gaps in the shim (`subscribe` with
assignment callback — the pattern every persistent service uses — and
offset-commit acknowledgment) are now implemented as documented no-op and
metadata-driven manual-assignment emulation, preserving every validation and
publication semantic (consumption correctness in this codebase derives from
full bus replay, never from committed offsets; the shim docstring records
this invariant). Dependencies (`kafka-python`, `jsonschema`, pinned wheels)
were fetched into the throwaway container userland only — nothing about the
repository's pinned canonical transport changes.

### Dogfooding evidence (PASS)

Harness: `scripts/events/intake_dogfooding_harness.py`, run against the real
broker at `host.docker.internal:9092`, isolated topic `ai-factory.smoke.v1`
only. Pre-run scan of the smoke topic showed zero pre-existing
registration/intake facts, so no stale-state interference existed. Evidence
artifact: `.factory/evidence/intake-dogfooding/intake-dogfooding-20270102-102009Z.json`.

Demonstrated on the real bus, run `8e3aab65`:

1. **Fresh submission through the post-fix operator entry point.** A pitch
   file with real routing frontmatter was submitted through
   `ai_factory_ops.ops.submit_pitch` — the exact production function behind
   `factory pitch submit` — which published exactly one
   `ai_factory.reactor.work_registered.v1` fact
   (`82e1b064-fd4c-4476-8474-649a3718976a`, smoke offset 1262). Never
   `pitch.approved`, never `intake.submitted`.
2. **A real Reactor service instance** (real `Reactor` class, real consumer,
   real publisher, real broker — no doubles) accepted the registration
   (`registration_accepted` `b73843f8-04b2-42ec-9d7e-6d2f308ffad8`, offset
   1263), selected the release, and published `reactor.work_released`
   (`76b28a00-a638-4af4-b29f-5605b9ab491c`, offset 1264) followed by exactly
   one `intake.submitted` (`b6d34692-1a9c-43d6-8e6f-b4e6ac542eae`, offset
   1265).
3. **Causal chain verified fact-by-fact**: acceptance caused by the
   registration; release caused by the registration; intake caused by the
   release; intake and release correlationids rooted exactly in the
   registration id; intake carries the routing (`target_repository`) and the
   verbatim work text. All seven checks true in the artifact.
4. **Batch serialization on the 2027-01-01 failure class, on the real bus**:
   a second same-repository registration
   (`cada0499-aea0-4c0f-ac01-316b927935a0`) was accepted but its release was
   observably deferred (`release-deferred-concurrency` log lines,
   `active_chains: 1`, `concurrency_limit: 1`) and zero release facts existed
   for it during the observation window while chain one was non-terminal —
   the exact enforcement that never once fired in the production bypass
   window. After chain one's fabricated terminal merge fact, chain two
   released exactly once with exactly one intake caused by exactly that
   release. The merge chain is fabricated inside the smoke topic only (mp28
   isolation pattern): no dispatcher or gatekeeper consumes the smoke topic,
   so no production construction can be triggered.
5. **Silent-death hardening surface on the real bus**: 7 contract-valid
   reactor `liveness.heartbeat.v1` facts observed in the smoke topic during
   the short harness run.

### Regression status

`./validate.sh`: 914 tests, all pass offline (11 skipped) with Python-level
network hard-disabled — after the shim extension. The shim changes are purely
additive service-surface emulation inside the documented environment
compatibility layer; no canonical-transport code path is touched, and no
offline test depends on the shim (the offline suite never uses it).

### Isolation statement

Zero writes to `ai-factory.events.v1` or `ai-factory.deadletter.v1`: every
harness publication targeted the smoke topic through the SDK publisher, which
mechanically refuses non-approved topics. The fabricated terminal-merge chain
is causally confined to the smoke topic. No topics were created; no consumer
offsets were committed to any production group (harness consumer group id
carries the run label).

## Implications

- The previously rejected acceptance criterion is now satisfied with
  pre-merge, reproducible, real-broker evidence: registration → acceptance →
  release → intake in one causal chain for a fresh submission through the
  enforced entry point.
- The concurrency enforcement that motivated the entire pitch is no longer
  only offline-proven: the real-broker harness demonstrates
  deferral-while-nonterminal and release-after-terminal-merge end to end.
- The harness is repeatable by any operator with broker access:
  `PYTHONPATH=<repo>/kafka_shim AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS=<broker> python3 scripts/events/intake_dogfooding_harness.py`
  (the shim path is only needed where the advertised mDNS listener does not
  resolve; on normal operator hosts the canonical transport is used and the
  `PYTHONPATH` override is unnecessary).

## Evidence

- `.factory/evidence/intake-dogfooding/intake-dogfooding-20270102-102009Z.json`
  — full harness evidence artifact (status `pass`).
- `.factory/evidence/intake-dogfooding/intake-dogfooding-20270102-102332Z.json`
  — second independent run, also `pass` (fresh fact ids, 18 heartbeat facts):
  the evidence is reproducible, not a one-off.
- Harness stdout log fragments quoted above; all fact ids and offsets are in
  the artifact.
- `./validate.sh`: 914 tests green offline.
- Smoke topic scan before the run: 899 messages, zero registration/intake
  facts, so no interference with prior evidence traffic.
