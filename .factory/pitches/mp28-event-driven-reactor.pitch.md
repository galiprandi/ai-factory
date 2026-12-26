# Pitch: MP-28 — event-driven Reactor: dependency-aware work release through a general deterministic automation core

## 1. Validated final objective

The factory gains a new deterministic control-plane service, the **Reactor**, that holds submitted work outside the intake path until declared dependencies have been satisfied, then releases that work into the existing intake chain. Dependency release is the first use case of a deliberately general event-driven automation core: declarative triggers and typed actions are first-class implementation concepts, but the first exposed action is only the publication of an intake submission.

The Reactor is not a stochastic agent and not a one-off dependency valve. It is persistent, mechanical, event-driven infrastructure. It must not modify or contaminate the existing intake, gatekeeper, builder, auditor, merger, or dispatcher semantics.

## 2. Problem and evidence

The stress round proved that dependent work currently depends on operator memory and manual pacing. The intake gatekeeper correctly rejected premature work whose dependencies were absent, but re-entry required human custody. The operator pacer prototyped the right architectural shape: retain work outside the bus intake path and publish it only when the release condition is true. That prototype validated the need and the broad mechanism, but it is external operator tooling, not factory infrastructure.

The user-approved shaping decisions are:

- dependencies are declared by real work IDs in v1; batch aliases are future convenience;
- if a dependency-satisfying event already happened before registration, the dependency is born satisfied;
- if the satisfying event never happens, dependent work remains held indefinitely — that is a PM problem, not a factory rescue policy;
- all held/released work must be visible;
- the implementation should be architected as a general event-driven automation engine, while implementing only the narrow dependency-release slice first;
- webhooks, notifications, dynamic actor manifests, dashboard/graph visualization, and actor galleries are future increments, not this MP.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **Work registration contract**: a new additive event contract records work registration before intake. The payload carries the same work/routing fields required by `intake.submitted` plus a strict list of zero or more dependency work IDs. Registration IDs are the dependency currency in v1.
2. **Dependency validation**: at registration evaluation, every referenced work ID must already exist as a registration known to the Reactor. Unknown IDs, self-dependencies, and dependency cycles are rejected loudly as invalid registrations. They never become silent eternal holds.
3. **Held work outside intake**: work with unsatisfied dependencies is retained by the Reactor. It does not publish `intake.submitted` and therefore cannot block or alter the serial dispatcher consumption path.
4. **Historical plus live satisfaction**: the Reactor rebuilds/uses bus-derived state. If a dependency is already terminally merged when the dependent work is registered, it is immediately satisfied. Otherwise the Reactor waits for future merge facts.
5. **Conjunctive dependencies**: multiple dependencies are supported with `all_of` semantics. The v1 dependency meaning is specifically “the referenced work has reached terminal merge completion”; users do not need to know low-level event type names.
6. **Release into existing intake**: once all dependencies are satisfied, the Reactor publishes a contract-valid `intake.submitted` event carrying the registered title, work text, target repository, and base branch. That submission enters the current gatekeeper → builder → auditor → merger chain unchanged.
7. **Causal identity preserved**: the downstream chain of released work must remain correlatable to that work's registration. Because CloudEvents causation has only one direct cause and dependency release can be a join of multiple trigger events, satisfying trigger event IDs belong in the release fact payload. Release/submission chaining must preserve the dependent work registration as the root correlation for the released work, never accidentally adopt one dependency's correlation.
8. **Immutable visibility facts**: registration acceptance/rejection, held state, release, and release-triggering evidence are visible as bus facts or through a projection directly derived from bus facts. The operator can query which works are registered, held, released, rejected, waiting on which dependencies, since when, and which intake submission was emitted.
9. **Restart and replay idempotence**: local state is a rebuildable cache, never truth. After process restart, crash, or consumer replay, the Reactor must not duplicate an intake submission for the same release. Ambiguous publication windows must reconcile against bus reality before doing new work.
10. **General core, narrow exposure**: rules/triggers/actions are first-class internal abstractions designed for future event patterns and typed actions. The v1 public surface exposes dependency-generated rules only; no arbitrary custom rule API and no arbitrary event emission.
11. **Persistent deterministic service**: the implementation runs as a normal deterministic service/CLI process, not as an ephemeral ACP agent. Exactly one active Reactor instance may run against a given topic because scan-then-publish is not atomic across independent instances.
12. **Validation harness**: offline tests plus a real-broker isolated-topic harness prove the dependency lifecycle without triggering downstream production construction.
13. Regression: `./validate.sh` green; existing contracts and actors remain compatible; no modification of Redpanda service configuration; no perturbation of dispatcher/gatekeeper/builder/auditor/merger behavior.

