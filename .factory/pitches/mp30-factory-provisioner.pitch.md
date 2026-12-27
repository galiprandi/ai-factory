# Pitch: MP-30 — factory provisioner: desired-state permanent actors and control-plane inventory

## 1. Validated final objective

The factory gains a deterministic **Provisioner** control-plane service that keeps declared permanent actors running without operator custody. The architect declares desired permanent actors through additive bus events; the Provisioner reconciles that desired state against Docker reality — creating, starting, supervising, and removing managed containers — and publishes instance lifecycle facts back to the bus. The MP-28 Reactor, packaged as a container image, becomes the first managed permanent actor. A rich read-only inventory surface lets the operator observe desired state, live instances, health, and unmanaged factory components.

This is a factory capability increment. It does not change ephemeral actor scheduling, does not modify the dispatcher, and does not introduce any stochastic judgment into infrastructure management.

## 2. Problem and evidence

Today every persistent factory component is operator-custodied improvisation:

- The dispatcher runs because an operator started it manually; a transient watcher shell script (`.factory/dispatcher-state/stress-mobile/watch-dispatcher.sh`, now a user systemd service) is an admitted scaffold, journaled as such.
- The MP-28 Reactor is merged factory code that **nobody runs**: it is a host venv process (`scripts/events/reactor_cli.py run`) with a documented exactly-one-instance invariant and no supervision, packaging, or lifecycle management at all.
- Future permanent actors already shaped or envisioned — credential broker, webhook connectors, dashboard projections — would each add another orphaned manual process.
- The user-approved vision (journal `20261226-114926Z-decision-control-plane-provisioning-vision.md`) directs evolving factory infrastructure toward desired-state provisioning with a vocabulary that separates **asset** (versioned package plus declared contract), **enabled actor type**, and **actor instance**.

User shaping decisions for this pitch:

1. v1 scope: one permanent actor (the Reactor) managed end-to-end, plus rich read-only inventory of factory components.
2. Desired state is declared through the event bus (user direction: "el bus sería lo óptimo"); asset definitions remain versioned in the repository.
3. A minimal asset contract enters this MP even though only internal actors satisfy it, seeding the future gallery and dynamic capability manifest.
4. The Provisioner is a separate core process, not a module inside the dispatcher. Rationale (integrity): shared fate would let dispatcher failure paths — the 26 MB checkpoint serialization stall of journal `20261226-231200Z` is fresh evidence — also kill infrastructure supervision. A separate Provisioner can eventually supervise even the dispatcher itself; bootstrap terminates at systemd/operator, which is unavoidable and correct.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **Desired-topology bus contracts**: additive event contracts declare and retract desired permanent actors. A declaration references a repository-registered asset by identity and pinned version, and carries the runtime configuration the asset contract declares as required (for the Reactor: topic and bootstrap servers class, never secret values). Invalid declarations — unknown asset, malformed config, contract violation — are rejected loudly as visible facts, never silently ignored.
2. **Minimal asset contract**: a versioned repository artifact declares, per asset: identity, human description, image build/reference, event types consumed, event types emitted, required configuration keys, resource needs, and lifecycle class (`permanent`). Contract validity and architectural enablement remain distinct judgments; this MP only requires the contract artifact and its validation, not a community gallery.
3. **Reactor container packaging**: the MP-28 Reactor is packaged as a pinned container image satisfying its asset contract. Functional behavior of the Reactor itself is unchanged.
4. **Desired-state reconciliation**: the Provisioner consumes the bus, builds a rebuildable desired-state projection, and converges Docker reality toward it: declared and enabled actor → exactly one managed container running; retracted actor → managed container stopped and removed. Reconciliation is continuous and also triggered by relevant bus facts; it never depends on having seen every event live (replay reconstruction).
5. **Singleton enforcement**: exactly one instance of a declared actor runs per topic scope. Scan-then-act is not atomic across independent processes, so exactly one Provisioner instance may run against a given topic — mirroring the Reactor invariant. Foreign or manually created containers are never adopted; if a conflicting unmanaged container occupies the actor's identity, the Provisioner reports a visible degraded/blocked fact instead of mutating it.
6. **Lifecycle supervision**: a managed container that exits is restarted with bounded backoff; crash-looping or unstartable actors surface as degraded visible facts after a bounded number of attempts — never infinite tight restart loops, never silent eternal failure.
7. **Instance lifecycle facts**: provisioner actions and instance states (reconcile started/completed, instance created/started/healthy/degraded/stopped/removed/blocked) are published as bus facts caused by the triggering declaration/retraction or reconciliation trigger, so inventory truth is bus-derived and the future dashboard can consume them without new contracts.
8. **Rich read-only inventory surface**: an operator CLI/projection answers, for the factory: desired actors and their declarations; live managed instances with state, health, restart counts, image version, and since-when; unmatched desired state (declared but not running); unmanaged factory-relevant Docker containers and images (including ephemeral job containers and the dispatcher's infrastructure footprint) discovered read-only by label/prefix; and recent reconciliation history. Inventory of unmanaged components may be a live read-only scan; managed-actor truth must be bus-derived.
9. **Restart and crash idempotence**: after Provisioner restart or crash, bus replay plus live Docker scan reconstructs state; no duplicate instances, no repeated already-applied mutations, no adoption of foreign containers. In-flight ambiguity fails closed toward visible degraded facts, never toward mutation of what it does not own.
10. **Upgrade by redeclaration**: changing the pinned asset version in a new declaration reconciles to container replacement (stop/remove old, create/start new) through the same mechanism; no special upgrade machinery in v1.
11. **No secrets in v1**: the Provisioner injects no credentials into managed actors. The Reactor needs none. Configuration values are non-secret operational parameters only.
12. **Validation harness**: offline tests plus real-Docker isolated evidence prove: declare → running container; retract → removed; container killed externally → restarted bounded; provisioner restart mid-life → no duplication, correct convergence; conflicting foreign container → blocked/degraded fact, no mutation; redeclaration with new version → replacement.
13. Regression: `./validate.sh` green; existing contracts, dispatcher, gatekeeper, builder, auditor, merger, and Reactor semantics remain compatible; no modification of Redpanda/Coolify infrastructure.

## 4. High-level conceptual solution

The Provisioner is deterministic mechanical infrastructure — a reconciler, not an agent. Its internal model separates four concepts: the repository-versioned asset registry entries, the bus-declared desired topology, the bus-derived instance lifecycle history, and live Docker reality. Each reconciliation pass compares desired against actual and emits the minimal corrective mutation set plus the corresponding bus facts. The bus remains historical truth for both declarations and lifecycle; local state is a rebuildable cache.

The Provisioner deliberately does not generalize into a workflow engine, a deployment pipeline, or a container orchestrator clone. It manages exactly one lifecycle class — permanent singleton actors — with the narrowest mutation set that satisfies the objective.

## 5. Included scope

- New additive event contracts for desired-topology declaration/retraction, declaration acceptance/rejection, and instance lifecycle facts.
- Minimal asset contract schema, validation, and the first conforming asset definitions for internal actors (at minimum the Reactor).
- Reactor container image packaging (pinned, reproducible build) preserving MP-28 behavior.
- Provisioner service implementation, configuration, operator CLI/runbook documentation, inventory query surface.
- Bounded restart/backoff supervision, foreign-container safety, singleton enforcement, idempotent restart reconciliation.
- Offline tests and real-Docker isolated harness evidence.
- README and contract documentation updates.

## 6. No-gos

- No management of the dispatcher itself as a managed actor in v1; the watcher scaffold remains meanwhile (its elimination is a visible future increment).
- No credential broker, no secret injection, no mediated credential delivery.
- No Coolify or Kubernetes backend mutation; Docker is the only substrate in v1. Design must not preclude later backends.
- No modification of dispatcher internals, ephemeral job scheduling, or actor-catalog semantics for ephemeral actors.
- No stochastic/LLM judgment anywhere in provisioning, health assessment, or reconciliation.
- No adoption, mutation, stopping, or removal of containers the Provisioner did not create, even if they look factory-related.
- No unbounded restart loops, no rescue/self-healing heroics beyond bounded restart plus visible degradation.
- No UI, dashboard, or graph visualization; inventory is a CLI/projection surface in v1.
- No self-provisioning: the Provisioner does not install, upgrade, or restart itself.
- No webhook/notification actor implementations; the general mechanism must not preclude them.
- No changes to Redpanda/Coolify infrastructure.

## 7. Critical constraints

- The Provisioner is bootstrap-critical infrastructure: it is the only component besides the dispatcher with Docker mutation authority, and the only one mutating permanent-actor lifecycles. Its own lifecycle is operator/systemd-custodied in v1, and that custody must be documented as deliberately irreducible root, not forgotten scaffolding.
- Managed containers must be mechanically distinguishable (labels/naming) so foreign-container safety is enforceable.
- Exactly one Provisioner instance per topic; the runbook must state this invariant as loudly as the Reactor's.
- Declaration events are immutable facts; desired state is the replay-derived latest-declaration-wins projection. Retraction is a fact, not deletion.
- Image references in declarations must be pinned; no floating tags as desired truth.
- Because CloudEvents causation is singular, reconciliation triggered by multiple inputs records join evidence in payload data.
- Public repository hygiene and existing validation discipline apply.

## 8. Builder freedoms

- Exact event type names, payload field names, asset contract schema details, and lifecycle fact granularity within the behaviors above.
- Whether reconciliation is polling-triggered, event-triggered, or hybrid, provided convergence and idempotence semantics hold.
- Internal projection storage, CLI command names, inventory output formatting.
- Reactor image build mechanics, provided the result is pinned and reproducible.
- Backoff parameters, provided boundedness is real.
- Test fixture design, provided the required behavior cells are genuinely exercised.

## 9. Rabbit holes and risks

- Do not design the future gallery, dynamic capability manifest, dashboard, or credential broker beyond keeping the model compatible; they are separate shaped increments.
- Do not attempt generalized multi-replica or multi-instance actors; singleton permanents only.
- Docker restart-policy edge cases and container death detection are a known swamp: prefer simple, observable mechanisms over cleverness.
- The adopt-vs-refuse decision for pre-existing manually run Reactors is deliberately conservative (refuse, report blocked). Do not expand it.
- Image build reproducibility inside this repository's validation discipline must not require network access at validate time.

## 10. Empirical done criteria

Done means all of these are observable in implementation evidence:

1. Real-Docker evidence: a valid Reactor declaration published to an isolated topic results in exactly one running Reactor container; bus facts show acceptance, creation, start, and healthy state in causal order.
2. Evidence: killing that container externally leads to bounded automatic restart and corresponding lifecycle facts.
3. Evidence: retracting the declaration stops and removes the container, with facts recorded.
4. Evidence: restarting the Provisioner process mid-life produces no duplicate container and no repeated mutations after replay reconciliation.
5. Evidence: a manually created conflicting container produces a blocked/degraded fact and zero mutations against it.
6. Evidence: redeclaration with a new pinned version replaces the container.
7. Evidence: invalid declarations (unknown asset, bad config) produce loud rejection facts and no Docker mutation.
8. Operator inventory output shows desired/live/unmanaged state consistent with reality.
9. `./validate.sh` passes with the new offline tests included.

## 11. Shaper recommendation: BET

Evidence read and verified:

- MP-28 Reactor implementation exists on `origin/main` (`ai_factory_runtime/reactor.py`, `scripts/events/reactor_cli.py`, merged PR #4) as an unsupervised host venv process — the exact custody gap this pitch closes.
- Dispatcher custody today is an admitted watcher scaffold (`.factory/dispatcher-state/stress-mobile/watch-dispatcher.sh`).
- Dispatcher failure-path stall evidence (journal `20261226-231200Z`) validates the separate-process integrity decision.
- User-approved vision journals: `20261226-114926Z` (control-plane provisioning), `20261226-072806Z` (reactor vision), `20261226-073101Z` (instance lifecycle visibility).

Strong objections considered:

- Shared-process deployment was the user's original conception; the separate-process decision is justified by shared-fate evidence and was explicitly delegated.
- Foreign-container conservatism adds slight operational friction but protects the mutation boundary; delegated and confirmed conservative.
- The provisioner introduces a second Docker-mutating component; the asset allowlist plus pinned images plus narrow mutation set bound that risk.

Residual risks:

- Docker death-detection and restart-policy edge cases may produce imperfect supervision in corner cases; boundedness plus visible degradation is the mitigation.
- Bus-declared desired state means topology reconfiguration authority equals bus-write authority; acceptable in the current controlled single-factory environment and must be revisited when multi-actor gallery work introduces less-trusted assets.

Condition that would change this recommendation: evidence that containerized permanent actors cannot satisfy the exactly-one-instance invariant through mechanical labels/naming, or user redirection toward shared-process deployment.
