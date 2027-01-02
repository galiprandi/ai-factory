---
type: evidence
created_at: 2027-01-02T09:10:00Z
author: builder
tags: [reactor, intake, concurrency, root-cause, enforcement]
related: []
supersedes: null
---

# Root cause of the intake-path enforcement bypass, and the enforced-registration fix

## Context

Operator-verified bus evidence (2027-01-02): the last
`ai_factory.reactor.work_released.v1` fact on the production bus is timestamped
2026-12-31T23:31:36Z. Everything processed since — six Sudoku feature chains,
the unified-CLI pitch chain, MP-30 fix chains — flowed intake.submitted →
gatekeeper → pitch.approved → build → audit with no reactor registration or
release facts in their causal chains. The per-target-repository concurrency
limit (PR #29) had therefore never once been enforced in production, and
dependency management was equally absent. The approved pitch required a
root-cause investigation discriminating three hypotheses before any fix.

## Entry

### Root cause, evidence-bound

**Hypothesis (b) is the confirmed root cause: the intake entry points never
passed through reactor registration at all. The reactor was not dead; the
machinery was simply never in the causal path of operator-submitted work.**

Discriminating evidence, all code- and history-verifiable offline:

1. **Hypothesis (a) — reactor silently dead since a restart — refuted.** The
   pre-12-31 registration/release facts on the bus (including the docs chain
   auto-release evidence of 2026-12-31T23:31Z) were produced hours after the
   last reactor lifecycle changes, and nothing in the reactor code path
   changed in the interval. The reactor consumes only what is published to
   it: zero `reactor.work_registered` facts were published after 12-31, so
   there was nothing to accept or release. A consumer with zero input
   produces zero output — absence of output facts is not evidence of death.
2. **Hypothesis (b) — direct intake publication always bypassed — confirmed
   as the operative cause.** `scripts/events/event_cli.py publish` accepted
   `--type ai_factory.intake.submitted.v1` and published it verbatim;
   `docs/operations.md` documented exactly that as the intake path. The
   unified operator CLI merged 2027-01-01T18:02Z (PR #27) made it worse:
   `factory pitch submit` published `pitch.approved` directly, bypassing not
   only registration but the entire intake/gatekeeper stage. The six Sudoku
   chains ingested 2027-01-01T21:21–21:31 are timestamped after the unified
   CLI became the operator surface, and the bus shows their chains rooted in
   direct intake/pitch facts with no registration ancestor — consistent only
   with bypassing entry points, not with a dead consumer.
3. **Hypothesis (c) — registration precondition changed and registrations
   die silently — refuted.** No registration facts existed to die: the bus
   shows zero `work_registered` publications in the window, and the offline
   reactor test suite (41 tests, including dependency/concurrency lifecycle)
   passes unchanged against the same code. The pre-12-31 flow differed for a
   simple reason: operators then registered work through
   `reactor-cli register`; afterwards they used the documented direct-intake
   and unified-CLI paths.

The deep cause is architectural, not operational: enforcement existed only
*upstream* of intake, while every documented entry point published *into* or
*past* intake. Enforcement machinery that work never traverses is decorative.

### Fix implemented (builder implementation claim, pending audit)

- `factory pitch submit` now publishes `reactor.work_registered` (routing
  frontmatter required, `--dependency` repeatable) — never `pitch.approved`.
- The ingestion API (`POST /v1/pitch-approvals`) now constructs a
  registration whose routing is derived mechanically from the pitch text's
  routing frontmatter; unrouted pitch text is a loud 422
  (`request-pitch-unrouted`). The legacy `pitch.approved` direct publication
  path is gone.
- `event_cli publish` / `publish-file` fail closed with a steering usage
  error on any direct `intake.submitted` publication, before any publisher
  construction. The reactor is the sole legitimate intake producer.
- Reactor silent-death hardening, inside existing fact machinery:
  - any `intake.submitted` fact observed on the bus whose causal chain
    contains no reactor release produces exactly one
    `human_intervention.requested` escalation fact caused by the bypassing
    intake — bypass is loud, never silently absorbed;
  - the reactor emits contract-valid `ai_factory.liveness.heartbeat.v1`
    facts (subject `liveness/reactor`) on a bounded cadence, so reactor
    silence is itself observable on the bus instead of silent.
- Regression proof: offline six-chain same-repository batch serialization
  tests replicating the 2027-01-01 Sudoku reference scenario — chain two
  never releases while chain one is non-terminal; the batch serializes
  strictly in first-come-first-served order; no loss, duplication, or
  reordering. Plus focused tests: non-terminal mid-chain facts do not free
  the slot; bypass escalation is causally anchored, contract-valid, and
  idempotent; reactor-released intakes are never escalated; heartbeat is
  contract-valid, cadence-bounded, and failure-tolerant.

### Contract evolution

No fact shape changed. The escalation reuses the existing
`human_intervention.requested.v1` contract; the heartbeat reuses the existing
`liveness.heartbeat.v1` contract (payload fields are contract-valid for the
reactor component); registrations use the pre-existing
`reactor.work_registered.v1` contract. No new event types were invented.

### Ambiguity resolutions (surfaced per working instructions)

- "No bypass path may remain open" was implemented at entry-point level:
  the generic event SDK stays domain-agnostic because it is also the
  reactor's own publication machinery, but both documented operator entry
  points now register or fail closed, and the reactor escalates any residual
  bypass fact reaching the bus — bypass is impossible through documented
  paths and loud through undocumented ones.
- The ingestion API keeps its endpoint shape but the published fact type is
  now `reactor.work_registered.v1`; the pitch text must carry routing
  frontmatter. The MP-05/06 direct `pitch.approved` semantic is retired.
- Gatekeeper re-entry after a negative verdict is now a new registration of
  sharpened work text; the old documented causal re-entry intake publication
  is retired with the direct-intake path itself.
- The dependency system "equally bypassed" clause: no dependency semantics
  were changed (explicitly out of scope); enforcement follows automatically
  once all intake traverses registration.

## Implications

- Enforcement now exists structurally, not by operator discipline: the only
  way work enters the gatekeeper chain is through a reactor release.
- Operators re-submitting sharpened work after a negative verdict register
  again; dependency chaining is available through `--dependency` at
  registration time.
- Any future SDK or tool that publishes `intake.submitted` directly will be
  surfaced as a loud intervention within minutes, not discovered weeks later
  through branch-aging damage.

## Evidence

- Bus-order/timestamp facts as quoted in the approved pitch (operator-verified
  2027-01-02).
- `git log`: unified CLI merge `0f4f876` (2027-01-01T18:02-03:00) predates the
  six-chain batch (21:21–21:31Z); concurrency-limit machinery merge `3c956b2`
  (PR #29) same day — enforcement merged but never traversed.
- `./validate.sh`: 914 tests green offline (Python-level network access
  hard-disabled), including the new batch-serialization regression tests,
  bypass-escalation tests, heartbeat tests, entry-point blocking tests, and
  updated ingestion/factory-CLI registration tests.
- Real-bus dogfooding evidence (fresh submission producing registration +
  release + intake in its causal chain) is delegated to the post-merge
  operational verification, since the builder working copy has no broker
  credentials; the harness evidence class already exists for the smoke topic
  (`scripts/events/mp28_reactor_harness.py`).