## 4. High-level conceptual solution

The Reactor is a valve outside the intake path, generalized into an event-driven rules core. It consumes the event bus, maintains a rebuildable projection of registered work and dependency satisfaction, and publishes release facts plus intake submissions when declarative rules fire. The bus remains historical truth. The existing chain downstream of `intake.submitted` remains untouched.

This is deliberately not a workflow engine inside the dispatcher. Held work never enters the dispatcher's ordered consumption path, so waiting work cannot freeze unrelated factory work.

## 5. Included scope

- New additive event contracts needed for registration and Reactor lifecycle visibility.
- Reactor service implementation, configuration, operator CLI/runbook documentation.
- Dependency validation, cycle detection, historical/live satisfaction, release publication, idempotent restart reconciliation.
- Minimal operator query surface for held/released/rejected state.
- Offline test coverage and isolated real-broker harness evidence.
- README and contract documentation updates.

## 6. No-gos

- No LLM, stochastic judgment, semantic interpretation, or product prioritization in the Reactor.
- No modification of existing dispatcher/gatekeeper/builder/auditor/merger behavior to accommodate the Reactor.
- No dependency timeouts, rescue policies, cascading abandonment, or automatic re-shaping. Eternal hold is legal and visible.
- No batch aliases or batch atomic registration in v1.
- No arbitrary user code, direct webhook execution, direct notifications, or external side effects. Future external effects must be mediated by semantic request events and specialized connector actors.
- No arbitrary custom automation-rule authoring surface in v1.
- No dynamic actor manifest, actor gallery, dashboard, graph UI, heartbeat system, or broken-path architecture validator in this MP.
- No changes to intake semantics: `intake.submitted` still means work ready for immediate gatekeeper judgment.
- No broker/topic repartitioning or reliance on cross-partition ordering.
- No secrets in the repository, logs, evidence, or event payloads.

## 7. Critical constraints

- Event contracts are additive and immutable once published; follow the existing contract/registry/fixture discipline.
- Registration events and Reactor facts must use correct CloudEvents causal/correlation mechanics. In particular, a dependency join cannot be represented as multiple causation IDs, so trigger evidence must be explicit payload data where needed.
- The normal correlation pattern is: registration is the root fact for its work; release facts are caused by that registration and carry satisfying trigger event IDs as payload evidence; the emitted intake submission is caused by the release. This preserves the dependent work identity downstream while honestly representing that a dependency join has no single causal parent.
- The Reactor must be operable against the operational topic and an isolated smoke topic for harness evidence.
- The service must fail closed on malformed/unsupported rule or registration data.
- Every externally visible claim must be traceable to bus facts or reproducible harness artifacts.
- Public repository hygiene and existing validation discipline apply.

## 8. Builder freedoms

- Exact event type names, schema field names, and payload layouts within the semantic requirements above.
- Internal rule/trigger/action representation, provided it is genuinely extensible rather than hardcoded dependency special-casing.
- Persistence/projection implementation, provided Kafka remains truth and local state is disposable/rebuildable.
- CLI shape and harness implementation details.
- Whether registration validation and projection querying share a service module or separate small modules.

