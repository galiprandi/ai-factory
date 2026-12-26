---
type: evidence
created_at: 2026-12-26T08:13:47Z
author: shaper
tags: [stress-round, operations, abandonment, dispatcher, mp28]
related: [20261226-stress-recovery-operator-decisions.md, 20261226-043507Z-findings-stress-mobile-round-1.md]
supersedes: null
---

# Evidence: containment of abandonment-resolution redispatch noise

## Context

While restarting the operational dispatcher to process the stress-round re-entry queue and MP-28, previously published abandonment resolutions were consumed by the dispatcher. The known MP-25-era semantic defect repeated: resolutions intended by the operator as chain abandonment still triggered merger redispatch records. Several merger jobs ran against PRs already closed as superseded and failed because the PRs were closed, wasting bounded but real agent work.

## Operator action

The dispatcher was stopped and the local dedup/scheduling store was backed up before edit. Six records corresponding to the already abandoned conflicted stress-round chains were marked `operator-abandoned` in `.factory/dispatcher-state/stress-mobile/dedup-store.json`:

- `faf0d5ea-ceff-475f-b342-82b981f50f0d`
- `b25179b6-6607-4ac8-abc4-7ddbe6975b8c`
- `264a8740-24cd-44c7-8bb2-c8160a3eecce`
- `5e928729-b143-4d8d-8db4-00681e0b6d32`
- `72120902-9180-4e50-a97d-8061f8201768`
- `663756f0-1a71-40be-bce0-b6c7be59ce63`

The backup is `.factory/dispatcher-state/stress-mobile/dedup-store.pre-operator-abandon-1798272777.json`. The dispatcher was then restarted without `--start-at-end` so queued re-entry submissions and MP-28 remain consumable.

## Interpretation

This was local scheduling-state containment, not a factory semantic fix and not bus-history modification. The bus remains unchanged. The incident strengthens the evidence that abandonment needs explicit terminal semantics instead of overloading generic intervention resolution redispatch.

## Evidence

Dispatcher log around the restart shows closed-PR merge failures on PR #30/#31/#33/#34/#35 followed by normal gatekeeper processing of re-entry submissions after containment.
