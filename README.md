# AI Factory

The AI factory is a laboratory for autonomous software delivery: source-agnostic work submissions enter through an intake gatekeeper, are built by ephemeral containerized agents, independently audited, and merged through a deterministic machinery layer — with Kafka as the causal truth of everything that happened.

## Current architecture in one paragraph

Work is published to a single-partition Kafka/Redpanda topic as CloudEvents conforming to the contracts in [`contracts/events/`](contracts/events/README.md). A deterministic control plane (Reactor for dependency gating, Provisioner for permanent-actor custody) and an execution plane (a singleton persistent Dispatcher launching ephemeral non-privileged ACP agent containers) consume those facts. Semantic judgment exists only inside agent containers; every deterministic component stays mechanical. Credentials never enter agent containers — the credentialed GitHub adapter is the only component that ever touches the PAT. Operator cancellation truthfully withdraws in-flight work at defined machinery boundaries, and a liveness supervisor makes factory silence mechanically detectable. Correction behavior is budgeted by class: semantic audit rejects are bounded to 2 correction cycles per chain, while purely mechanical merge-conflict staleness first attempts a deterministic agent-free branch reconciliation, is bounded to 4 correction cycles, and receives exactly one automatic re-dispatch of the original pitch before any human escalation. Full detail: [`docs/architecture.md`](docs/architecture.md).

## Operating the factory

Operator commands — image build, credential materialization, dispatcher/reactor/liveness execution, intake submission, cancellation, and broken-machinery recovery — live in [`docs/operations.md`](docs/operations.md).

## Quick validation

Offline validation (no broker, no Docker, no network):

```sh
./validate.sh
```

## Documentation map

- [`docs/architecture.md`](docs/architecture.md) — present-tense system architecture: bus, contracts, control plane, execution plane, trust boundary, cancellation, liveness.
- [`docs/operations.md`](docs/operations.md) — current operator commands and recovery procedures.
- [`docs/milestones.md`](docs/milestones.md) — **historical** per-milestone record (MP-01 through MP-32); reference, not current operating truth.
- [`AGENTS.md`](AGENTS.md) — repository roles and required workflow (Shaper / Builder / Auditor).
- [`ADR.md`](ADR.md) — durable cross-cutting architectural decisions.
- [`ECONOMICS.md`](ECONOMICS.md) — factory unit economics and delivery performance report.
- [`contracts/events/README.md`](contracts/events/README.md) — event contract catalog; machine-readable registry at `contracts/events/registry/event-types.v1.json`.
- [`contracts/actors/actor-catalog.v1.json`](contracts/actors/actor-catalog.v1.json) — canonical operational actor catalog.
- [`.factory/journal/`](.factory/journal/) — append-only experiment journal: the continuous memory of the project.