## 9. Rabbit holes and unknowns

- Correlation preservation is subtle: a naive release caused by a dependency merge can accidentally place the released work in the dependency's correlation chain. The implementation must explicitly design against that.
- Publication ambiguity after broker acknowledgment failure can duplicate facts unless reconciliation scans the bus before acting.
- Replay order and historical reconstruction must be exact on the single-partition operational topic. Multi-partition ordering is out of scope.
- Terminal merge detection must use the factory's causal/correlation reality rather than repository state guesses.
- Cycle detection can only use registrations visible in bus order; future batch aliases are deliberately absent, so forward references are invalid rather than deferred.
- A zero-dependency registration should normally release immediately, but the exact transaction/order boundary between acceptance and release must be deterministic and test-covered.

## 10. Empirical done and acceptable evidence

Done is empirically proven when all of the following are true:

- `./validate.sh` passes.
- Contract fixtures cover valid and invalid registration/Reactor payloads, including unknown dependency shape, self dependency, malformed IDs, and unknown fields.
- Offline tests prove:
  - zero-dependency registration releases;
  - single dependency holds until merge;
  - already merged dependency is born satisfied;
  - multiple dependencies use conjunctive semantics;
  - unknown IDs, self-dependencies, and cycles reject loudly;
  - restart/replay does not duplicate release or intake publication;
  - correlation identity of released work remains rooted in that work's registration.
- A real-broker harness on an isolated approved topic demonstrates at minimum:
  1. dependency `B -> A` registered and held;
  2. no intake submission for `B` before `A`'s terminal merge fact;
  3. after the terminal merge fact, exactly one release and exactly one intake submission for `B`;
  4. a second registration depending on an already merged work releases without waiting;
  5. invalid dependency registration is visibly rejected;
  6. service restart/replay does not duplicate the intake submission.
- The harness never triggers production construction; use of the isolated smoke topic or equivalent isolation is explicit in evidence.
- Operator documentation shows how to register work, inspect held/released state, run exactly one Reactor, and interpret idempotence/singleton constraints.
- Evidence identifies any semantic gap honestly rather than claiming dashboard/manifest/general-rule capabilities that are out of scope.

## 11. Rejection criteria

Audit rejects if: the Reactor uses an LLM or stochastic judgment; held work enters intake before dependencies are satisfied; historical satisfaction is ignored; multiple dependencies use `any` instead of `all`; invalid references become silent eternal holds; intake semantics or downstream actors are modified; duplicate intake submissions can be produced by ordinary restart/replay; release correlation adopts a dependency's chain instead of the dependent work's registration; state visibility is only local and not reconstructible from bus facts; arbitrary external side effects are implemented; validation evidence is merely offline mocks without the required real-broker isolated harness; dashboard/manifest future scope is masqueraded as implemented; or regression validation fails.

## 12. Shaper recommendation

State: **BET**

Evidence read or verified:

- Stress-round findings and recovery journal entries documenting dependency rejection, manual re-entry, pacer behavior, and merge collisions.
- Journal entries recording the event-driven Reactor vision, product boundaries, actor lifecycle visibility, and layered dashboard direction.
- Existing intake/event contract discipline, MP-25 intake behavior, correlation propagation, and singleton scan-then-publish constraints.

Strong objections:

- This adds a second persistent control-plane consumer to the operational architecture, increasing operational complexity.
- The causal identity requirements are subtle enough that implementation ambiguity must stop rather than improvise.
- A narrow v1 may look like a dependency valve despite the general core; the audit must distinguish architectural extensibility from merely renaming a special case.

Residual risks:

- Real operational use may reveal additional dependency representations needed by external connectors.
- Merge-terminal detection depends on current causal propagation; any future chain redesign must preserve or migrate this contract.
- Without the future dashboard, held-work visibility is CLI/projection-only but still bus-derived.

Approval: explicitly approved by the user on 2026-12-26 with instruction to advance the pitch and send it to production.
