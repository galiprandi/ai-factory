---
type: evidence
created_at: 2026-12-18T15:15:09Z
author: shaper
tags: [mp04, builder, cli]
related: [20261218-140912Z-decision-mp04-approved-bet.md]
supersedes: null
---

# MP-04 Builder completion report received

## Context

The Builder subagent completed MP-04 implementation. This entry records the Builder's claims as reported. It is not audit acceptance.

## Entry

Builder claims (agent `04b4a4ec`):

- Created `scripts/events/event_cli.py` (validate/publish/publish-file/tail), `scripts/events/cli_integration_evidence.py`, `tests/test_event_cli.py` (29 tests); README documented. No other files touched; no new dependencies.
- 147 total offline tests pass; MP-02 harness still 4/4 + 31/31; networkless runs pass.
- Integration evidence on smoke topic: 32 checks true, constructed publish and publish-file round trips visible in tail with valid annotations, extension attribute preserved, invalid attempts wrote nothing, events/deadletter watermarks unchanged at 0, topic count unchanged at 14, tail survived 5 raw non-JSON MP-01 smoke messages with error annotations.
- All failure modes produce distinct non-zero exits with clear messages.

The Builder flagged one material interpretation requiring audit scrutiny: `confluent-kafka` cannot instantiate a Consumer without `group.id` (process aborts). The CLI therefore generates a fresh ephemeral `ai-factory-event-cli-tail-<uuid>` group.id per invocation while never subscribing, never committing, and using manual assignment only; a broker admin probe showed no such consumer group before/after. The pitch no-go said "no consumer groups" — the Builder interpreted it as no durable/coordinated group semantics.

Other interpretations: paired causality flags, suffix-only actor input, disallowed tail topics rejected before broker config, CLI delivery timeout default 5000 ms, strict input JSON, tail exits 0 with malformed annotations, publish-file passes raw bytes to SDK, multi-partition merge approximation.

## Implications

Audit must independently verify all claims and explicitly judge whether the ephemeral group.id interpretation is within the pitch or a violation requiring correction/reshape.

## Evidence

Builder completion report for agent `04b4a4ec`.
