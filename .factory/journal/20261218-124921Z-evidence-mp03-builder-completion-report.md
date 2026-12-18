---
type: evidence
created_at: 2026-12-18T12:49:21Z
author: shaper
tags: [mp03, builder, sdk]
related: [20261218-115505Z-decision-mp03-approved-bet.md]
supersedes: null
---

# MP-03 Builder completion report received

## Context

The Builder subagent completed MP-03 implementation. This entry records the Builder's claims as reported. It is not audit acceptance; an independent Auditor must verify before implementation is preserved.

## Entry

Builder claims (agent `8aad7961`):

- Created importable SDK package `ai_factory_events/` with public API covering construct, validate, publish.
- 102 stdlib unittest tests pass offline, including MP-02 fixture corpus outcomes: valid 4/4, invalid 29/29 (28 MP-02 + new year-zero fixture).
- Integration evidence on real broker: structured fixture event round-trip on `ai-factory.smoke.v1` with byte-exact value, key equal to correlationid, exact content-type header, delivery metadata returned; smoke watermark advanced +1, events/deadletter unchanged at 0.
- Validation-failing publish wrote nothing; unreachable broker produced clear failure after delivery timeout; missing env config failed clearly.
- Producer config explicit: `enable.idempotence=true`, `acks=all`, `allow.auto.create.topics=false`, `delivery.timeout.ms` explicit.
- Offline suite passed inside a networkless namespace (bwrap) and with socket-blocking runner.
- Contract README documents year-zero rejection; MP-02 harness unchanged and still passes 4/4 + 29/29.
- No new runtime dependencies, no consumer public API, no transactions, no real domain schemas, `scripts/kafka/` untouched.
- Nothing committed by the Builder.

The Builder flagged 10 interpretations within its freedoms, including: deadletter excluded from publishable topics, year-zero failure code `time-malformed`, env-var-only bootstrap resolution, raw JSON text accepted by publish, integration harness self-contained, `delivery.timeout.ms` default 120000.

## Implications

These are implementation claims only. Audit must independently verify conformance against the approved pitch, especially validation-semantics equivalence with the MP-02 contract, the flagged interpretations, and the no-gos.

## Evidence

Builder completion report for agent `8aad7961`.
