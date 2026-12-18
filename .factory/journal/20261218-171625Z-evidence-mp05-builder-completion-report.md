---
type: evidence
created_at: 2026-12-18T17:16:25Z
author: shaper
tags: [mp05, builder, ingestion]
related: [20261218-162757Z-decision-mp05-approved-bet.md]
supersedes: null
---

# MP-05 Builder completion report received

## Context

The first MP-05 Builder died to an infrastructure rate limit after completing the implementation including the one-shot real write; a second also died after minor edits; a third verified everything was already complete and produced the final report with zero file changes. This entry records the Builder claims as reported. It is not audit acceptance.

## Entry

Builder claims (agents `5fb203b9`/`acc3fd7c`/`e8870f38`):

- Contract: strict `pitch.approved` v1 payload schema (title + pitch_text only), first operational registry entry, 1 valid + 7 invalid fixtures; MP-02 harness passes 5/5 valid + 38/38 invalid.
- API: stdlib-only HTTP `POST /v1/pitch-approvals`, localhost bind, configurable host/port/topic/delivery-timeout, no auth; all validation through the SDK.
- Negative matrix: 16 cases pass with correct 4xx codes and byte-identical watermarks across all topics — zero writes.
- Broker-down: bounded 503 with machine code, no hang.
- Smoke happy path: 201 with event id + delivery metadata, visible in CLI tail; mechanical write explicitly marked `MECHANICAL EVIDENCE ONLY — NOT A REAL PITCH APPROVAL` with actor `machine.mp05-mechanical-evidence`.
- First real write verified read-only: events.v1 contains exactly one message at offset 0, id `aadb9184-d03e-43ee-a491-57082afd4809`, root event, valid, pitch_text byte-identical to the canonical artifact. Never re-executed.
- 177 offline tests pass, including no-network runner. README documents everything including the one-shot first-write procedure as historical evidence.

## Implications

Audit must independently verify conformance. Critical audit constraint: the real write must never be re-executed; events topic verification is read-only. Mechanical smoke evidence may be re-run safely.

## Evidence

Builder completion report for agent `e8870f38`.
