---
type: claim
created_at: 2026-12-26T09:45:00Z
author: builder
tags: [mp28, reactor, dependencies, automation-core]
related: []
supersedes: null
---

# MP-28 implementation claim — event-driven Reactor (implementation claim, not acceptance evidence)

## Context

MP-28 pitch approved by the user on 2026-12-26: implement the deterministic
event-driven Reactor as persistent control-plane infrastructure holding
dependency-blocked work outside the intake path until terminal merge facts
satisfy declared dependencies.

## Entry (builder implementation claim)

Implemented exactly the approved scope:

- Four additive event contracts (`reactor.work_registered`,
  `reactor.registration_accepted`, `reactor.registration_rejected`,
  `reactor.work_released` v1) with registry entries, payload schemas, and
  fixtures: 4 valid + 14 invalid (malformed dependency IDs, non-array /
  duplicate / wrong-type dependencies, missing dependencies, unknown fields
  such as batch aliases and direct notifications, invalid semantics const,
  invalid rejection reason enum, missing trigger evidence).
- `ai_factory_runtime/reactor.py`: general deterministic automation core
  (`TriggerSpec`/`ActionSpec`/`AutomationRule`) with narrow v1 exposure:
  exactly one trigger type (`terminal_merge_completed`) and one action type
  (`publish_intake_submission`). No LLM, no stochastic judgment, no external
  side effects.
- Scan-before-publish reconciliation: restart/replay cannot duplicate release
  or intake publication; the ambiguous release/intake window republishes
  exactly the missing intake against bus reality.
- Correlation identity: release caused by registration, intake caused by
  release; satisfying trigger merge event IDs carried as payload evidence.
- `scripts/events/reactor_cli.py` with `run` / `register` / `status`.
- Offline tests `tests/test_reactor.py` (21 tests) and real-broker isolated
  smoke-topic harness `scripts/events/mp28_reactor_harness.py` — PASS evidence
  at `.factory/evidence/mp28/mp28-reactor-harness-20261226-091941Z.json`.

## Underspecification resolutions (surfaced, never silent)

1. "Terminal merge completion" is interpreted as: a valid `merge.completed`
   fact whose causal chain is downstream of the dependency registration,
   determined purely by walking bus causation — never repository state.
2. Zero-dependency registrations release immediately after acceptance within
   the same deterministic evaluation pass (acceptance fact first, then release,
   then intake — in bus order).
3. Pure registration cycles are structurally unreachable in v1 because forward
   references are rejected as unknown-dependency; cycle detection is defensive
   depth for future batch semantics, honestly documented as such.
4. Depending on a registration that was itself rejected is not separately
   rejected: the registration exists and simply can never merge, producing a
   legal visible eternal hold.
5. Pre-existing MP-25 gap repaired in passing: intake valid fixtures lacked
   companion payload fixtures, failing `contracts/events/validate_fixtures.py`
   before MP-28; companions added.
6. Sandbox plumbing (NOT product): harness execution in the builder sandbox
   required an LD_PRELOAD getaddrinfo shim because the broker advertises
   `lenovo.local`, unresolvable in this unprivileged container (read-only
   /etc/hosts, no mDNS in NSS). No product code carries sandbox workarounds;
   the shim lives in gitignored `.shim/`.

## Evidence

- `./validate.sh` green: 560 tests, no-network offline runner PASS.
- `contracts/events/validate_fixtures.py` PASS (101/101 invalid rejected).
- Real-broker harness PASS: `.factory/evidence/mp28/mp28-reactor-harness-20261226-091941Z.json`.

## Implications

This is an implementation claim, not acceptance. Independent audit must verify
against the approved pitch, especially: general-core-vs-renamed-special-case
distinction, correlation identity of released work, and restart idempotence.
