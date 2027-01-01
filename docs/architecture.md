# Architecture (present tense)

This document describes the AI factory as it exists today. Historical evolution per milestone lives in [`milestones.md`](milestones.md).

## Event bus: single source of causal truth

All factory coordination flows through a Kafka-compatible broker (Redpanda) as structured CloudEvents JSON. Kafka is the truth: every projection, local store, or checkpoint anywhere in the system is a rebuildable cache, never a source. Every fact carries causation and correlation identifiers, so the complete causal lineage of any work item is reconstructible from the bus alone.

**Single-partition invariant (critical):** terminality ordering across the bus is exact only because the approved intake topics are single-partition. Kafka has no cross-partition total order, so "resolution later than verdict" would stop being a causal witness if intake facts were spread across partitions. The dispatcher startup check fails closed unless the configured topic metadata is exactly partition `[0]`. Do not repartition `ai-factory.events.v1` and do not use a multi-partition smoke topic for intake validation.

The operational topic is `ai-factory.events.v1`; `ai-factory.smoke.v1` is the isolated topic for harnesses and validation runs.

## Event contracts

Event types are strict versioned contracts under [`contracts/events/`](../contracts/events/README.md), with the machine-readable registry at [`contracts/events/registry/event-types.v1.json`](../contracts/events/registry/event-types.v1.json). The registry is the canonical source; no prose document duplicates it. The reusable Python SDK in `ai_factory_events/` constructs, validates, and publishes conforming events. Fixture-only offline validation lives in `contracts/events/validate_fixtures.py`.

## Planes

### Control plane — Reactor

The Reactor is persistent deterministic mechanical infrastructure: a rules engine, not an agent. Work registered through `ai_factory.reactor.work_registered.v1` is held outside the intake path until every declared dependency (other registration UUIDs) reaches terminal `merge.completed` on the bus — conjunctive `all_of` semantics with eternal holds as legal, visible states. Loud rejection facts cover unknown dependencies, self-dependency, and cycles. When satisfied, the Reactor publishes `reactor.work_released` followed by `intake.submitted` caused by the release, so released work stays rooted in its own registration's correlation chain. There is no LLM, no stochastic judgment, no timeouts, no rescue policies, and no arbitrary external side effects. State is a rebuildable projection; restart/replay reconciliation scans the bus before any publication, so ordinary restarts cannot duplicate releases or intake submissions.

### Control plane — Provisioner

The Provisioner is a desired-state control-plane service that keeps declared permanent actors (first: the Reactor, packaged under `actors/reactor/`) running without operator custody. Desired topology is declared through additive `ai_factory.provisioner.*` bus events referencing versioned assets under [`contracts/assets/`](../contracts/assets/); the Provisioner reconciles Docker reality toward it (create, start, bounded-backoff restart supervision, stop, remove) and publishes instance lifecycle facts back to the bus. Managed containers are mechanically distinguishable by deterministic name (`ai-factory-actor-<type>`) and labels; foreign containers are never adopted, mutated, stopped, or removed — a conflicting unmanaged container produces a visible `instance_blocked` fact and zero mutations. The Provisioner is bootstrap-critical: nothing inside the factory can provision the Provisioner itself; its custody is deliberately irreducible operator/systemd responsibility.

### Execution plane — Dispatcher

The Dispatcher is a persistent one-job-at-a-time service that reacts to bus facts by launching ephemeral, non-privileged ACP (Agent Client Protocol) container jobs. It reacts to `pitch.approved` (builder), `implementation.completed` (auditor), `audit.completed` (merger/correction loop), and `intake.submitted` (gatekeeper). Completion facts are verified against the bus; retries are bounded with escalation through the human-intervention contract. Crash recovery is checkpoint-first: once the terminal ACP prompt response is captured, restart recovery resumes mechanical registration/delivery steps rather than rerunning the agent.

**Singleton invariant (critical):** run exactly one active dispatcher process — and exactly one active Reactor and Provisioner — for a given event topic. Scan-then-publish is not atomic across independent processes, and consumer-group membership is not a correctness proof. Concurrent dispatchers against the same topic are unsupported; use isolated topics for independent harness runs.

## Actors

The canonical operational actor catalog is [`contracts/actors/actor-catalog.v1.json`](../contracts/actors/actor-catalog.v1.json) — no prose document duplicates its entries. The current default catalog selects goose-harness actors (`builder.goose.v1`, `auditor.goose.v1`, `merger.goose.v1`, `gatekeeper.goose.v1`) sharing the pinned `ai-factory-goose-acp` image and one deploy-selected model. Alternative and fallback catalogs (Devin, agy, OpenCode, pi-acp) exist alongside as deploy-time data; harness selection is performed by starting the dispatcher with the intended catalog file. Runtime core contains no harness-named branching. Actor roles:

- **Gatekeeper** — judges only buildability of intake submissions against real repository state (never intention, value, or priority); positive verdicts mechanically transpose exactly one `pitch.approved`.
- **Builder** — implements the approved pitch in a credential-free workdir.
- **Auditor** — independently evaluates delivered work against the original pitch, including executing code inside its sandbox.
- **Merger** — the factory's last auditor: merges only when both semantic audit pass and green repository-owned checks hold for the same commit in the same causal chain, arbitrating simple-safe versus escalation.

## Pipeline

`intake.submitted` → gatekeeper verdict → `pitch.approved` → builder → `implementation.completed` → auditor → `audit.completed` → merger → `merge.completed` (or bounded correction loop on the same branch/PR, or exactly-once human escalation). Validation is repository-owned: the factory gains no validation infrastructure; the target repository validates itself through its own CI and the factory consumes GitHub Actions workflow-run results through the credentialed adapter. Correction budgets are class-separated: chains carrying a semantic audit reject are bounded to 2 correction cycles, while chains driven exclusively by mechanical merge-conflict feedback are bounded to 4 correction cycles plus exactly one automatic re-dispatch of the original triggering pitch before escalation. Before any merge-conflict correction cycle, the merger deterministically attempts a purely mechanical reconciliation — merging the current base branch into the delivery branch inside an ephemeral workdir, with no agent involvement and no history rewriting — so pure branch aging caused by sibling chains merging meanwhile never consumes a model cycle.

## Trust boundary

Credentials never enter agent containers. The GitHub adapter in `ai_factory_github/` is the factory's only credentialed component — the sole toucher of the GitHub PAT — and is deliberately small, passive, deterministic, and auditable: clone into credential-free ephemeral workdirs, deterministic diff inspection, push, open pull request, merge. It implements no force-push, no history mutation, no bus coupling. Agent workdirs are credential-free by construction, with the actor identity preconfigured. Authentication material needed inside agent containers is catalog-declared as host paths, bind-mounted read-only, never stored in the repository, and redacted before job evidence is persisted.

## Observability

Actor completion facts carry raw pass-through ACP session metadata verbatim inline per ADR-001 (unvalidated, unnormalized; content streams never). A persistent SQLite projection (`ai_factory_events/operational.py`) consumes the bus into queryable operational state, verifies overlap byte-for-byte against bus truth, and fails closed on divergence. Actor topology is inferred purely from bus evidence — there is no hardcoded pipeline diagram anywhere. In-flight visibility is honestly bounded: running actors emit no intermediate bus facts, so mid-job state is terminal-completion-only.

## Cancellation boundaries

Operators withdraw work through the `work_cancellation.requested` fact keyed by work identifier (intake submission id, chain correlation root, or reactor registration id), accepted only from operator-identity actors. Cancellation is idempotent and irreversible, and is honored at defined machinery boundaries only: a cancelled trigger never launches (`pre-launch`); a cancelled chain does not continue after the running job completes its boundary (`chain-progression`); a cancelled registration is never released (`reactor-release`). Running jobs are never killed mid-execution. Cancellation stops propagation, never history: merged work stays merged and no published fact is ever edited or negated. The machinery-applied terminal fact `work_cancellation.applied` records the boundary at which the withdrawal was honored and, in its v2 payload, what the machinery did about the chain's delivery pull request: when a delivery PR causally linked to the cancelled chain exists, the credentialed GitHub adapter closes it (or, if closing is impossible, comments the cancellation reference on it); when none exists yet, the fact records `none-existed`. The integration cleanup is limited to closing or commenting the chain's own delivery PR — never force-pushes, never deletes branches, never touches other chains' or human-authored pull requests.

## Liveness supervision

The dispatcher emits a periodic liveness heartbeat through two independent paths — a contract-valid `ai_factory.liveness.heartbeat.v1` bus event and a local atomic state file (`.factory/dispatcher-state/heartbeat.json`) — in both idle and busy states. A persistent liveness supervisor watches the local file on a bounded staleness window and alerts the operator through the human-intervention contract with per-episode dedup: exactly one intervention request per silence episode, exactly one resolution when heartbeats resume. Detection and alerting only — the supervisor never restarts, kills, or otherwise remediates anything. Silence is observable evidence of factory death; mere lack of work is not silence, because an idle-but-healthy factory heartbeats normally.

## Self-modification posture

The factory operates on this repository itself in regime, but never self-heals: if a self-merge breaks the machinery, the operator is always the recovery agent (see [`operations.md`](operations.md)). During self-modification the running local machinery is never silently mutated in place — remote-main advancement is pulled only at explicit operator sync points with no job container active.
