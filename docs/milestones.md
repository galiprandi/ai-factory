# Historical milestone record (MP-01 through MP-32)

> **This document is HISTORICAL REFERENCE, not current operating truth.**
> It preserves the per-milestone narrative, procedures, invariants, and evidence
> exactly as they were recorded when each milestone landed. Statements here
> describe what was true at that point in the project's evolution and may have
> been superseded. For what is true **today**, read:
>
> - [README.md](../README.md) — present-tense entry point
> - [architecture.md](architecture.md) — current system architecture
> - [operations.md](operations.md) — current operator commands

---

# AI Factory

This repository is the AI factory laboratory. MP-01 adds only repository-owned operational tooling for validating access to an external Kafka-compatible broker and the factory topic namespace. It is not an SDK, event schema system, CloudEvents implementation, dispatcher, or broker provisioning mechanism.

MP-02 adds the local event contract artifacts under `contracts/events/` and a fixture-only validation harness. That harness is not a reusable runtime validation library or public validation API.

MP-03 adds the reusable Python event SDK in `ai_factory_events/`. The SDK constructs, validates, and publishes factory events as structured CloudEvents JSON over the Kafka-compatible broker, conforming to the `contracts/events/` contract.

MP-04 adds the domain-agnostic event CLI in `scripts/events/event_cli.py`. The CLI validates complete event documents offline, publishes either constructed events or complete pre-built documents through the validating SDK publisher, and inspects finite tails of approved factory topics. Its `tail` read path is CLI-local display tooling only.

MP-05 adds the first operational event contract, `pitch.approved` v1, and the minimal local HTTP ingestion API in `scripts/events/ingestion_api.py`. The API is deliberately limited to pitch approval ingestion, uses only standard-library HTTP machinery, and validates/publishes through the SDK. It is not a generic event ingestion endpoint and MP-05 deliberately does not add a CLI ingest command.

MP-06 phase 1 adds the operational event contracts `implementation.completed` v1 and `audit.completed` v1, the CLI `ingest` command over the ingestion API, and the manual-actor cycle runbook in [`.factory/runbooks/manual-actor-cycle.md`](../.factory/runbooks/manual-actor-cycle.md). Implementation and audit facts are published through the domain-agnostic `publish` command. The real walkthrough execution is MP-06 phase 2 and is deliberately not part of the phase-1 tooling.

MP-07 adds the SDK's finite read/replay substrate and the first disposable projection: a per-work-item state representation rebuilt wholesale from the event log into SQLite and printed by the CLI `query` command. The projection is a cache only; Kafka remains the historical truth. MP-07 deliberately does not add consumer groups as a programming model, offset commits, subscription management, incremental projection updates, dashboards, HTTP query service, or deadletter projection.

MP-11 phase 1 adds the minimal GitHub adapter in `ai_factory_github/` with its CLI in `scripts/github/github_cli.py`: the factory's credentialed deterministic git component. It clones repositories into credential-free ephemeral workdirs, inspects diffs against a deterministic policy, pushes branches, and opens pull requests. It is the only component that ever touches the GitHub PAT. The full real-GitHub evidence cycle against `galiprandi/sudoku` is recorded under `.factory/evidence/mp11-real/` (see the real-evidence section below). It adds no merge operations, no force-push capability, no bus coupling, and no event types.

MP-12/13 adds the first automated actor-runtime link: a strictly validated fixture actor catalog, a persistent one-job-at-a-time dispatcher, ephemeral non-privileged ACP container jobs, completion-fact verification, retry/escalation, and resolution re-dispatch. It adds no production actor and no deadletter behavior.

MP-14 adds the first real actor: the Builder. The dispatcher reacts to `pitch.approved`, prepares a credential-free workdir through the MP-11 adapter, launches an ephemeral container running the real Devin CLI harness over ACP, and the deterministic delivery layer inspects the diff, pushes the branch, opens the PR, and emits `implementation.completed` — mechanically, with no semantic judgment anywhere in the runtime.

MP-16/17 closes the full pull-request lifecycle: repository-owned validation consumption plus the Merger. The factory gains no validation infrastructure at all — the target repository validates itself through its own CI and the factory consumes check results through the GitHub API. When BOTH the semantic audit pass and green repository checks hold for the same commit in the same causal chain, the Merger — the factory's last auditor — performs stochastic risk arbitration over the change: simple safe changes are auto-merged through the credentialed adapter with a `merge.completed` fact emitted; sensitive or dangerous ones escalate to a human exactly once; failing checks feed the same bounded correction loop as audit rejects.

MP-15 closes the quality loop: the Auditor. When the Builder emits `implementation.completed`, an ephemeral containerized auditor agent independently evaluates the delivered work against the original pitch — reading the diff and executing the code inside its sandbox — and the runtime emits a validated `audit.completed` fact. Rejects re-dispatch the Builder with the findings as correction context on the same branch/PR, bounded to two correction cycles per implementation chain, escalating to humans when exhausted. Semantic judgment exists only inside the agent container; every deterministic component stays mechanical.

MP-19 makes this factory repository public as `galiprandi/ai-factory` and exercises self-modification in regime. Repository-owned validation (`validate.sh` plus the GitHub Actions workflow) was introduced as disclosed one-time bootstrap; after that, two small factory-improvement pitches flowed through the same builder → auditor → CI → merger lifecycle on this repository. The first self-modification was arbitrated as an automatic merge; the second was escalated by the merger as infrastructure-significant and integrated only after explicit human review, manual merge, and bus-recorded resolution. During self-modification the running local machinery is never silently mutated in place: remote-main advancement is pulled only at explicit operator sync points with no job container active, actor images are rebuilt only at those points, and dispatcher-resident configuration remains the catalog loaded at process start until a deliberate restart. The round evidence and limitations live in [`.factory/evidence/mp19/EXPERIMENT-ACCOUNT.md`](../.factory/evidence/mp19/EXPERIMENT-ACCOUNT.md).

MP-25 adds the intake gatekeeper: source-agnostic work submissions arrive as `ai_factory.intake.submitted.v1` facts carrying arbitrary work text plus target routing metadata. The gatekeeper contrasts the text with the real target repository state, emits machine-actionable buildable / not-buildable / uncertain verdict facts with structured actionable feedback, mechanically triggers the pre-existing builder through exactly one transposed `pitch.approved` fact on positive verdicts, leaves negative verdicts as terminal bus facts for sharper causally linked re-entry, and routes uncertainty through human intervention rather than auto-deciding it. The gatekeeper judges only buildability — never intention, value, priority, or product merit.

MP-24 makes the factory observable in flight: every actor completion fact born after the change carries the ACP session's protocol metadata verbatim inline (raw pass-through per ADR-001 — unvalidated, unnormalized; content streams never), a persistent SQLite projection consumes the bus and accumulates queryable operational state independent of broker retention, and a Python SDK plus a two-mode CLI (`live` / `range`) expose what is in process and what happened in any window — with emergent actor topology inferred purely from bus evidence, no hardcoded pipeline diagram anywhere.

MP-26 migrates the operational default ACP harness for builder, auditor, merger, and intake gatekeeper to pinned goose-acp after lifecycle validation. Harness selection remains deploy-time catalog/image data, provider configuration remains operator-selected OpenAI-compatible deployment material, the fixture echo actor is unchanged, and the prior Devin catalog is preserved as fallback/control evidence. Runtime core still contains no harness-named branching.

MP-28 adds the deterministic event-driven Reactor: a persistent control-plane service that holds submitted work outside the intake path until declared dependencies reach terminal merge completion, then releases that work as a contract-valid `intake.submitted` fact into the unchanged gatekeeper → builder → auditor → merger chain. Dependency release is the first exposed use case of a deliberately general deterministic automation core (declarative triggers, typed actions); it contains no LLM, no stochastic judgment, no timeouts or rescue policies, and no arbitrary external side effects. Kafka remains truth; the Reactor's state is a rebuildable projection, and restart/replay reconciliation scans the bus before any publication so ordinary restarts cannot duplicate releases or intake submissions.

MP-32 adds operator cancellation semantics: a contract-valid, operator-only `work_cancellation.requested` fact keyed by work identifier truthfully withdraws submitted or in-flight work at defined machinery boundaries — never launching cancelled triggers, never continuing cancelled chains after the running job completes its boundary, never releasing cancelled registrations, and never killing a job mid-execution. Cancellation is idempotent and irreversible; the machinery-applied terminal fact records the boundary at which the withdrawal was honored.

MP-31 makes factory silence mechanically detectable: the dispatcher emits a periodic liveness heartbeat through two independent paths — a contract-valid `ai_factory.liveness.heartbeat.v1` bus event and a local atomic state file (`.factory/dispatcher-state/heartbeat.json`) that survives bus-independent failure modes — in both idle and busy states, so heartbeat absence within a bounded window is itself observable evidence of factory death. A persistent liveness supervisor (`scripts/events/liveness_supervisor.py`) watches the local file on a bounded staleness window and alerts the operator through the existing human-intervention contract with per-episode dedup: exactly one `human_intervention.requested` fact per silence episode, exactly one caused `human_intervention.resolved` fact when heartbeats resume. Detection and alerting only — the supervisor never restarts, kills, or otherwise remediates anything.

## MP-31 factory liveness heartbeat and supervision

### Operating the liveness supervisor

The supervisor is operator-enabled infrastructure, following the same custody
pattern as the dispatcher and reactor watcher scaffolds: the repository ships
the script and a systemd user unit **template** (`deploy/ai-factory-liveness-watch.service`);
installing and enabling it is a deliberate operator act.

```sh
# 1. copy the unit template and edit WorkingDirectory / broker configuration
mkdir -p ~/.config/systemd/user
cp deploy/ai-factory-liveness-watch.service ~/.config/systemd/user/
$EDITOR ~/.config/systemd/user/ai-factory-liveness-watch.service

# 2. enable persistent custody
systemctl --user daemon-reload
systemctl --user enable --now ai-factory-liveness-watch.service
# optionally survive logout: loginctl enable-linger "$USER"
```

The supervisor consumes only the LOCAL heartbeat file — never the bus — so the
monitored signal does not depend solely on the infrastructure whose death it
must detect. Its sole bus use is publishing the alert facts themselves. The
dispatcher heartbeat defaults are a 30s cadence (`--heartbeat-interval-seconds`)
and the `.factory/dispatcher-state/heartbeat.json` file path
(`--heartbeat-path`); the supervisor defaults to a 120s staleness window
(`--stale-seconds`) checked every 15s (`--check-seconds`). An idle-but-healthy
factory heartbeats normally: `status` is `idle` with no active job, and silence
means no heartbeat file update at all — never mere lack of work.

Manual operation without systemd (smoke topic or single-instance testing):

```sh
python3 scripts/events/liveness_supervisor.py run \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
  --heartbeat-file .factory/dispatcher-state/heartbeat.json \
  --stale-seconds 120 --check-seconds 15
```
MP-30 adds the factory Provisioner: a deterministic desired-state control plane that keeps declared permanent actors running without operator custody. Desired topology is declared through additive bus events referencing repository-registered assets by pinned image version; the Provisioner reconciles Docker reality toward it (create, start, bounded-restart supervision, stop, remove), publishes instance lifecycle facts back to the bus, refuses to touch any container it did not create, and exposes a rich read-only inventory. The MP-28 Reactor, packaged as a pinned container image, becomes the first managed permanent actor; the dispatcher's own custody is deliberately out of scope in v1.
## MP-28 event-driven Reactor

### What the Reactor is (and is not)

The Reactor is persistent mechanical infrastructure — a deterministic rules engine, not an agent. Work is registered before intake through the additive `ai_factory.reactor.work_registered.v1` contract, whose payload mirrors `intake.submitted` (`title`, `work_text`, `target_repository`, `base_branch`) plus a strict `dependencies` array of zero or more **registration event UUIDs**. Registration IDs are the dependency currency in v1; batch aliases are future convenience and do not exist.

Internally the engine is general: registrations compile into `AutomationRule` values built from declarative `TriggerSpec` (currently exactly one trigger type, `terminal_merge_completed`) and typed `ActionSpec` values (currently exactly one action, `publish_intake_submission`). There is no custom rule authoring surface and no arbitrary event emission in v1.

### Dependency semantics

- `all_of` conjunctive semantics: every declared dependency must be satisfied.
- Satisfied means exactly one thing: **the referenced registration's causal chain has reached a terminal `merge.completed` fact** (v1 or v2), determined purely by walking bus causation — never by repository state guesses.
- Historical plus live satisfaction: a dependency already merged when the dependent work registers is born satisfied; otherwise the Reactor waits for future merge facts.
- Eternal holds are legal, visible states. There are no timeouts, no rescue policies, no cascading abandonment. If the satisfying event never happens, the work waits forever — that is a PM problem, not factory policy.
- Zero-dependency registrations release immediately after acceptance in the same deterministic evaluation pass.

### Loud validation, never silent eternal holds

At registration evaluation the Reactor rejects loudly with a `reactor.registration_rejected` fact caused by the registration:

- `unknown-dependency` — referenced registration not visible in prior bus order (forward references are invalid, not deferred);
- `self-dependency` — a registration depending on itself;
- `dependency-cycle` — the dependency edges visible in bus order form a cycle.

Accepted registrations get a `reactor.registration_accepted` fact. Both facts are caused by the registration itself and queryable from the bus.

### Causal identity of released work

When all triggers are satisfied the Reactor publishes, in order:

1. `reactor.work_released` — caused by the dependent work **registration**, carrying `satisfying_trigger_event_ids` as explicit payload evidence. Because CloudEvents causation has exactly one direct cause and a conjunctive join can be triggered by several merge facts, the trigger evidence is payload data rather than multiple causation IDs.
2. `intake.submitted` — caused by the release fact, carrying exactly the registered `title`/`work_text`/`target_repository`/`base_branch`.

The released work's correlation therefore stays rooted in **its own registration**; it can never accidentally adopt a dependency merge's correlation chain. Downstream gatekeeper → builder → auditor → merger semantics are completely unchanged: `intake.submitted` still means work ready for immediate gatekeeper judgment.

### Idempotence and the singleton constraint

Local state is a rebuildable cache; the bus is truth. Before every publication decision the Reactor reconciles by replaying bus reality, so:

- a bus-visible acceptance/rejection/release suppresses duplicate publication;
- a bus-visible release whose intake submission is missing (the ambiguous broker-acknowledgment crash window) causes exactly one compensating intake publication;
- ordinary restart, crash, or consumer-group replay cannot duplicate a release or an intake submission.

Because scan-then-publish is not atomic across independent processes, **exactly one active Reactor instance may run against a given topic**. Running two instances is an operator error that can duplicate release publication; the service does not implement distributed locking.

### Operating the Reactor

```sh
# run the singleton service (operational topic)
python3 scripts/events/reactor_cli.py run \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"

# register work with zero or more dependencies
python3 scripts/events/reactor_cli.py register \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
  --actor operator.alice \
  --title "My dependent work" \
  --work-text-file work.md \
  --target-repository galiprandi/ai-factory \
  --base-branch main \
  --dependency 11111111-2222-4333-8444-555555555555   # repeatable

# inspect bus-derived held/released/rejected state
python3 scripts/events/reactor_cli.py status \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"
python3 scripts/events/reactor_cli.py status --registration-id <uuid>
```

`status` is read-only replay plus the bus-derived projection: it shows every registration's status (`held` / `released` / `rejected`), declared dependencies, satisfied dependencies, what it is still waiting on, acceptance/rejection/release fact IDs, since-when timestamps, and satisfying trigger evidence. All of it is reconstructible from bus facts alone; no local Reactor memory is ever truth.

### Isolation and evidence

The Reactor operates against the operational topic (`ai-factory.events.v1`) or the isolated smoke topic (`ai-factory.smoke.v1`) selected at startup. The real-broker harness [`scripts/events/mp28_reactor_harness.py`](../scripts/events/mp28_reactor_harness.py) proves the full lifecycle exclusively on the smoke topic without triggering production construction; its passing evidence artifact lives under `.factory/evidence/mp28/`.

### Explicitly not implemented in MP-28

Webhooks, notifications, dynamic actor manifests, dashboards/graph visualization, actor galleries, batch aliases, dependency timeouts, arbitrary custom automation-rule authoring, and arbitrary external side effects are future increments. The v1 public surface is dependency-generated rules only.

## MP-32 operator cancellation — truthful withdrawal of in-flight work

MP-32 adds the factory's operator-only terminal control for healthy-but-unwanted work: the `ai_factory.work_cancellation.requested.v1` fact. An operator can withdraw a submission before it starts, a chain mid-flight, or reactor-registered work before release. Cancellation is **idempotent**, **irreversible** (re-submission is always possible as new work), and honored at defined boundaries only — the factory never kills a running job mid-execution.

### Semantics

- **Keyed by work identifier**: the cancellation payload carries `work_id` — the intake submission event id, the chain correlation root id, or the reactor registration event id — plus a human-readable `reason`.
- **Operator-only actor discipline**: only facts whose `actor` carries the `urn:ai-factory:actor:operator` identity prefix count as cancellations. Machine actors can never validly cancel work; non-operator facts of the type are inert in every projection.
- **Before job launch**: a trigger whose chain is cancelled never launches; the machinery records the terminal operator-cancelled state through a `work_cancellation.applied.v1` fact with boundary `pre-launch`.
- **Between chain steps**: when a running job completes, its output fact is bus truth — but the chain does not continue. The terminal state is recorded with boundary `chain-progression`, and no downstream consequence (audit dispatch, gatekeeper transposition) propagates.
- **Never mid-job**: running jobs complete their current job boundary naturally. The operator already has raw docker access if a true emergency kill is needed; the factory semantics stay boundary-clean.
- **Reactor**: a cancelled registration is never released — even when its dependencies later become satisfied — and the terminal state is recorded with boundary `reactor-release`. Work already released before the cancellation follows ordinary chain cancellation in the dispatcher.
- **Merged work stays merged**: cancellation stops propagation, never history. No already-published fact is edited or negated.

### Operator procedure

Publish the cancellation fact through the domain-agnostic CLI publish path. Example payload file:

```json
{
  "work_id": "<intake submission id | chain correlation id | registration id>",
  "reason": "superseded by sharper re-entry"
}
```

```sh
python3 scripts/events/event_cli.py publish \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
  --type ai_factory.work_cancellation.requested.v1 \
  --actor operator.<your-operator-identity> \
  --data-file cancellation.json
```

The machinery-applied `work_cancellation.applied.v1` fact — caused by the cancellation and carrying the same `work_id` plus the boundary at which it was applied — is the queryable terminal evidence that the factory honored the withdrawal. Duplicate cancellation facts are harmless: exactly one applied fact is ever recorded per cancellation.
## MP-30 factory provisioner

MP-30 adds the deterministic **Provisioner**: a desired-state control-plane service that keeps declared permanent actors running without operator custody. The architect declares desired permanent actors through additive bus events; the Provisioner reconciles that desired state against Docker reality — creating, starting, supervising, and removing managed containers — and publishes instance lifecycle facts back to the bus. The MP-28 Reactor, packaged as a container image (`actors/reactor/`), becomes the first managed permanent actor. A rich read-only inventory surface lets the operator observe desired state, live instances, health, and unmanaged factory components — containers and images. It is a factory capability increment: it does not change ephemeral actor scheduling, does not modify the dispatcher, and introduces no stochastic judgment into infrastructure management.

### Desired-topology bus contracts

Thirteen additive `ai_factory.provisioner.*` event types (see [contracts/events/README.md](../contracts/events/README.md)) cover: declaration and retraction of desired actors (`actor_declared`, `actor_retracted`); loud acceptance/rejection of declarations (`declaration_accepted`, `declaration_rejected`); reconciliation passes (`reconcile_started`, `reconcile_completed`); and instance lifecycle facts (`instance_created`, `instance_started`, `instance_healthy`, `instance_degraded`, `instance_stopped`, `instance_removed`, `instance_blocked`). Invalid declarations — unknown asset, malformed config, contract violation — are rejected loudly as visible facts, never silently ignored. A declaration may optionally carry `extra_hosts`: a strict-schema list of `hostname:gateway-or-ip` mapping strings the Provisioner passes verbatim to `docker create` as `--add-host` flags. This is how environment-specific resolution data (for this environment: `lenovo.local:host-gateway`, because the broker advertises the mDNS-only `lenovo.local:9092` which is unresolvable inside containers) lives in the declaration — never hardcoded in the Provisioner implementation. Absence of the key produces no declaration-sourced add-host flags. Because CloudEvents causation is singular, reconciliation triggered by multiple inputs records join evidence in the `trigger_event_ids` payload field.

### Minimal asset contract

A versioned repository artifact ([contracts/assets/](../contracts/assets/)) declares, per asset: identity, description, image build/reference, event types consumed and emitted, required non-secret configuration keys with their container environment mapping, resource needs, and lifecycle class (`permanent`). The first conforming asset is the Reactor. Contract validity and architectural enablement remain distinct judgments; this MP ships only the contract artifact and its validation — no community gallery and no dynamic capability manifest.

### Desired-state reconciliation and supervision

The Provisioner consumes the bus, builds a rebuildable latest-accepted-declaration-wins desired-state projection, and converges Docker reality toward it: declared actor → exactly one managed container running; retracted actor → managed container stopped and removed. Reconciliation is continuous (periodic scan) and also triggered by relevant bus facts; it never depends on having seen every event live (replay reconstruction). A managed container that exits is restarted with bounded exponential backoff; crash-looping or unstartable actors surface as degraded visible facts after a bounded number of attempts — never infinite tight restart loops, never silent eternal failure. Redeclaring with a new pinned image version replaces the container through the same mechanism (stop/remove old, create/start new); no special upgrade machinery exists. No credentials are injected in v1; configuration values are non-secret operational parameters only.

### Singleton, foreign-container safety, and idempotence

Exactly one Provisioner instance may run against a given topic — scan-then-act is not atomic across independent processes (same invariant as the Reactor, stated as loudly in the [runbook](../.factory/runbooks/provisioner-runbook.md)). Managed containers are mechanically distinguishable through a deterministic name (`ai-factory-actor-<type>`) and labels (`ai-factory.managed=true`, `ai-factory.actor-type`, `ai-factory.image-ref`, `ai-factory.topic`, `ai-factory.managed-by`), so foreign-container safety is enforceable: containers the Provisioner did not create are never adopted, mutated, stopped, or removed — a conflicting unmanaged container occupying the managed identity produces a visible `instance_blocked` fact and zero mutations. After Provisioner restart or crash, bus replay plus live Docker scan reconstructs state with no duplicate instances and no repeated already-applied mutations.

### Operating the Provisioner

```sh
# run the singleton service (operational topic)
python3 scripts/events/provisioner_cli.py run \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"

# declare the Reactor permanent actor (pinned image, required config)
python3 scripts/events/provisioner_cli.py declare \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
  --actor operator.alice --actor-type reactor \
  --image-ref ai-factory-reactor:v1.0.0 \
  --config topic=ai-factory.events.v1 \
  --config bootstrap_servers=host.docker.internal:29092 \
  --extra-host lenovo.local:host-gateway

# retract a declared actor
python3 scripts/events/provisioner_cli.py retract \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
  --actor operator.alice --actor-type reactor

# rich read-only inventory: desired actors, live managed instances with
# state/health/restarts/image/since-when, unmatched desired state, unmanaged
# factory-relevant Docker containers AND images (ephemeral job containers,
# the dispatcher's infrastructure footprint, superseded actor images), and
# recent reconciliation history
python3 scripts/events/provisioner_cli.py inventory \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"
```

The Provisioner is a separate core process from the dispatcher (shared fate would let dispatcher failure paths also kill infrastructure supervision) and is bootstrap-critical infrastructure: its own lifecycle is operator/systemd-custodied in v1, and that custody is **deliberately irreducible root, not forgotten scaffolding** — nothing inside the factory can provision the Provisioner itself.

### Isolation and evidence

The real-Docker harness [`scripts/events/mp30_provisioner_harness.py`](../scripts/events/mp30_provisioner_harness.py) proves the full lifecycle exclusively on the isolated smoke topic: declare → exactly one running managed container with acceptance/creation/start/healthy facts in causal order; external kill → bounded restart with facts; retract → stop/remove with facts; Provisioner restart → no duplication and no repeated mutations; foreign container → `instance_blocked` with zero mutations; redeclaration with a new pinned version → replacement; invalid declarations → loud rejection facts with no Docker mutation; and inventory consistency with reality, including the unmanaged-image scan. Every run — passing or failing — writes its evidence artifact under `.factory/evidence/mp30/`, so a failed run is recorded honestly as defect evidence rather than silently discarded; the done-criteria proof is a run whose artifact records `status: pass` with all eight steps passed.

### Explicitly not implemented in MP-30

No dispatcher self-management in v1 (the watcher scaffold remains until a future increment removes it), no credential broker or secret injection, no Coolify/Kubernetes backends (design does not preclude them), no modification of dispatcher internals or ephemeral scheduling, no multi-replica or multi-instance actors (singleton permanents only), no UI/dashboard (inventory is the CLI projection surface), no self-provisioning, no webhook actor implementations (the mechanism must not preclude them), and no changes to Redpanda/Coolify infrastructure.

## MP-26 goose operational harness

The operational default catalog `contracts/actors/actor-catalog.v1.json` selects `builder.goose.v1`, `auditor.goose.v1`, `merger.goose.v1`, and `gatekeeper.goose.v1`. All four share the pinned image `ai-factory-goose-acp:1.64.0` and one deploy-selected model; there is no per-role model matrix. `contracts/actors/actor-catalog.devin-fallback.v1.json` preserves the pre-migration Devin selection, and the older OpenCode/agy/pi validation assets remain available as experimental controls.

Build the pinned, hash-verified goose image with:

```sh
bash actors/goose_acp/build-image.sh
```

The image contains no provider credential or provider configuration. Before starting a dispatcher with the goose catalog, the operator materializes deployment-specific OpenAI-compatible provider configuration and a transient credential file outside the repository:

```sh
python3 scripts/actors/materialize_goose_openai_compatible.py \
  --sops-secret /path/to/operator-secret \
  --endpoint https://provider.example/v1/chat/completions \
  --model operator-selected-model
```

The helper writes mode-0600 host material under `~/.ai-factory/goose-openai-compatible/` and prints only non-secret metadata. The catalog mounts that material read-only at job time. Treat the materialized credential as a secret, never commit or copy it into the repository, and remove the transient material when the validation deployment is finished. Operators may use any OpenAI-compatible provider arrangement; no specific provider or gateway is a factory dependency.

MP-26 live validation used the generic harnesses with explicit catalog selection:

```sh
.venv/bin/python scripts/events/mp26_goose_preflight.py
.venv/bin/python scripts/events/mp25_validation_harness.py \
  --catalog-path contracts/actors/actor-catalog.goose-gatekeeper-validation.v1.json
.venv/bin/python scripts/events/mp25_e2e_proof.py \
  --catalog-path contracts/actors/actor-catalog.goose-validation.v1.json \
  --proof-label mp26
```

## MP-25 intake gatekeeper

MP-25 adds semantic validation at the factory door. The gatekeeper is the auditor's mirror before construction: it asks whether a competent builder with repository access can execute the submitted work using only engineering judgment, without inventing product decisions. It does **not** ask whether the work is worth doing, valuable, desirable, high priority, or product-wise correct; wrong-headed but executable work is still buildable. It never rewrites or improves input.

### Intake contract and submission surface

`ai_factory.intake.submitted.v1` is source-agnostic. Its strict payload is only:

- `title`: short human-readable title;
- `work_text`: arbitrary work-description text — shaped pitch, thin story, or prose; no pitch structure is assumed;
- `target_repository`: `owner/name` target repository;
- `base_branch`: base branch the builder must start from.

Publish it through the generic event CLI (no separate intake HTTP endpoint is required in v1):

```sh
cat > /tmp/intake-payload.json <<'JSON'
{
  "title": "Document intake submissions",
  "work_text": "Add one sentence to README.md documenting that intake submissions use event type ai_factory.intake.submitted.v1.",
  "target_repository": "galiprandi/ai-factory",
  "base_branch": "main"
}
JSON

AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' .venv/bin/python scripts/events/event_cli.py publish   --type ai_factory.intake.submitted.v1   --actor human.example-submitter   --data-file /tmp/intake-payload.json   --subject intake/example
```

The verdict fact is `ai_factory.intake.verdict_recorded.v1`, caused directly by the submission. Negative and uncertain verdicts carry structured feedback items with `kind`, `message`, `action`, and optional `target`; a rejection without specific actionable feedback is a defect. Re-entry is a **new** intake submission whose CloudEvents causality points at the rejection verdict:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' .venv/bin/python scripts/events/event_cli.py publish   --type ai_factory.intake.submitted.v1   --actor human.example-submitter   --data-file /tmp/sharpened-intake-payload.json   --correlation-id '<original-chain-root-uuid>'   --causation-id '<rejecting-verdict-event-uuid>'   --subject intake/example-reentry
```

### Lifecycle and build-chain wiring

The lifecycle is deliberately layered for token economy:

1. deterministic acquisition of the target repository at the declared base branch through the credentialed adapter;
2. cheap mechanical checks for executable routing and explicit existing-file references;
3. an immediate zero-LLM-token negative verdict when those objective checks already decide;
4. otherwise, the standard ephemeral ACP actor container inspects the verbatim submission, mechanical report, and real repository state, then writes a strictly shaped verdict artifact;
5. mechanical artifact validation enforces causal binding, machine-actionable feedback shape, and the prohibition on intention/value/priority language before any fact is emitted.

A `buildable` verdict produces exactly one `pitch.approved` fact caused by the verdict. Its `pitch_text` is mechanical packaging only: the routing frontmatter required by the pre-existing builder contract followed by the submitted `work_text` byte-for-byte. The builder remains the sole catalog reactor to `pitch.approved`; the original governance-level ingestion path is unchanged. A `not-buildable` verdict is terminal feedback. An `uncertain` verdict publishes the existing human-intervention request type and is never coin-flipped.

Positive-trigger idempotence is submission-scoped: the stable key is the pitch subject `intake-build/<submission-id>`, not the id of any one verdict. This matters because broker acknowledgment timeouts are ambiguous — a verdict write can reach the bus even when the producer call fails. Before a gatekeeper retry does any new repository preparation or agent work, the dispatcher replays the bus and reconciles whether a verdict caused by that submission already exists. A bus-visible verdict is folded into the normal terminal outcome path instead of rerunning the semantic judgment. Reconciliation respects verdict terminality: `buildable`/`not-buildable` verdicts are terminal judgments and always reconcile, and so does an `uncertain` verdict while its intervention is unresolved — but an `uncertain` verdict whose intervention a human subsequently resolved (the resolution fact is later in bus order) is superseded, because that resolution explicitly approves re-dispatch of the original submission. A superseded verdict never short-circuits the fresh execution the human ordered; the fresh execution's own verdicts then reconcile under the same rules. Before emitting the positive trigger, the dispatcher also rescans for an existing `pitch.approved` with the stable submission subject, so two distinct positive verdict facts for one submission cannot each create a trigger within the supported deployment invariant.

Post-session checkpoint recovery obeys the same terminality boundary. Newly produced gatekeeper lifecycle checkpoints record `generation_boundary_event_id`: `null` for the initial generation or the id of the human-resolution fact that opened the current redispatch generation. MP-21 recovery may reuse a retained runtime checkpoint/workdir/verdict artifact only when that boundary still equals the boundary derived from the same ordered bus scan. A perfectly durable artifact from a superseded generation is therefore inert and cannot be republished as the human-approved redispatch, while an unpublished captured artifact from the current generation remains recoverable without spending another agent run. Pre-correction checkpoints have no boundary field and are treated as generation-zero evidence: they remain recoverable only while no redispatch resolution exists.

Terminality ordering is exact only because the approved intake topics are single-partition. Kafka has no cross-partition total order, and “resolution later than verdict” would stop being a causal witness if intake facts were spread across partitions. The dispatcher startup check therefore fails closed unless the configured topic metadata is exactly partition `[0]`; do not repartition `ai-factory.events.v1` or use a multi-partition smoke topic for intake validation.

That invariant is explicit: **run exactly one active dispatcher process for a given event topic and actor catalog**. Scan-then-publish is not atomic across independent processes, and the v1 broker/event system has no subject-uniqueness constraint that could make it so. Kafka consumer groups are operational consumption machinery, not a correctness proof: two dispatchers with different group ids can both consume the same submission, and even rebalance timing makes consumer-group membership an enforcement mechanism outside this repository's control. Concurrent dispatchers or concurrent live harnesses against the same topic are therefore unsupported for intake. Use isolated topics for independent harness runs, and never start a second dispatcher against a topic until the prior one is stopped. Within the singleton invariant the dispatcher loop is serial, retries reconcile bus reality first, and one submission has at most one positive-trigger `pitch.approved`.

Store loss has a narrower boundary than process restart: the bus remains the durable terminality witness, but the local store is the only redispatch scheduling state. If the store is empty and the original submission is redelivered after its verdict/intervention already reached the bus, generic caused-output deduplication returns `deduplicated`; it does not recreate a local record or a pending human-redispatch execution. Correct supersession semantics survive restart when the record exists, but redispatch liveness after store loss or an equivalent consumer-group/state reset is not claimed by the intake gatekeeper correction.

### Validation catalogs and harnesses

The operational default catalog now registers the goose gatekeeper described in the MP-26 section. MP-22/MP-25 harness validation remains deployment-time catalog data: `contracts/actors/actor-catalog.mp25-validation.v1.json` selects agy for inexpensive corpus measurement and intentionally contains no builder reactor, so positive trigger facts can be verified without spending construction tokens; `contracts/actors/actor-catalog.mp25-e2e-agy.v1.json` selects agy for gatekeeper/builder while keeping devin auditor/merger for the historical end-to-end proof. The MP-26 goose validation catalogs are `contracts/actors/actor-catalog.goose-validation.v1.json` (full lifecycle) and `contracts/actors/actor-catalog.goose-gatekeeper-validation.v1.json` (corpus-only, intentionally no builder reactor). Core runtime code contains no harness-named branching. agy's transient auth file is operator materialization only:

```sh
python3 scripts/actors/materialize_agy_auth.py
```

Validation harness (real broker, real containers, real repository clones, real ACP judgments):

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' .venv/bin/python scripts/events/mp25_validation_harness.py
```

It measures well-formed pass behavior, thin-but-buildable pass behavior and repeated-judgment variance, broken-reference detection, hollow-scope detection, self-contradiction detection, actionable feedback shape, and per-verdict ACP token accounting. Its judgment-call corpus case exercises the uncertainty boundary honestly: if the semantic actor returns `uncertain`, the harness verifies intervention wiring; if the actor instead reaches a decisive repo-grounded verdict, that mismatch is published rather than coerced. Results are written under `.factory/evidence/mp25/validation/<run>/harness-results.json` with mismatches included rather than hidden.

End-to-end proof (negative bounce, causally linked re-entry, positive trigger, real build → audit → merge chain):

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' .venv/bin/python scripts/events/mp25_e2e_proof.py
```

That harness writes `.factory/evidence/mp25/e2e/<run>/e2e-proof.json`. It targets the experimental `galiprandi/sudoku` repository and creates only a small uniquely named proof file. The proof is honest about terminal state: automatic merge is success; escalation or a wrong verdict is recorded as evidence, not reinterpreted.

## MP-19 self-modification — broken-machinery recovery path

The factory never self-heals. If a self-merge breaks the machinery, the operator is always the recovery agent; no automated rollback exists or is planned.

Detecting breakage after a self-merge:

- `./validate.sh` fails on the updated local main where it previously passed;
- the dispatcher crash-loops, fails at startup, or jobs die immediately after launch (inspect the dispatcher log and the per-job logs retained by the runtime);
- the ingestion API or other long-running components fail in the same way.

Manual fallback procedure:

1. Stop the machinery: terminate the dispatcher and the ingestion API; confirm no job container remains active (`docker ps`).
2. Restore last-known-good main: `git revert` the offending merge commit, or — for the local-only laboratory before anything else depends on the bad commit — `git reset --hard` to the last-known-good main SHA recorded in the experiment evidence (sync-point logs under `.factory/evidence/mp19/` record the exact fast-forward sequence). Never force-push over public history that downstream evidence references.
3. Rebuild the actor images and reinstall/refresh runtime dependencies exactly as the ordinary operator sync point does.
4. Restart the machinery, confirm the dispatcher replays/reconciles cleanly, and run `./validate.sh` green before approving any new pitch.
5. Journalize the breakage and the recovery: what broke, which commit caused it, and the exact fallback actions taken.

The escalation path exists precisely because of this posture: a merger escalation is never a failure of the experiment — it is the machinery correctly deferring recovery-significant judgment to the human.

## MP-11 minimal GitHub adapter

MP-11 implements the trust-boundary architecture journalized in
[`.factory/journal/20261220-113000Z-decision-git-trust-boundary-architecture.md`](../.factory/journal/20261220-113000Z-decision-git-trust-boundary-architecture.md):
credentials never enter agent containers. The adapter is the factory's
credentialed deterministic git component — the only component in the factory
that ever touches the GitHub PAT. It is deliberately small, passive, and
auditable. It has no bus coupling, emits no events, and implements no merge,
force-push, branch-deletion, history-mutation, or repository-administration
capability.

The flow it enables: the factory clones, the (future) agent commits locally
inside a credential-free workdir, the factory inspects the diff
deterministically, and only then pushes a branch and opens a pull request.

### Credential model

- The single credential is a fine-grained PAT scoped to the experiment
  repositories (`galiprandi/sudoku` and `galiprandi/ai-factory`, contents
  rw + pull-requests rw), stored sops-encrypted at
  `~/secrets/ai-factory-github-pat` per the `secrets-management` skill. The
  host's `gh` OAuth token is never used by the adapter.
- At runtime the PAT is decrypted with `sops --decrypt` into process memory
  only. Plaintext is never written to any file, never copied into workdirs,
  and never placed in git argv or URLs. A missing or undecryptable secret
  fails closed: no credentialed operation can proceed (CLI exit code 3).
- The token is injected into git child processes exclusively through
  `GIT_CONFIG_COUNT`/`GIT_CONFIG_KEY_n`/`GIT_CONFIG_VALUE_n` environment
  variables (`http.extraHeader` carrying the `Authorization` header plus an
  explicitly emptied `credential.helper`), so it never persists in the
  workdir and never appears in the process argument list. For the GitHub API
  it travels only in the `Authorization` request header.
- Transport reality, empirically verified against real GitHub: the REST API
  accepts `Authorization: Bearer <pat>`, but the git smart-HTTP transport
  rejects Bearer (HTTP 401 on `info/refs`) and requires HTTP Basic auth with
  the literal user `x-access-token` — the adapter therefore sends
  `Authorization: Basic base64(x-access-token:<pat>)` to git. The base64
  encoding is credential material exactly like the plaintext token: it is
  redacted from all output and included in every credential scan.
- Every output and error path — including GitHub API error response bodies
  and network failure messages — passes through token redaction before
  surfacing.
- The credential-free workdir guarantee is scan-verified after every clone:
  the entire workdir including `.git/` is scanned byte-wise for the token;
  any hit destroys the workdir and fails closed. The scan logic reads every
  regular file as raw bytes and searches for the exact token byte string.
  This covers all plaintext persistence vectors git can write: `.git/config`
  remote URLs and credential helpers, `~/.git-credentials`-style files copied
  into the worktree, hook or config includes, and any worktree file. It is
  verifiable independently with the CLI `scan` command at any time.
- The secret file path can be overridden for testing with the
  `AI_FACTORY_GITHUB_PAT_FILE` environment variable or the `--secret-path`
  CLI option. The offline test suite exercises the real sops decryption path
  against a fixture secret encrypted in `/tmp` — never in `~/secrets`.

### Operations

All operations live in `ai_factory_github/adapter.py` and are manually
operable through `scripts/github/github_cli.py`.

1. `prepare_workdir` — clones the repository into a fresh ephemeral workdir
   (the target directory must not exist). The actor git identity
   (name/email) is preconfigured locally in the workdir. The remote URL is
   the clean credential-free HTTPS URL; `credential.helper` is explicitly
   emptied. Returns a machine-readable receipt including `base_sha` — the
   clone point, or the well-known empty-tree SHA
   `4b825dc642cb6eb9a060e54bf8d69288fbee4904` for empty repositories — which
   later inspection and push operations require.
2. `inspect_diff` — given the workdir and base SHA, produces a
   machine-readable JSON report: commits (SHA, author/committer identity,
   subject), files changed with per-file addition/deletion stats, summary
   counts, and the deterministic policy verdict.
3. `push_branch` — re-evaluates the policy internally at push time (a
   caller-supplied earlier report is never trusted) and refuses unless it
   passes. Pushes `HEAD` to `refs/heads/<branch>` with the factory credential
   in memory. Never force-pushes: no `--force`, `--force-with-lease`, or `+`
   refspec exists anywhere in the adapter. Returns pushed ref metadata.
4. `open_pr` — queries open PRs for the branch first; an existing PR is
   detected and reported (`already_existed: true`) without duplicating.
   Otherwise creates the PR and returns its number and URL.

### Deterministic diff policy

Four rule classes, all machine-readable and never silent. Any violation
blocks the push. `.github/workflows/` is the unconditional minimum denylist
entry and can never be configured away; extra entries extend it.

1. `denylist_path` — the diff must not touch denylisted paths. Default
   minimum: `.github/workflows/` (supply-chain vector). Matching is
   normalized-path-prefix based.
2. `secret_pattern` — added diff lines (only `+` content lines, never
   removed or context lines) are scanned against a documented heuristic
   ruleset: GitHub token shapes (`github_pat_`, `ghp_`, `gho_`, `ghu_`,
   `ghs_`, `ghr_`), AWS access key IDs (`AKIA...`), private-key blocks
   (`-----BEGIN ... PRIVATE KEY-----`), and generic high-entropy secret
   assignments (`password`/`secret`/`api_key`/`access_token` `=` or `:` a
   quoted value of 8+ characters). Findings never echo the offending content
   — only a truncated SHA-256 fingerprint — because the content may be a real
   secret. This scan is defense-in-depth, not a guarantee: false positives
   and negatives are possible by design.
3. `authorship_mismatch` — every commit in the diff range must be authored by
   exactly the expected actor identity: name AND email, exact byte-for-byte
   match (case-sensitive).
4. `empty_diff` — a diff with no commits or no file changes is a violation:
   there is nothing legitimate to deliver.

### CLI usage

Machine-readable JSON goes to stdout; diagnostics go to stderr. Exit codes:
`0` success, `1` operational error, `2` deterministic policy violation,
`3` secret unavailable (fail closed).

```sh
# 1. Clone into a credential-free ephemeral workdir
.venv/bin/python scripts/github/github_cli.py prepare \
  --repo galiprandi/sudoku \
  --workdir /tmp/mp11-workdir \
  --actor-name fixture.actor \
  --actor-email fixture.actor@ai-factory.local

# 2. (Simulated) actor works inside the workdir: edit files, git add, git commit.
#    The workdir has the actor identity preconfigured and zero credentials.

# 3. Inspect the diff against the base SHA from the prepare receipt
.venv/bin/python scripts/github/github_cli.py inspect \
  --workdir /tmp/mp11-workdir \
  --base-sha '<base_sha from prepare receipt>' \
  --actor-name fixture.actor \
  --actor-email fixture.actor@ai-factory.local

# 4. Push the branch (refused unless the policy passes; never force)
.venv/bin/python scripts/github/github_cli.py push \
  --workdir /tmp/mp11-workdir \
  --branch actor/example-change \
  --base-sha '<base_sha from prepare receipt>' \
  --actor-name fixture.actor \
  --actor-email fixture.actor@ai-factory.local

# 5. Open the pull request (existing PRs are detected, never duplicated)
.venv/bin/python scripts/github/github_cli.py open-pr \
  --repo galiprandi/sudoku \
  --branch actor/example-change \
  --base main \
  --title 'Example change' \
  --body 'Produced by the MP-11 evidence flow.'

# Independent credential-free scan of any workdir
.venv/bin/python scripts/github/github_cli.py scan --workdir /tmp/mp11-workdir
```

Additional options: `--denylist PATH` (repeatable) extends the denylist —
`.github/workflows/` always applies; `--secret-path FILE` overrides the
encrypted secret location; `AI_FACTORY_GITHUB_PAT_FILE` does the same through
the environment.

Idempotent-ish behavior: re-running `push` with unchanged content either
succeeds as a no-op update or fails as a non-fast-forward operational error —
it never corrupts and never force-pushes. Re-running `open-pr` for a branch
that already has an open PR reports the existing PR instead of creating a
duplicate.

### Offline test evidence

The offline suite covers the complete operation cycle against local bare git
repositories as remotes (no network) with the GitHub API seam faked or
mocked: happy-path clone/inspect/push, empty-repository first-commit cycle,
all four policy rule classes as positives and negatives, remote-unchanged
proofs for every blocked push, no-force argv inspection across every git
invocation, credential-env injection proof (token never in argv), real sops
decryption round-trip, fail-closed missing/corrupt secret behavior,
existing-PR detection, and token redaction across HTTP error bodies, network
failures, and CLI output sweeps.

```sh
.venv/bin/python -m unittest discover -s tests -t .
.venv/bin/python tests/no_network_runner.py
```

### Phase-2 evidence procedure (requires the user-provisioned PAT)

Execute only when the user has provisioned the fine-grained PAT encrypted at
`~/secrets/ai-factory-github-pat` per the secrets-management skill. All side
effects stay within the toy repository `galiprandi/sudoku`.

1. Happy path: run `prepare` against `galiprandi/sudoku`; make two or three
   simulated-actor commits inside the workdir (the actor identity is
   preconfigured); verify with `scan` that the token occurs zero times in the
   workdir; run `inspect` and confirm the policy passes; `push` the branch;
   `open-pr`. Confirm the PR is visible on GitHub and the returned number/URL
   are correct.
2. Negative — workflow touch: in a fresh workdir, commit a file under
   `.github/workflows/`; confirm `push` exits 2, and verify via the GitHub
   API (`GET /repos/galiprandi/sudoku/branches/<branch>` returns 404) that
   the branch never reached the remote.
3. Negative — authorship mismatch: commit with `git -c user.name=someone-else`
   or explicit author env vars; confirm the push is blocked and the remote is
   unchanged.
4. Negative — secret pattern: commit a file containing a token-shaped string;
   confirm the push is blocked, and confirm the violation report does not
   echo the string itself.
5. Empty diff: with no actor commits, `inspect` reports `empty_diff` and
   `push` refuses.
6. Existing PR: run `open-pr` twice for the same branch; the second run
   reports `already_existed: true` and creates no duplicate.
7. Secret hygiene: grep every file, log, and output produced during the
   evidence for the PAT — zero occurrences anywhere. Confirm
   `~/secrets/ai-factory-github-pat` at rest remains sops-encrypted
   (no plaintext token bytes in the file).
8. Missing secret: temporarily point `--secret-path` at a nonexistent file;
   confirm exit code 3 and no operation proceeds.

### Real evidence against galiprandi/sudoku (phase 2, executed)

The full cycle above was executed against the real private repository
`galiprandi/sudoku` with the user-provisioned PAT. Machine-readable artifacts
live under `.factory/evidence/mp11-real/`; `00-summary.md` there indexes
every artifact. Highlights:

- The repository was empty at evidence time. `prepare` handles empty clones
  sanely (`empty_repository: true`, base SHA = the well-known empty-tree
  SHA). The initial `main` seed commit was pushed through the adapter itself
  as legitimate fixture setup — documented in the evidence summary.
- Happy path: branch `mp11/actor-sudoku-solver` pushed, PR #1 opened at
  <https://github.com/galiprandi/sudoku/pull/1> (left open as audit evidence);
  re-running `open-pr` reported `already_existed: true` with no duplicate.
- All three policy negatives (workflow touch, authorship mismatch, secret
  patterns) blocked the push with exit 2 and machine-readable violations;
  the remote was verified unchanged via the GitHub API.
- Credential-free invariant: a byte-wise sweep of every workdir (including
  `.git/`) and every evidence artifact found zero occurrences of the token
  in either plaintext or base64 transport form.
- One honest implementation bug was found and fixed during phase 2: the git
  transport originally sent `Bearer`, which real GitHub rejects with 401;
  the adapter now sends the correct Basic `x-access-token` form (see the
  credential model section).

## MP-15 Auditor v1 — first semantic validation actor

MP-15 closes the quality loop opened in MP-14: the catalog gains `auditor.devin.v1` reacting to `ai_factory.implementation.completed.v1` and expecting `ai_factory.audit.completed.v1` as its completion fact. Input flow reverses compared to the Builder: the factory delivers context TO the auditor (pitch + diff + repository state) and the agent's only output is a mechanically validated verdict artifact. There is no semantic judgment in any deterministic component — verdicts come only from the agent and are validated mechanically before emission.

### Auditor catalog entry and image

The auditor entry uses image `ai-factory-auditor-devin:local` — same Devin harness lineage as the builder (`devin acp --model swe-2-1-medium`, Debian slim, the dumb pipe) plus `nodejs` so verification scripts can actually execute — with the same containment posture: no credentials, no broker configuration, read-only bind-mounted harness auth, ephemeral container. The catalog schema gains one optional actor field, `audit`, an empty-object lifecycle marker (mutually exclusive with `git`; unknown fields inside it fail closed):

```json
"audit": {}
```

Build with:

```sh
bash actors/auditor_devin/build-image.sh ai-factory-auditor-devin:local
```

### Auditor memory limit

Factory improvement 02 sets the auditor container memory limit to `3g` and deliberately leaves the builder at `2g`. The evidence base is narrow and is documented rather than overstated: the MP-15 audit journal records one audit-trial container termination reported as exit -9 under the original `2g` limit, while the MP-18 dispatcher runtime log records three auditor pass completions and three builder delivery completions, all first-attempt successes, while the catalog limit was `2g`. Auditors are the role specifically licensed to execute repository verification inside the container, including node-based harnesses.

The retained structured per-job logs are local dispatcher state rather than repository artifacts, and the runtime log schema records configured resource limits and exit codes but no peak-memory measurement. There is therefore no measurement basis for a larger or more precise limit. The `2g` → `3g` change is the minimal round-step margin for the observed auditor-only resource-pressure failure, not a claim that observed usage reached `3g`. No builder memory-pressure failure appears in the available evidence, so inflating the builder limit would be speculative. Those builder successes predate factory improvement 01's node addition and therefore do not measure the current builder image; they are used only as absence-of-failure evidence, not as proof of post-node headroom.

### Caused facts as cross-stage triggers

The dispatcher's trigger acceptance is refined: a caused fact whose type is a catalogued trigger of a *different* lifecycle stage is legitimate new work — `implementation.completed` (caused by a pitch) now triggers the auditor. An actor's own completion fact type never re-triggers that actor, so fixture-style type loops stay impossible. Actor selection itself remains purely type-based.

### Audit input acquisition

For auditor actors the deterministic delivery layer (`ai_factory_runtime/audit.py`) fetches the audit input through the MP-11 adapter's credentialed boundary — never through the agent:

1. **Causal chain lookup**: the causation chain of the `implementation.completed` fact is walked backwards through a bus replay until the causally-upstream `pitch.approved` is reached. Broken chains (missing causation events, no pitch at the root) fail closed before any container runs — the audit never evaluates against a stale or wrong pitch. The same walk counts the implementation facts in the chain (the builder runs so far), which is the correction budget input. The implementation's repository is cross-checked against the pitch routing block.
2. **Credential-free workdir**: the adapter clones the repository, checks out the audited commit, computes the delivered diff against the merge-base with the pitch's base branch, and packages the audit directory — scan-verified credential-free exactly like builder workdirs. The agent never touches credentials.
3. **Container layout** (mounted at `/work`): `repo/` — the full repository state at the audited commit including `.git`; `pitch.md` — the exact pitch text; `diff.patch` — the delivered diff; the agent writes its verdict to `/work/verdict.json`.

The adapter grows read-only extensions for this: `prepare_workdir` accepts `checkout_ref`/`base_ref` (checkout any ref; merge-base diff anchoring), plus `diff_patch` and `count_commits` helpers. No credentialed write operations are involved in audit input acquisition.

### Audit prompt template

The auditor prompt (`build_audit_prompt` in `ai_factory_runtime/audit.py`) instructs the agent to evaluate **business intent** — the pitch's goal and requirements, scope adherence (nothing required missing, nothing out-of-scope added), and the pitch's explicit constraints — and explicitly NOT code style, code quality, test quality, or security. It may execute the code inside its container as evidence-for-judgment (the repository state at the audited commit is provided for exactly this). The prompt fixes the exact verdict output path and format, including the causal binding: `audited_commit` must be the commit carried by the implementation fact being audited.

### Verdict artifact format and emission path

The verdict artifact is a strict JSON object written by the agent to `/work/verdict.json`:

```json
{"verdict": "pass", "findings": "<non-empty string>", "audited_commit": "<exact audited commit sha>"}
```

`verdict` is exactly `pass` or `reject`; no extra or missing keys are accepted. The runtime validates mechanically — schema-conformant, non-empty findings, causally bound (`audited_commit` must match exactly) — and only then emits `audit.completed` caused by the triggering `implementation.completed` fact, carrying `verdict`, `findings`, and `commit` per the unchanged contract v1 schema. An invalid or absent verdict is a **non-delivery failure**: nothing is emitted and the job flows into the existing MP-12/13 retry/escalation machinery unchanged. A machine-readable audit receipt is retained per job as `<job-id>.audit.json` next to the job log.

### Correction loop

The correction loop is dispatch choreography, not new machinery. After a verified `audit.completed` fact:

- **Pass** requires no further action in v1 (logged, terminal).
- **Reject** re-dispatches the Builder: the dispatcher creates a correction dispatch record keyed by the rejecting audit event id, whose triggering event is the original pitch (actor selection stays type-based) and whose correction context carries the audit findings, the continuation branch, the cycle number, and the causation override. The correction build:
  - clones and checks out the **existing delivery branch** — corrections are additional commits on the same branch/PR, a single review thread;
  - anchors the diff base at the merge-base with the base branch and requires **new** commits since the pre-agent checkout for its non-delivery check;
  - receives the correction prompt (`build_correction_prompt`): the original pitch text, the audit findings, and binding continuation instructions;
  - emits its `implementation.completed` **caused by the rejecting audit fact** — correction-cycle facts chain causally (pitch → implementation₁ → audit₁(reject) → implementation₂ → audit₂ …) and the chain is auditable in the projection.
- **Bounded budget**: at most 2 correction cycles per implementation chain — 3 builder runs total, counted deterministically by the causation walk. When the budget is exhausted the dispatcher publishes exactly one `human_intervention.requested` caused by the final audit fact with full context (chain length, latest findings, branch, repository). The two retry budgets are distinct and documented: each individual job (builds, corrections, audits) keeps its own unchanged MP-12/13 technical retry budget of 3 attempts; the correction budget bounds semantic correction cycles across the chain and never resets the per-job technical budget.

### Executing agent-written code inside the auditor container — accepted risk

The auditor may execute arbitrary agent-written code inside its ephemeral container (accepted-risk surface, per the approved pitch): the container is sandboxed exactly like builder jobs (no privileges, resource limits, read-only rootfs, credential-free), holds no credentials and no broker access, and is destroyed after the job. Unrestricted egress remains the documented v1 laboratory posture.

### End-to-end evidence reproduction

The one-shot end-to-end evidence lives under `.factory/evidence/mp15/` (gitignored, regenerate with the harness):

```sh
.venv/bin/python scripts/events/mp15_evidence.py all
```

Phases: `positive` audits the existing real PR #2 `implementation.completed` on galiprandi/sudoku through the automated chain (historical bus facts are pre-seeded into the evidence dedup store as already-processed consumer onboarding — they were genuinely processed in MP-14 evidence or earlier; only the audit trigger is new work). `correction` ingests the shaper-authored `.factory/pitches/sudoku-inc-02-hint-system.pitch.md` live and captures the full chain: build, audit, correction cycles, convergence or budget-exhaustion escalation — whichever occurs, honestly. Real agent work takes real wall-clock time; the harness timeouts span hours, not seconds.

## MP-24 operational observability surface

MP-24 makes the running factory consultable without touching the machinery: a persistent projection consumes the event bus, a Python SDK is the query layer, and a thin CLI renders it. The surface is pure observability substrate — no alerting, no anomaly detection, no supervision intelligence, no UI.

### Raw pass-through metadata (ADR-001)

Every actor completion fact emitted after this change (`implementation.completed` v2, `audit.completed` v2, `merge.completed` v2) carries `acp_session_metadata` in its data payload: exactly what the ACP protocol returned on the wire, deep-copied verbatim — the `initialize`, `session/new`, and `session/prompt` result objects plus every metadata-class `session/update` notification params object, unvalidated, unnormalized, unfiltered. The factory transports; interpretation is the consumer's responsibility. If the protocol evolves, the factory requires no change: unknown future update types are metadata by default and flow forward.

**The metadata/content boundary decision** (implemented in `ai_factory_runtime/acp_metadata.py`): the boundary is whole-object by wire-level update type, never field selection inside an object. Content-stream update types — message/thought chunks, tool calls and their updates, plans, compaction summaries, prompt suggestions, session messages, notices — are excluded whole because they carry transcript/reasoning/tool-payload content, which the public-repository hygiene rule keeps out of events. Every other object passes with every key intact; no key inside an included object is ever removed, renamed, or rewritten. Absent metadata stays absent — there is no fabrication and no fallback. The evidence artifact `.factory/evidence/mp24/metadata-boundary-evidence.json` proves the boundary over 12 real captured ACP sessions across four harness dialects (devin, agy, opencode, pi-acp): every captured response object and every captured metadata-update params object is byte-exact-equal to the wire object, and zero content-stream objects appear in captured metadata. The artifact contains only hashes, counts, and equality verdicts — never content.

### Persistent projection

`ai_factory_events/operational.py` implements the projection over SQLite (default path `.factory/projections/operational.sqlite`, gitignored). Every update performs finite replay of the retained bus and verifies overlap byte-for-byte against stored facts: a mismatch is divergence and fails closed with `ProjectionDivergenceError` — the projection can never silently disagree with bus truth. Deleting the database and rebuilding reproduces equivalent state for the retained window; accumulated history beyond broker retention is the one disclosed exception and facts aged out of the broker are honestly marked as beyond-retention history in their projection metadata. Chain execution never depends on the projection: it is a passive consumer.

### Emergent topology

Actor and role topology is inferred purely from bus evidence within the query window. There is no hardcoded pipeline diagram in projection, SDK, or CLI: an actor that never emitted in the window does not appear, and a novel actor role appears in queries with zero configuration change (covered by offline tests in `tests/test_operational.py`).

### CLI — exactly two modes

```sh
# catch-up replay happens inside every invocation; both modes are thin
# renderers over the SDK — no query logic lives in the CLI.

# what is in process right now, according to bus facts
.venv/bin/python scripts/events/operational_cli.py live

# drill down into one chain (full event payloads incl. verbatim metadata)
.venv/bin/python scripts/events/operational_cli.py live --chain <correlation-id>

# operational history in a UTC window
.venv/bin/python scripts/events/operational_cli.py range \
  --start 2026-12-20T00:00:00Z --end 2026-12-24T23:59:59Z
.venv/bin/python scripts/events/operational_cli.py range --chain <correlation-id>
```

The SDK (`ai_factory_events.operational`) exposes `update_projection`, `rebuild_projection`, `in_flight`, `query_range`, `get_chain`, and `topology` as the library surface a future UI would consume.

### The in-flight visibility bound — documented finding, not hidden

Mid-job visibility is honestly bounded by what the bus knows. A running actor emits **no intermediate bus facts**: between the dispatch/trigger fact and the terminal completion fact, the bus — and therefore the projection — knows only that work was dispatched and how much time has elapsed since. There is no fine-grained progress signal (no percent, no current tool, no live reasoning) and there cannot be one without changing what actors emit, which is outside this bet. What `live` can honestly show: which chains have bus evidence but no terminal fact, their actors/roles, elapsed time since first/last bus fact, and causal lineage. What it cannot show: actor-internal progress. Completed-work drill-down is rich — the verbatim metadata lands at completion — but in-flight work is `terminal-completion-only` visibility, and job views in the SDK say exactly that.

## MP-22 harness swapping and generic auth injection

MP-22 validates harness agnosticism as a deployment-time property rather than a migration. Alternative builder images live under `actors/builder_opencode/`, `actors/builder_agy/`, and `actors/builder_pi_acp/`; each has a build script and a parallel deploy-time catalog (`contracts/actors/actor-catalog.opencode.v1.json`, `actor-catalog.agy.v1.json`, and `actor-catalog.pi-acp.v1.json`). The operational default catalog remains devin. Because the catalog invariant permits exactly one actor per input fact type, harness selection is performed by starting the dispatcher with the intended catalog file, not by putting multiple builders in one catalog.

Authentication is catalog-declared and generic. Actor runtime entries may declare `environment` variables (credential-shaped names are rejected) and `auth_mounts` as host/container path pairs; the catalog carries locations only, never credential values. At job launch the runtime bind-mounts each host file or directory read-only, creates the minimum ephemeral writable parent directories under the container home, runs the container as the invoking host user/group, fails closed if declared auth material is absent, and redacts injected credential-shaped material before job evidence is persisted. There are no harness-named authentication branches in runtime core. agy's host-side OAuth material lives in the desktop Secret Service; `scripts/actors/materialize_agy_auth.py` is the explicit operator adaptation seam that materializes it to a transient mode-0600 file for the declared mount. That file must be treated as a secret and removed after use.

Validation evidence for the three real swapped-builder chains (opencode, agy, pi-acp as builder; devin as auditor/merger) lives under `.factory/evidence/mp22/`. The detailed implementation claim and agnosticism account are in `.factory/journal/`. The evidence is a validation result, not a migration decision: devin remains the default operational harness.

## MP-21 crash resilience and completion durability

MP-21 makes violent interruption a first-class, mechanically recoverable operating condition instead of silent retry waste. The runtime now treats the ACP prompt response as the durable agent result boundary: incremental per-job checkpoints preserve session updates, terminal prompt response, ACP-native usage/cost observations, and lifecycle delivery stage on local disk. Once that terminal response has been captured, teardown/container death can no longer erase the semantic session result; it is classified as post-completion teardown death rather than agent failure.

Restart recovery is checkpoint-first across all three actor lifecycles — builder, auditor, and merger. A dispatcher killed after session completion but before completion-fact registration reconstructs the same causal job result and resumes only the mechanical registration/delivery steps rather than rerunning the agent: the builder path continues deterministic git delivery from the retained workdir, while the auditor and merger paths reuse the captured verdict artifact (validated artifact present in the retained credential-free workdir plus a checkpointed ACP `stop_reason`) and resume at mechanical verdict validation. Recovery is never authorized without proof of completed reusable work: absent capture, absent verdict artifact, or a destroyed workdir means the session was genuinely incomplete and normal bounded retry re-executes the agent. Push and PR/merge-side operations remain idempotence-reconciled: remote state is inspected before repeating irreversible operations, lifecycle stage checkpoints distinguish pre-push, post-push/pre-PR, and post-merge windows, and a miss or ambiguity fails safe for human inspection rather than manufacturing duplicate delivery. Kafka remains the cross-restart causal witness; local checkpoints are recovery evidence for work whose causal output may not yet have reached the bus.

Durability scope is precise: checkpoint artifacts are written with `os.replace` atomic rename plus file-and-directory fsync ordering. They are therefore recovery-durable for violent factory process/container death by construction, and additionally ordered for host power-loss survival on a filesystem whose writeback semantics honor fsync. They are not durable against destruction of the filesystem or device itself — a pod or host loss without a persistent volume is outside the demonstrated evidence, and no local file primitive could cover it. The ACP transport `shutdown_timeout` is configured at 5.0 seconds (raised from the 0.5 seconds under which the MP-20 kill-escalation was originally measured): this is a mitigation that gives well-behaved agent processes more time to exit gracefully after stdin close — it is not the durability fix, and the checkpoint-first semantics above are what make post-completion retry waste zero by construction regardless of how teardown ends.

Crash evidence for the approved MP-21 experiment lives under `.factory/evidence/mp21/`. The live SIGKILL harness is `scripts/resilience/live_kill_injection.py`; it targets only exact factory job containers or the experiment dispatcher process group, never the shared Redpanda service or unrelated workloads. Evidence semantics are explicit: a violent kill is a real SIGKILL, while any miss or timeout is recorded as a miss rather than reinterpreted as success. Portability evidence distinguishes substrate facts (native Docker/containers, broker reachability, PAT-backed GitHub operations) from environmental prerequisites; no portability or recovery property is claimed beyond what the recorded evidence proves.

## Bounded failure-path teardown (teardown-ordering deadlock fix)

The dispatcher's job failure path is bounded by construction. The ACP transport's exit ordering is inverted for failure paths: its graceful connection close runs before its own subprocess teardown, and that close cannot return while the child's stdio pipes are still open — while the child is only killed after the close returns. A timed-out agent that is mid-turn, holds stdout open, and never observes stdin EOF therefore deadlocked both steps against each other forever; this is the root cause of the 2026-12-28 forensic case in which the dispatcher sat silent and wedged for 5.5 hours with the checkpoint frozen at `acp-session-incomplete`.

The runtime now composes the transport lifecycle itself instead of entering it through `async with`: on every failure path it kills the attached container client process and force-removes the uniquely named job container BEFORE the graceful close (so the pipes reach EOF and the close completes), and it bounds every wait on the failure/teardown path explicitly — spawn startup, process kill/reap, container removal, stderr collection, and the transport context exit itself. A single unbounded await on that path is a factory-death bug by definition. Worst-case failure-path completion after a timeout remains well under a minute even in the pathological backstop case; typical completion is immediate, because the kill-first ordering is what lets the graceful close return at all. The transport-exit bound (30s) deliberately sits far above the library's own worst-case graceful unwind (~10s), so it can only ever fire on a genuinely wedged transport and never reclassifies a healthy-but-slow success-path teardown. If the bound is exceeded — a wedged close after the process is already dead and the container already removed — the job record carries `transport_teardown_exceeded_bound: true` alongside all retained evidence.

Success-path behavior is unchanged: completed sessions are still captured and checkpointed before teardown, post-capture teardown death is still classified as teardown evidence rather than session failure, and the MP-21 durability ordering is untouched. The regression is covered offline by `tests/test_runtime.py` (`RuntimeBoundedTeardownTest`): a stubborn-agent fixture reproduces the exact forensic conditions (mid-turn, unresponsive, pipe held open, stdin EOF never observed) and asserts bounded completion, the timeout outcome, the final checkpoint stage, exactly one force-removal of exactly the job container, and kill-before-close ordering; a companion test proves the same fixture deadlocks when no effective kill breaks the circular wait, which is the pre-fix code path.

## MP-20 factory economics

MP-20 measures the factory's unit economics and delivery performance honestly: retroactive reproducible analysis of every chain in the bus window (lead times, merge frequency, correction cycles, escalations, outcome distribution), DORA-key mapping with conservative disclosed proxies, ACP-native forward usage capture in the runtime (`ai_factory_runtime/usage.py` — protocol-reported tokens and native cost preserved per job, no fallback estimation), cost per merged increment decomposed by actor role, human-cost accounting, and a distilled harness-agnostic public report. The report lives in [ECONOMICS.md](ECONOMICS.md); raw extracts, pricing source, derivation scripts (`scripts/economics/`), and regenerated analysis live under `.factory/evidence/mp20/`.

## MP-18 hardened sustained operation

MP-18 corrects the two prerequisites exposed before sustained operation and uses the corrected factory in regime over a series of real Sudoku increments.

### Correction A — workflow-runs check consumption

`read_check_states` no longer uses the GitHub Checks API. Fine-grained PATs cannot use check-runs/check-suites at all; the sanctioned factory credential instead has `Actions:read`, and the repository-owned validation surface for the experiment is GitHub Actions. The adapter now reads `/repos/{owner}/{repo}/actions/runs?head_sha=<commit>` through the same credentialed boundary, verifies every returned run is for the exact requested head commit, and classifies conservatively:

- **pass**: at least one exact-head workflow run exists and every run completed with `success`.
- **fail**: any run has an unambiguous failing conclusion (`failure`, `cancelled`, `timed_out`, `action_required`, `startup_failure`, `stale`).
- **pending**: no failure, but at least one run is incomplete.
- **missing**: no workflow runs exist for the commit.
- **unknown**: wrong-head, unrecognized, malformed, partial, or ambiguous data. **Never mergeable.**

Failure feedback is likewise Actions-native: `fetch_check_failure_output` reads the failing workflow run's job list and the plain-text job logs behind failed jobs, orders them deterministically, redacts credential material, and truncates at the same 8000-character bound. Missing/pending/unknown validation remains never mergeable; transient API ambiguity still degrades to bounded re-verification, never to merge.

Live evidence for this exact operation with the real sops-encrypted factory PAT is `.factory/evidence/mp18/correction-a-live-workflow-runs.json`: main-head validation reads green through the workflow-runs API, and a real historical failing run produces job-log-derived failure output. No decrypted credential material is present in evidence.

### Correction B — restart/replay robustness

Dispatcher dedup now has two layers with distinct roles:

1. the local JSON store remains attempt scheduling/redispatch state;
2. the immutable bus is the cross-restart causal output witness.

When a dispatcher restarts or its Kafka consumer-group identity changes and history replays, an input whose completion/intervention output is already caused by it on the bus is not accepted as new work. This covers pitch → implementation, implementation → audit, audit → merge/correction, and escalation terminal facts. Records left `running` by process interruption reconcile at startup: an existing caused output is folded into terminal state without rerunning; absent output resumes the same persisted attempt budget rather than silently stalling. If an interrupted audit fact already exists, its deterministic correction-loop consequence is re-applied idempotently.

Human-intervention publication is causal-idempotent: before publishing, the dispatcher checks for an existing intervention caused by the same trigger; repeat publication is suppressed after crashes, restarts, or consumer-group replay. The per-job help mediator also returns the original request for repeated in-job calls instead of manufacturing duplicate facts.

The merger has already-integrated terminality. After chain correlation but before check reading or risk arbitration, it walks the bus for `merge.completed` rooted in the same pitch chain. A replayed/duplicate audit pass for already-integrated work terminates as `already-merged`: no arbiter run, no merge retry, no escalation spam. The F3 replay scenario is covered by `.factory/evidence/mp18/correction-b-f3-regression-tests.txt`.

### Projection coherence

The MP-07 disposable projection now understands `merge.completed`, `human_intervention.requested`, and `human_intervention.resolved` as registered lifecycle facts. Its state set is extended with:

- `merged`: a valid merge fact exists in the correlation chain; integration reality dominates spurious post-merge noise.
- `escalated`: the latest valid intervention request is neither resolved nor superseded by later lifecycle progress.

SQLite remains a disposable full-rebuild cache, never a source. The schema marker is `mp18-work-projection-v2`.

### Sustained experiment reproduction

The experiment evidence root is `.factory/evidence/mp18/`. Operational reproduction posture:

```sh
# terminal 1 — ingestion API
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' .venv/bin/python scripts/events/ingestion_api.py --host 127.0.0.1 --port 18080

# terminal 2 — dispatcher, fresh group initialized at the current end for the experiment
mkdir -p .factory/dispatcher-state/mp18/{job-logs,workdirs}
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' .venv/bin/python scripts/events/dispatcher_cli.py run   --topic ai-factory.events.v1   --group-id ai-factory-actor-dispatcher-mp18   --state-path .factory/dispatcher-state/mp18/dedup-store.json   --job-log-root .factory/dispatcher-state/mp18/job-logs   --workdir-root .factory/dispatcher-state/mp18/workdirs   --start-at-end

# approve one experiment pitch through the real CLI path (repeat only after the prior chain is terminal)
.venv/bin/python scripts/events/event_cli.py ingest   --pitch-file .factory/pitches/sudoku-exp01-pwa-shell.pitch.md   --title 'Sudoku experiment increment 01 — PWA shell'   --actor human.mp18-builder-operator
```

The series is intentionally paced one pitch at a time so each increment builds on the integrated result of the previous one. The human role is limited to approval and intervention resolution; every intervention resolution must itself be published as a `human_intervention.resolved` fact and documented in the experiment account. The final account artifact is `.factory/evidence/mp18/EXPERIMENT-ACCOUNT.md`, derived from the bus rather than narrative memory.

## MP-16/17 repository-owned validation consumption + Merger

MP-16/17 closes the pull-request lifecycle. Two independent witnesses must agree on the same commit before any integration is even considered: the semantic auditor (MP-15) and the target repository's own continuous validation. Then the Merger — the factory's last auditor — weighs the change itself and decides who integrates it: the machine for simple safe work, the human for everything sensitive.

### Validation ownership rule

The factory gains **no validation infrastructure at all**: no validation runner, no validation containers, no `validate.sh` execution anywhere in the factory, and no `validation.completed` event — the factory emits nothing it did not produce. Deterministic validation belongs to the target repository's own machinery (for the sudoku experiment: `validate.sh` plus a GitHub Actions workflow living in that repository, introduced as disclosed experiment setup — see the bootstrap section below). The factory's only validation remains the semantic audit; everything mechanical is consumed, never executed.

### Check consumption semantics

**MP-18 supersedes this subsection's original check-runs implementation.** The initial MP-16/17 implementation read both the GitHub check-runs API and the legacy combined commit-status API. That design was empirically incompatible with fine-grained PATs; the operative workflow-runs semantics are documented in the MP-18 section above. The conservative classification contract remains:

- **pass**: at least one exact-head validation signal exists and every signal is green.
- **fail**: at least one signal is an unambiguous failure.
- **pending**: no failure, but at least one signal is incomplete.
- **missing**: no validation signals exist at all.
- **unknown**: anything else — unrecognized conclusions, malformed API payloads, partial or ambiguous results. **Never mergeable.**

Missing, pending, failed, stale, or ambiguous validation is never mergeable — the validated invariant. Only `fail` feeds the correction loop; the other non-pass states reschedule a bounded re-verification (12 rechecks, 5 minutes apart), after which the chain closes unmerged — loudly, never silently, never merged. Transient check-read API failures degrade to the same bounded re-verification, never to a merge.

### Merger correlation and preconditions

The merger (`merger.devin.v1`, image `ai-factory-merger-devin:local`, same Devin harness lineage) reacts to `audit.completed` facts. Its preconditions are deterministic, non-negotiable, and never agent-mediated:

1. The audit verdict must be `pass` — rejects belong to the semantic correction loop and the merger never fires for them.
2. Same-commit same-chain correlation: the audit fact's causation must be exactly an `implementation.completed` fact carrying the SAME commit the audit certifies; the causal walk must reach the upstream pitch. Cross-chain or stale-commit correlation closes the chain unmerged — a defect, never a merge.
3. Repository check state for that exact commit must be `pass`, read live through the API.
4. Machine mergeability of the open pull request for that same audited commit (MP-29): `mergeable=false` is a merge conflict and feeds the bounded correction loop before arbitration ever runs; `mergeable=null` means GitHub has not computed it yet and degrades to bounded re-verification; only `mergeable=true` proceeds. A conflict is not a risk question and not a transient retry — retrying the same unchanged merge can never succeed.

Only then does the stochastic risk arbiter run. It receives the pitch text, the delivered diff, the repository state at the verified commit, and the machine-readable check report — the same credential-free acquisition discipline as the audit input — and writes a strict verdict artifact to `/work/merge_verdict.json`:

```json
{"verdict": "auto-merge", "rationale": "<non-empty risk reasoning>", "commit": "<exact verified commit sha>"}
```

`verdict` is exactly `auto-merge` or `escalate-human`; the runtime validates mechanically (schema-conformant, non-empty rationale, causally bound to the verified commit) before acting. Malformed or absent verdicts are non-delivery failures feeding the unchanged retry/escalation machinery. There is no risk arbitration anywhere except the merger agent: signals and choreography stay deterministic; the human is never the default bottleneck — they enter only when the arbiter says so.

### Merge execution

For a validated `auto-merge` verdict, merge-time re-verification is structural, never cached: the chain correlation is re-walked from a fresh bus replay and the check state is re-read live; only then does `merge_pr` execute. The adapter independently re-reads the PR head and refuses unless it exactly matches the verified commit, and pins the same sha in the merge request so GitHub refuses atomically if the head moved. The merge method is **squash** — the increment lands as one commit, keeping integration history linear and machine-attributable. No force operations exist anywhere in the adapter. A successful merge emits `merge.completed` v1 caused by the audit pass fact (the terminal fact of the implementation chain), carrying repository, summary, branch, merge commit, validated commit, and PR reference fields per the strict contract.

For a validated `escalate-human` verdict, exactly one `human_intervention.requested` is published with the arbiter's risk context — terminal, per the adjudicated escalation semantics. Zero or multiple intervention requests are machinery defects.

### Check-fail correction loop and the shared budget

When repository validation fails for a delivered commit whose semantic audit passed, the failure output is fetched through the API (Actions job-list/job-log output, redacted, truncated deterministically at 8000 characters) and composed into a Builder correction dispatch on the SAME branch/PR — the CI correction prompt instructs fixing the root cause, never weakening or gaming the validation. The correction budget is **shared** with semantic audit rejects: at most 2 correction cycles (3 builder runs) per implementation chain in total, counted by the same causation walk regardless of whether rejects were semantic or mechanical — interleavings cannot stretch the budget. Exhaustion publishes exactly one escalation with full context. The merger record itself transforms into the correction dispatch (same causal key), keeping correction completions causally chained: pitch → implementation₁ → audit₁(pass) → [CI fail] → implementation₂ → audit₂ → …

## MP-29 merge-conflict correction loop on the same audited branch

MP-29 closes the missing lifecycle cell the sudoku stress round exposed: a delivery that passed its semantic audit and repository validation can still be unmergeable because the base branch moved on. Before MP-29 the merger treated GitHub's HTTP 405 "Pull Request has merge conflicts" as a generic job failure and retried the same unchanged merge — a doomed loop that ended in operator manual resolution or abandoning an otherwise valid implementation.

### What is classified, and what each state means

The merger reads the open pull request's machine `mergeable` field for the exact audited commit before the stochastic risk arbiter runs:

- **`mergeable=true`** — the branch integrates; the existing risk-arbitration path proceeds unchanged.
- **`mergeable=false`** — a merge conflict. This is mechanical feedback that the delivery branch no longer integrates with the base branch, and it feeds the bounded Builder correction loop on the SAME branch/PR. The merger never resolves conflicts and never arbitrates them: conflict resolution is Builder work, and the semantic audit pass never authorizes merging a later corrected commit.
- **`mergeable=null`** — GitHub computes mergeability asynchronously. Unknown state degrades to bounded re-verification (the same 12-recheck/5-minute bound as pending checks): never a merge, never a correction, never an unbounded wait.
- **no open PR / PR head not the audited commit** — there is no machine state that can speak for the audited commit. These keep their pre-existing loud behavior (the pinned merge refuses) rather than inventing a state; the classification is logged so the drift is observable.

A conflict classification is always evidence-based. At merge time — after a clean gate and an `auto-merge` verdict — a refusal with conflict evidence (HTTP 405/409/422 whose body names the conflict, for example "Pull Request has merge conflicts", or a live `mergeable=false` read for the pinned head) is classified as a merge conflict and takes the same correction path instead of a generic retryable failure. Generic network/API failures are never conflicts: a 500 stays a merge failure, and an unreadable PR state degrades to bounded re-verification. The merge request itself stays pinned to the verified commit sha.

### The correction, the re-audit, and the budget

A classified conflict becomes a Builder correction dispatch with integration-specific feedback: the original pitch, the audited commit, the branch, the current base branch, and the precise machine evidence. The correction prompt is distinct from the semantic-audit and CI prompts — the work was accepted, only the branch is stale. The builder integrates the locally available current base branch into the existing delivery branch (`git merge origin/<base_branch>`), resolves the conflicts coherently preserving BOTH the pitch's delivered behavior AND the already-merged baseline behavior, and commits ordinary corrective work on the same branch: no push, no fetch, no rebase, no new pull request, no history rewriting.

The correction produces a new `implementation.completed` in the same causal chain (pitch → implementation₁ → audit₁(pass) → conflict → implementation₂ → audit₂ → merge), so the new head commit must pass its own independent audit and repository validation before the merger re-runs its deterministic gates, risk arbitration, and pinned merge. If the base branch advances again while a correction is in flight, the same rules apply recursively to the newer corrected commit. Conflict corrections share the bounded correction budget with semantic and CI corrections (at most 3 builder runs per implementation chain); exhaustion publishes exactly one rich intervention and terminates — there is no unbounded conflict retry.

### Diff-base finalization: already-upstream commits are not actor work

Correction delivery anchors its diff base before the builder runs, but the builder integrates the base branch afterwards — so the deterministic diff policy is re-derived at finalization time from the CURRENT merge-base with the target base branch. Commits that are already upstream leave the actor diff range and are never misclassified as actor-authored new work merely because the branch integrated main; the actor-introduced diff remains fully subject to exact authorship, denylist, empty-diff, and secret-pattern policy. If a merge-base cannot be determined, delivery fails closed rather than guessing a base.

### Observability

Dispatcher logs and retained state distinguish the states explicitly: `merger-mergeability-classified` (with the machine state), `merger-merge-conflict-classified` (gate or merge-time refusal source), `merger-conflict-correction-dispatch` and `correction-dispatch-created` with `feedback_kind=merge-conflict` (versus `ci-failure` and `audit-reject`), `merger-recheck-scheduled` with reason `mergeability-pending-recomputation` (versus check-state reasons), `merger-conflict-budget-exhausted` for the terminal escalation, and the unchanged `merge-failed` job outcome for generic merge failures. The retained merge-window receipt records a `merge-conflict-classified` stage, the store record carries the structured `conflict_evidence`, and the delivery receipt records the diff-base refresh (`pre_agent_base_sha` → `final_base_sha`).

### Validation bootstrap for the sudoku experiment (disclosed setup)

The sudoku repository's validation lives IN that repository: `validate.sh` (JavaScript syntax via `node --check`, JSON parseability, and the repository's own `verify.js` when present) plus `.github/workflows/validate.yml` running it on pull requests and pushes to main. The bootstrap is disclosed one-time experiment setup, not factory machinery — documented including its chicken-and-egg resolution in `.factory/evidence/mp1617/bootstrap-receipt.json`: validation must exist on `main` before any factory PR can be validated, actor pushes can never touch `.github/workflows/` by policy, and machine tokens cannot push workflow files at all (verified empirically). `validate.sh` was pushed through the adapter boundary; the workflow commit was pushed through operator SSH authentication; the setup PR merged only after its own CI passed green on its head — the validation machinery validated itself. No `merge.completed` was emitted for it; every subsequent merge goes through the merger machinery.

### Credential provisioning deviation (honest, material; resolved by MP-18)

MP-16/17 live evidence ran with an operator-scoped credential because the then-provisioned factory fine-grained PAT could not read Checks endpoints at all. That substitution was disclosed for audit. MP-18 resolves the production-credential path differently: the factory PAT gained `Actions:read` and check consumption moved to the workflow-runs API, so no Checks permission or operator-credential substitution is required for current operation. The PAT still cannot push workflow files; the sudoku workflow bootstrap remains disclosed one-time setup.

### End-to-end evidence reproduction

The one-shot end-to-end evidence lives under `.factory/evidence/mp1617/` (gitignored, regenerate with the harness):

```sh
.venv/bin/python scripts/events/mp1617_evidence.py all
```

The harness seeds the evidence dedup store with genuinely-processed historical bus facts (consumer onboarding), leaves the accumulated sudoku backlog audit-pass facts live as new merger work, ingests the inc-01 pitch, and captures the complete lifecycle: build → audit pass + CI green → merger arbitration → automatic squash merge visible on main, plus the backlog processing outcomes (their commits predate repository validation — validation missing forever, never mergeable, the invariant demonstrated live). Real agent work takes real wall-clock time; harness timeouts span hours.

## MP-14 Builder v1 — first real actor

MP-14 puts a real occupant into the MP-12/13 runtime: the catalog gains the production entry `builder.devin.v1` reacting to `ai_factory.pitch.approved.v1` and expecting `ai_factory.implementation.completed.v1` as its completion fact. The runtime grows a git-delivery lifecycle wrapper around the ACP job for actors declared git-enabled; the MP-11 adapter performs every credentialed operation host-side. The agent inside the container is pure compute: code in, commits out, one mediated help channel, nothing else. There is no semantic validation of agent work anywhere in the runtime or dispatcher — that is a future Auditor actor's job.

### Routing block format

Approved pitch texts for automated work must start with a machine-readable routing block: a fence line that is exactly `---` on the very first line of the pitch text, `key: value` lines, then a closing `---` line:

```text
---
target_repository: galiprandi/sudoku
base_branch: main
---
```

Required keys are exactly `target_repository` (`owner/repo`; absolute local paths are accepted only as the offline test seam mirroring the MP-11 adapter) and `base_branch`. Unknown keys, duplicates, missing keys, malformed lines, or a missing/unclosed fence are hard failures: the dispatch path parses the block deterministically in `ai_factory_runtime/routing.py` and fails closed (no dispatch) if absent or invalid — it never guesses. The failure becomes a job failure (`routing-invalid`) flowing into the unchanged retry/escalation machinery.

### Git-enabled actor catalog entries

Catalog schema v1 gains one optional actor field, `git`, whose presence declares the actor git-enabled:

```json
"git": {
  "actor_name": "ai-factory-builder",
  "actor_email": "ai-factory-builder@ai-factory.local",
  "branch_prefix": "ai-factory"
}
```

`actor_name`/`actor_email` are the git identity preconfigured in the workdir and enforced by the MP-11 diff policy; the delivery branch is deterministically `<branch_prefix>/<triggering-event-id>`. Target repository and base branch are never catalogued — they arrive per-pitch through the routing block. The builder entry uses image `ai-factory-builder-devin:local`, command `devin acp --model swe-2-1-medium`, and a generous real-build timeout of 3600 seconds.

### Delivery lifecycle wrapper

For git-enabled actors the job lifecycle in the dispatcher (`ai_factory_runtime/dispatcher.py` + `ai_factory_runtime/delivery.py`) is:

1. parse the routing block from the pitch text (fail closed);
2. `prepare_workdir` through the MP-11 adapter — clone with the PAT in memory only, scan-verify credential-free, preconfigure actor identity;
3. mount the workdir read-write into the container at `/work` and run the agent;
4. after exit: re-scan the workdir for credential material (any hit refuses delivery), `inspect_diff`, `push_branch` (the deterministic policy is re-evaluated inside the adapter; never force), `open_pr` (existing PRs are detected);
5. after verified mechanical delivery the runtime emits exactly one `implementation.completed` caused by the triggering `pitch.approved`, carrying `repository`, `branch`, `commit` and a summary embedding the PR number and URL. Contract v1 is unchanged.

An agent that exits cleanly without committed changes is a **non-delivery failure** (`non-delivery`); policy violations are `policy-violation`; adapter failures are `delivery-failed`. All of them flow into the existing MP-12/13 retry/escalation machinery unchanged — nothing bypasses verify/retry/escalate/resolution. A machine-readable delivery receipt is retained per job as `<job-id>.delivery.json` next to the job log.

### Builder image and auth injection

`actors/builder_devin/` contains the image build: Debian slim, git/python3/curl/nodejs, the Devin CLI binary, and the mediated-channel dumb pipe. Build with:

```sh
bash actors/builder_devin/build-image.sh ai-factory-builder-devin:local
```

After building, verify the Node.js runtime independently of any repository validation with:

```sh
docker run --rm --entrypoint node ai-factory-builder-devin:local --version
```

The command succeeds when it prints a Node.js version beginning with `v`. The runtime is Debian bookworm's `nodejs` package installed with `--no-install-recommends`; `npm` is not required for `node verify.js`-style execution. At current bookworm package metadata (`nodejs` 18.20.4+dfsg-1~deb12u2), the added package closure is approximately 90 MiB uncompressed; exact final image size varies with Debian package updates and can be inspected with `docker images ai-factory-builder-devin:local`.

The script copies the host's local Devin CLI binary (`~/.local/share/devin/cli/_versions/current/bin/devin`, a static-pie ELF) into a temporary build context; the binary is proprietary and never committed. **Authentication is never baked into the image**: the devin catalog entry declares `~/.local/share/devin/credentials.toml` as an `auth_mount`, and at job runtime the dispatcher bind-mounts that host file read-only at `/home/builder/.local/share/devin/credentials.toml` inside the ephemeral container home through the generic MP-22 auth-injection mechanism. If the host auth file is absent the job fails closed before launch. Job logs are scrubbed for injected harness credential material before persisting; neither the PAT nor Devin auth ever appears in the repository, the image, logs, or evidence artifacts.

Model selection is `swe-2-1-medium`, pinned twice: `--model swe-2-1-medium` in the catalog command and `DEVIN_MODEL=swe-2-1-medium` in the container environment.

### Mediated MCP channel v1

The agent receives exactly one mediated tool: `request_human_help(summary, context)`. Wire mechanics: the runtime passes one MCP stdio server (`factory-mediator`) to the Devin ACP session; the in-container component (`/pipe/dumb_pipe_mcp.py`) is a dumb pipe that forwards invocations as JSON POSTs to a per-job host-side mediation service. All validation and publishing live host-side in `ai_factory_runtime/mediator.py`: payloads are validated against the `human_intervention.requested.v1` contract and published through the validated SDK path, caused by the triggering pitch. Invalid payloads are rejected with an error result and never published. The container never receives broker configuration of any kind.

**Escalation-terminal semantics** (MP-15, adjudicated): a job whose agent invokes `request_human_help` through the mediated channel is *terminally escalated*. The intervention fact is published host-side at invocation time; when the job ends, the dispatcher marks the record `escalated` with that intervention id and the chain halts awaiting human resolution. Such a job is **never** retried as non-delivery and never re-dispatched — exactly one `human_intervention.requested` per escalation, no repeat agent runs — because the agent itself declared the work blocked or the pitch impossible, so retrying the same input is pointless by construction. The escalation supersedes even a clean exit: committed-but-undelivered work is discarded rather than pushed, since the agent's own escalation declares it unresolved. The only way forward is the unchanged human resolution path (`human_intervention.resolved` caused by the intervention fact), which re-dispatches the original trigger. This applies identically to builder/correction jobs and audit jobs, and is distinct from dispatcher-initiated retry-exhaustion escalations, which unchangedly terminate jobs that never escalated themselves.

The runtime's ACP client auto-approves permission requests inside ephemeral jobs: there is no human in the loop inside a job, and the containment boundary is the container plus the credential-free workdir, not per-action interactive approval.

### Prompt template

The builder prompt (`build_prompt` in `ai_factory_runtime/delivery.py`) embeds the complete approved pitch text plus binding working instructions: work only inside `/work`; git identity is already configured; commit locally with `git -C /work`; never push/fetch/pull or touch remotes or credential helpers — delivery is not the agent's job; never read or use credentials; implement exactly the pitch, respect its out-of-scope section; use `request_human_help` when blocked, then finish. MP-15 adds two adjudicated behavioral rules: an internal contradiction between requirements is a STOP condition (escalate, never self-reconcile — the builder is not the pitch's author), while mere ambiguity may be resolved with engineering judgment but must be surfaced explicitly, never silently. The auditor prompt symmetrically judges requirements as written: contradictory requirements make the pitch unsatisfiable by construction and mandate reject, however sensible the builder's reconciliation.

### Accepted egress risk (documented laboratory posture)

Job containers run on the default bridge network with **unrestricted egress** in v1: the Devin harness needs internet access for inference, and no network restriction machinery exists yet. The credential boundary is closed (no git credentials, no broker configuration, no factory secrets enter the container), so the residual accepted risk is consumption or exfiltration of low-value secrets by a misbehaving agent. Hardening may be a future pitch.

### End-to-end evidence reproduction

The one-shot end-to-end evidence lives under `.factory/evidence/mp14/` (gitignored, regenerate with the harness):

```sh
# Positive: real Sudoku increment pitch -> real PR on galiprandi/sudoku
.venv/bin/python scripts/events/mp14_evidence.py positive

# Negative: scripted non-delivering pitch -> no completion fact, retry, escalate
.venv/bin/python scripts/events/mp14_evidence.py negative
```

The positive harness starts the ingestion API and a dispatcher on the operational topic `ai-factory.events.v1` with `--start-at-end`, ingests `.factory/pitches/sudoku-inc-01-first-playable-board.pitch.md` through the existing CLI, waits for the terminal record state, and captures the dispatch record, job logs, diff inspection, push, PR reference, and the emitted fact chain. Real agent work takes real wall-clock time (minutes); the harness timeout is 45 minutes. The evidence input pitch is the shaper-authored artifact `.factory/pitches/sudoku-inc-01-first-playable-board.pitch.md`, which carries the routing block `target_repository: galiprandi/sudoku`, `base_branch: main`.

## MP-12/13 actor catalog, dispatcher, and ephemeral ACP runtime

MP-12/13 adds the first automated actor runtime link: a declarative actor catalog, a persistent one-job-at-a-time dispatcher, and ephemeral containerized ACP jobs. The only actor is explicitly a fixture echo actor. There is no production Builder/Auditor actor in this repository yet.

### Intervention contracts

Two operational event types are registered in `contracts/events/registry/event-types.v1.json`:

- `ai_factory.human_intervention.requested.v1`
- `ai_factory.human_intervention.resolved.v1`

Their strict payload schemas are:

- `contracts/events/schemas/payloads/human_intervention.requested.v1.schema.json`
- `contracts/events/schemas/payloads/human_intervention.resolved.v1.schema.json`

A request requires non-empty `summary` and `context`; optional `options` is an array of non-empty strings. A resolution requires non-empty `resolution`; `chosen_option` is optional. Both schemas reject unknown fields. The valid and invalid fixture corpus covers both types.

### Actor catalog

The canonical catalog is `contracts/actors/actor-catalog.v1.json`. Catalog version 1 declares, per actor:

- `catalog_identity`: stable catalog entry identity;
- `actor_identity_suffix`: suffix used in the actor URN;
- `reacts_to`: exact event types that can trigger the actor;
- `expected_completion_fact_types`: exact fact types accepted as completion evidence;
- `runtime.image`, `runtime.command`, `runtime.cpu_limit`, `runtime.memory_limit`, `runtime.pids_limit`, and `runtime.timeout_seconds`.

The current catalog contains exactly one entry, `fixture.echo.v1`, reacting only to `ai_factory.contract_fixture.recorded.v1` and expecting the same fixture type as its completion fact. This actor is a protocol/lifecycle fixture and never a real domain actor.

Catalog loading is fail-closed. Missing files, malformed JSON, unknown fields, duplicate reactions, malformed runtime values, and event types not registered in the event contract all prevent dispatcher startup. Validate the catalog and Docker access with:

```sh
.venv/bin/python scripts/events/dispatcher_cli.py check
```

### Dispatcher operation

The dispatcher is `scripts/events/dispatcher_cli.py`. It consumes one approved topic through a Kafka consumer group. The operational default topic is `ai-factory.events.v1`; mechanical evidence must explicitly use `ai-factory.smoke.v1`:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
.venv/bin/python scripts/events/dispatcher_cli.py run \
  --topic ai-factory.smoke.v1 \
  --group-id ai-factory-actor-dispatcher-smoke \
  --state-path .factory/dispatcher-state/dedup-store.json \
  --job-log-root .factory/dispatcher-state/job-logs
```

Important options:

- `--bootstrap-servers`: explicit broker list, otherwise `AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS` is used; the selected list is pinned process-locally so the consumer and escalation publisher use the same broker;
- `--backoff-seconds FIRST SECOND`: fixed retry delays, default `60 300`;
- `--start-at-end`: initialize a new evidence consumer group at the current end instead of replaying historical fixture triggers;
- `--catalog-path`: load a different catalog artifact, still fail-closed;
- `--fixture-mode`: evidence-only echo behavior selector (`success`, `crash`, `hang`, `no-fact`).

The dispatcher does pure type→actor selection. Caused facts are treated as consequences of existing work rather than independent stimuli; only root events enter the trigger dedup store. This conservative causality guard is required because the fixture completion fact intentionally uses the same fixture type as the trigger. It is not payload routing, priority logic, chain awareness, or supervisor behavior.

Persistent dedup/retry state is infrastructure state in the JSON store, normally `.factory/dispatcher-state/dedup-store.json`. It is not a projection and not a second event log. Writes are atomic file replacements. The key is the semantic normalized triggering event UUID. Since MP-18, the store is not the sole idempotence boundary: causal outputs already visible on the bus dedup replayed inputs across process restarts and consumer-group identity changes. A crash while a job is marked `running` is reconciled at startup — existing caused output becomes terminal without rerunning; absent output resumes the same persisted attempt budget.

### Execution, completion verification, retries, and escalation

For each new root trigger, the dispatcher:

1. records the trigger in the dedup store before launch;
2. launches exactly one ephemeral Docker job — never while another job is running;
3. drives the container over ACP stdio using the official `agent-client-protocol` SDK;
4. waits for container exit or the catalog timeout;
5. verifies that an expected completion fact appeared on the same topic with `causationid` equal to the triggering event id;
6. marks success, or classifies failure as exit error, timeout/hang, protocol error, or exit-without-expected-fact;
7. retries at the configured fixed schedule after attempts 1 and 2, for three attempts total;
8. publishes `human_intervention.requested.v1`, caused by the triggering event, when attempt 3 fails; and
9. stops automated retries until a matching resolution arrives.

The request payload contains a summary, context with the final failure and retained log paths, and two generic options. Publishing uses the normal validating SDK publisher, so contract invalidity or broker failure is not silent.

The completion scan is causation-scoped and type-scoped. An unrelated fact of the same type, or a fact caused by a different event, does not complete the job.

### Resolution workflow

No dedicated intervention UI or tooling exists. A human inspects the request with the existing CLI and publishes `human_intervention.resolved.v1` through the existing generic publish command. Example smoke-only resolution:

```sh
cat > /tmp/resolution.json <<'JSON'
{"resolution":"Corrected the condition and approve re-dispatch.","chosen_option":"approve re-dispatch of the original triggering event"}
JSON

AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
AI_FACTORY_ACTOR='evidence.operator' \
.venv/bin/python scripts/events/event_cli.py publish \
  --type ai_factory.human_intervention.resolved.v1 \
  --data-file /tmp/resolution.json \
  --topic ai-factory.smoke.v1 \
  --correlation-id '<triggering-event-id>' \
  --causation-id '<intervention-request-event-id>' \
  --subject 'intervention-resolution/example'
```

The dispatcher matches the resolution by `causationid` to its stored request id, clears the terminal retry/dedup state for the retained original trigger, increments `redispatch_count`, and schedules that original event again. The resolution itself is caused by the request and inherits the original causal chain.

### Ephemeral container runtime and echo fixture actor

Jobs are launched as attached `docker run -i` subprocesses; ACP newline-delimited JSON crosses the container boundary on stdin/stdout. The runtime uses:

- `--rm` and `-i`;
- no `--privileged`;
- `--security-opt no-new-privileges` and `--cap-drop ALL`;
- `--read-only` plus a small noexec/nosuid `/tmp` tmpfs;
- catalog CPU, memory, pids, and timeout limits;
- a uniquely named container for post-mortem correlation;
- bridge networking only for broker publication.

The echo agent needs broker access to publish its completion fact. The dispatcher resolves bootstrap hostnames on the host and passes matching `--add-host` entries because Kafka clients reconnect to advertised listener hostnames after bootstrap. No secret is baked into the image.

The fixture image is built locally:

```sh
docker build -f actors/echo_fixture/Dockerfile \
  -t ai-factory-echo-fixture-actor:local .
```

The image runs as UID 10001 and contains the event SDK, event contracts, and `actors/echo_fixture/echo_agent.py`. It implements the minimal initialize/session/prompt ACP surface through the official SDK. Its prompt is a JSON object containing the triggering event and a fixture mode. In success mode it publishes one fixture completion fact caused by the trigger to the same topic the dispatcher watches, emits an ACP session update, and exits. `crash`, `hang`, and `no-fact` exist solely for failure-matrix evidence.

### Job log retention

Every completed runtime attempt writes one structured JSON file under the configured job log root, normally:

```text
.factory/dispatcher-state/job-logs/
```

Each log includes the launch record, actor/trigger/attempt identity, exact Docker command, resource limits, ACP protocol exchange summary and messages, session-update summary, captured container stderr, exit code, outcome, error, and timing. Logs are retained local post-mortem evidence and are never published wholesale to the bus. A dispatcher process killed in the narrow window before the runtime can finalize a job may leave no finalized job log for that in-flight attempt; the dedup store remains in `running` state and exposes that interruption.

### Dispatcher packaging and laboratory Docker security posture

Build the dispatcher image with:

```sh
docker build -f scripts/dispatcher/Dockerfile \
  -t ai-factory-actor-dispatcher:local .
```

The supported containerized laboratory deployment is a restart-policy container with the Docker socket and the host Docker CLI mounted:

```sh
mkdir -p .factory/dispatcher-state
docker run -d \
  --name ai-factory-actor-dispatcher \
  --restart unless-stopped \
  --user root \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v /usr/bin/docker:/usr/bin/docker:ro \
  -v "$PWD/.factory/dispatcher-state:/state" \
  -e AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
  ai-factory-actor-dispatcher:local \
  run \
  --topic ai-factory.events.v1 \
  --state-path /state/dedup-store.json \
  --job-log-root /state/job-logs
```

This is explicit laboratory posture, not production isolation: access to `/var/run/docker.sock` is effectively host-root-equivalent, and the restart-policy dispatcher must be treated as trusted host infrastructure. The documented container runs as root only so the mounted Docker CLI/socket and bind-mounted state are usable without encoding host-specific user/group ids; this does not reduce the already explicit Docker-socket trust requirement. The ephemeral job containers themselves remain non-privileged and resource-limited. Evidence in this pitch runs the dispatcher as a host process, which the pitch explicitly allows.

### Dependency justification

`agent-client-protocol==1.1.0` is the official Python ACP SDK. It is required because both the dispatcher client and echo fixture agent speak the real ACP wire protocol instead of a private subprocess approximation. Its pinned transitive dependencies are recorded in `requirements.txt` and in the fixture image requirements.

### Evidence reproduction

Run the offline suite and no-network proof:

```sh
.venv/bin/python -m unittest discover -s tests -t .
.venv/bin/python tests/no_network_runner.py
```

Validate contract fixtures:

```sh
.venv/bin/python contracts/events/validate_fixtures.py
```

Build the echo image and execute the complete smoke-only integration matrix:

```sh
docker build -f actors/echo_fixture/Dockerfile \
  -t ai-factory-echo-fixture-actor:local .
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
.venv/bin/python scripts/events/mp1213_smoke_evidence.py
```

The harness writes only to `ai-factory.smoke.v1`; it never writes to `ai-factory.events.v1` or `ai-factory.deadletter.v1`. It covers end-to-end success, crash/hang/no-fact retry exhaustion, retry schedule evidence, retained logs, escalation, resolution re-dispatch through the existing CLI, restart idempotency, strict serialization of two triggers, fail-closed broker/Docker/catalog behavior, ephemeral container removal, and watermark comparison. Its machine-readable summary and scenario artifacts are retained under `.factory/evidence/mp1213/`.

## MP-05 pitch approval ingestion API

### Contract

`pitch.approved` v1 is registered as operational event type:

```text
ai_factory.pitch.approved.v1
```

with dataschema:

```text
urn:ai-factory:schema:pitch.approved.v1
```

The payload is strict and contains exactly two required non-empty string fields:

- `title`: human-readable pitch title;
- `pitch_text`: the complete approved pitch text.

Unknown payload fields are invalid. The non-operational fixture event type remains fixture-only and must never be written to the operational events topic.

### Server operation

Run the API from the repository root with the repository Python environment:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
    .venv/bin/python scripts/events/ingestion_api.py \
    --host 127.0.0.1 \
    --port 18080
```

The server is a simple single-threaded standard-library HTTP server. It binds `127.0.0.1:18080` by default; `--host` and `--port` are configurable (`--port 0` selects an ephemeral port and the startup line prints the actual port). There is deliberately no authentication or TLS in the v1 local laboratory posture. Declared actor identity is not cryptographically verified.

The publish target is configured at startup with `--topic` and defaults to the operational topic:

```text
ai-factory.events.v1
```

The only other accepted target is `ai-factory.smoke.v1`. Repeatable mechanical evidence must always select smoke explicitly:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
    .venv/bin/python scripts/events/ingestion_api.py \
    --host 127.0.0.1 --port 0 \
    --topic ai-factory.smoke.v1
```

`--delivery-timeout-ms` defaults to `5000` and is passed to the SDK publisher. Broker bootstrap configuration remains explicit through `AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS`; there is no default broker URL. The server can start without that variable, but a valid ingestion request then fails clearly with a 5xx configuration response. Invalid requests fail before publisher construction and do not require broker configuration.

### Ingestion request

The only operation is:

```text
POST /v1/pitch-approvals
Content-Type: application/json
```

`application/json; charset=utf-8` is also accepted. The request body is one JSON object with exactly these fields:

```json
{
  "actor": "human.german",
  "title": "MP-05 — Ingestion API and pitch.approved",
  "pitch_text": "# Approved pitch: ..."
}
```

`actor` is only the suffix after `urn:ai-factory:actor:`; do not pass the full URN. The API composes the full actor URN. The API producer identity is:

```text
urn:ai-factory:producer:ingestion-api
```

The maximum request body size is 1 MiB (1,048,576 bytes). Malformed JSON, duplicate object members, non-object JSON, unknown request fields, missing/non-string/full-URN actor values, invalid actor suffixes, missing/empty/wrong-typed payload fields, missing or wrong content types, missing/invalid length headers, and oversized input all fail closed.

### Successful response

Success is HTTP `201` after broker acknowledgment. The response contains the published event id, correlation id, and delivery metadata, for example:

```json
{
  "status": "published",
  "published": true,
  "event": {
    "id": "9f1c4a2e-6b7d-4e8f-9a0c-1d2e3f4a5b6c",
    "correlationid": "9f1c4a2e-6b7d-4e8f-9a0c-1d2e3f4a5b6c",
    "type": "ai_factory.pitch.approved.v1",
    "source": "urn:ai-factory:producer:ingestion-api",
    "actor": "urn:ai-factory:actor:human.german"
  },
  "delivery": {
    "topic": "ai-factory.events.v1",
    "partition": 0,
    "offset": 0
  }
}
```

The constructed event is a root event: `correlationid` equals `id`, and `causationid` is absent.

### Failure modes

Failures are machine-readable JSON and never silently report success. Request/input failures use this shape:

```json
{
  "status": "error",
  "published": false,
  "error": {
    "code": "request-json-malformed",
    "message": "request body is not valid JSON ..."
  }
}
```

SDK contract validation failures use HTTP `422` and preserve the SDK machine-readable codes:

```json
{
  "status": "invalid",
  "published": false,
  "validation": {
    "status": "invalid",
    "failureCodes": ["payload-schema-violation"],
    "failures": [
      {"code": "payload-schema-violation", "message": "..."}
    ]
  }
}
```

Principal statuses and codes are:

| HTTP | Code or location | Meaning |
| ---: | --- | --- |
| 400 | `request-json-malformed` | malformed JSON, invalid UTF-8, or non-standard JSON constant |
| 400 | `request-duplicate-member` | duplicate JSON object member |
| 400 | `request-json-not-object` | top-level JSON value is not an object |
| 400 | `request-unknown-field` | unknown ingestion request field |
| 400 | `request-actor-missing` / `request-actor-invalid` | missing, non-string, or full-URN actor input |
| 400 | `content-length-invalid` | malformed `Content-Length` value (non-ASCII-digit, signed, fractional, or otherwise not a non-negative ASCII decimal integer) |
| 411 | `content-length-invalid` | missing or duplicated `Content-Length` header — exactly one is required |
| 413 | `request-body-too-large` | body exceeds the 1 MiB limit (including absurd digit strings whose value necessarily exceeds any usable limit) |
| 415 | `content-type-missing` / `content-type-unsupported` | missing or non-JSON content type |
| 422 | `validation.failureCodes` | SDK contract validation failure such as `actor-malformed`, `payload-schema-violation`, or `payload-unknown-field` |
| 500 | `broker-configuration-error` | required broker configuration missing/malformed or invalid publish target configuration |
| 500 | `contract-configuration-error` | canonical contract artifacts cannot be loaded consistently |
| 500 | `internal-error` | unexpected API failure |
| 503 | `event-publish-failed` | broker delivery did not complete with acknowledgment |

Validation failures occur before publisher construction and write nothing. Publish success is reported only after broker acknowledgment. If broker delivery fails or times out, the API returns a clear failure rather than silent success; operationally, an uncertain broker outcome must be inspected in the log before any manual retry because MP-05 intentionally has no deduplication or idempotent-ingestion machinery.

### Repeatable mechanical evidence

The repeatable integration harness is:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
    .venv/bin/python scripts/events/ingestion_api_evidence.py
```

It starts the real API with `--topic ai-factory.smoke.v1`, writes exactly one clearly marked mechanical `pitch.approved` message to smoke per run, independently reads it through `event_cli.py tail`, runs the negative matrix with before/after watermark proof, and performs bounded broker-down evidence. The harness never selects `ai-factory.events.v1`.

Mechanical payloads begin with `MECHANICAL EVIDENCE ONLY — NOT A REAL PITCH APPROVAL` and use actor suffix `machine.mp05-mechanical-evidence`. This marking is deliberate: repeated mechanical evidence can never be confused with the one-shot human approval write.

### First real write procedure (one-shot only)

The first operational write is deliberately not part of the repeatable harness. It must be executed exactly once, only while the events topic is empty, and it embeds the canonical artifact text byte-for-byte as a UTF-8 string. Do not retry blindly: if the outcome is uncertain, inspect the topic first because duplicate submissions create duplicate approval events.

1. Confirm the pre-write watermark is zero:

   ```sh
   AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
   .venv/bin/python - <<'PY'
   import uuid
   from confluent_kafka import Consumer, TopicPartition
   topic = "ai-factory.events.v1"
   consumer = Consumer({
       "bootstrap.servers": "lenovo.local:9092",
       "group.id": f"mp05-first-write-watermark-{uuid.uuid4().hex}",
       "enable.auto.commit": False,
       "enable.auto.offset.store": False,
       "allow.auto.create.topics": False,
   })
   try:
       metadata = consumer.list_topics(topic=topic, timeout=10)
       for partition in sorted(metadata.topics[topic].partitions):
           low, high = consumer.get_watermark_offsets(TopicPartition(topic, partition), timeout=10)
           print(f"partition={partition} low={low} high={high}")
   finally:
       consumer.close()
   PY
   ```

2. Start the API against the operational topic (the default; passed explicitly here for clarity):

   ```sh
   AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
       .venv/bin/python scripts/events/ingestion_api.py \
       --host 127.0.0.1 --port 18080 \
       --topic ai-factory.events.v1
   ```

3. In a second shell, submit exactly one request. The Python snippet reads the canonical artifact itself; do not copy/paste the pitch text manually:

   ```sh
   .venv/bin/python - <<'PY'
   import json
   import urllib.request
   from pathlib import Path

   pitch_text = Path(".factory/pitches/mp05-ingestion-api.pitch.md").read_bytes().decode("utf-8")
   body = json.dumps(
       {
           "actor": "human.german",
           "title": "MP-05 — Ingestion API and pitch.approved",
           "pitch_text": pitch_text,
       },
       ensure_ascii=False,
   ).encode("utf-8")
   request = urllib.request.Request(
       "http://127.0.0.1:18080/v1/pitch-approvals",
       data=body,
       headers={"Content-Type": "application/json"},
       method="POST",
   )
   with urllib.request.urlopen(request, timeout=20) as response:
       print(response.status)
       print(response.read().decode("utf-8"))
   PY
   ```

4. Verify independently through the MP-04 CLI tail. Because the pre-write watermark was zero, exactly one visible message is the complete topic content:

   ```sh
   AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
       .venv/bin/python scripts/events/event_cli.py tail \
       --count 1 ai-factory.events.v1
   ```

   The independent read must show a contract-valid message with type `ai_factory.pitch.approved.v1`, source `urn:ai-factory:producer:ingestion-api`, actor `urn:ai-factory:actor:human.german`, no `causationid`, `correlationid` equal to `id`, key equal to `correlationid`, title `MP-05 — Ingestion API and pitch.approved`, and `pitch_text` exactly equal to `.factory/pitches/mp05-ingestion-api.pitch.md`. Re-run the watermark probe: the high watermark must be exactly one higher than before (from zero to one on the single partition).

This procedure is historical evidence, not a reusable ingestion workflow. The CLI ingest command remains deferred to MP-06.

## MP-04 event CLI

Run the CLI from the repository root with the repository Python environment:

```sh
.venv/bin/python scripts/events/event_cli.py --help
```

Validation, publication, ingestion, and tail inspection remain domain-agnostic: event types and payload rules are loaded from `contracts/events/` by the SDK. The MP-07 `query` command is intentionally projection-specific because it reports work-item state. All command output on stdout is machine-readable JSON. `validate` and publish commands print one JSON document. `tail` and `query` print JSON Lines: independent JSON objects, one per row or message. Error explanations for failed commands go to stderr.

Exit statuses are:

| Status | Meaning |
| ---: | --- |
| 0 | command succeeded (for `tail` and `query`, malformed or invalid messages may still be present as explicit annotations) |
| 1 | event contract validation failed |
| 2 | command-line/input error, including missing actor identity, unreadable file, or disallowed topic |
| 3 | required broker or contract configuration is missing/invalid |
| 4 | broker interaction or broker delivery failed |
| 5 | `ingest` could not reach the ingestion API; nothing was ingested |
| 6 | `ingest` was rejected by the ingestion API or its response was not the documented success shape |
| 70 | unexpected internal failure |
| 130 | interrupted by the operator |

### `validate <file>` — offline event validation

Validate one complete event document without broker configuration or network access:

```sh
.venv/bin/python scripts/events/event_cli.py validate \
    contracts/events/fixtures/events/valid/root.json
```

A valid document exits zero and prints output shaped like:

```json
{"command":"validate","status":"valid","target":"contracts/events/fixtures/events/valid/root.json","validation":{"failureCodes":[],"failures":[],"status":"valid"}}
```

An invalid document exits `1`, prints the same machine-readable shape with `validation.failureCodes` and detailed `validation.failures`, and prints a human-readable summary to stderr:

```sh
.venv/bin/python scripts/events/event_cli.py validate \
    contracts/events/fixtures/events/invalid/year-zero-time.json
```

Expected relevant output includes the machine-readable code `time-malformed`.

### `publish` — construct, validate, publish

`publish` constructs an event from parts through `construct_event`, validates the result before any broker write, and then publishes through `EventPublisher` (which validates again internally; validation cannot be bypassed). The fixed technical producer identity is:

```text
urn:ai-factory:producer:event-cli
```

The accountable semantic actor is never defaulted. Supply only the actor suffix, either with `--actor` or in `AI_FACTORY_ACTOR`; the flag wins when both exist. The CLI composes the full `urn:ai-factory:actor:` URN. Do not pass the full URN as the suffix.

```sh
export AI_FACTORY_ACTOR='manual.operator'
```

Create an example payload object. The data file must contain exactly one JSON object; duplicate object members and non-standard JSON numeric constants are rejected before publication:

```sh
cat > /tmp/mp04-payload.json <<'JSON'
{
  "fixture_label": "fixture-cli-readme",
  "sequence_number": 1
}
JSON
```

Publish it explicitly to the smoke topic (the correct target for non-operational CLI experiments):

```sh
AI_FACTORY_ACTOR='manual.operator' \
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
    .venv/bin/python scripts/events/event_cli.py publish \
    --type ai_factory.contract_fixture.recorded.v1 \
    --data-file /tmp/mp04-payload.json \
    --subject contract-fixture/cli-readme \
    --topic ai-factory.smoke.v1
```

The equivalent explicit actor form is:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
    .venv/bin/python scripts/events/event_cli.py publish \
    --type ai_factory.contract_fixture.recorded.v1 \
    --actor manual.operator \
    --data-file /tmp/mp04-payload.json \
    --topic ai-factory.smoke.v1
```

`--topic` defaults to the operational `ai-factory.events.v1` topic. The only other accepted publish target is `ai-factory.smoke.v1`, and it must be selected explicitly as shown. The dead-letter topic and unrelated topics are rejected. `--delivery-timeout-ms` defaults to `5000`; the SDK adds a short flush margin while waiting for broker acknowledgment.

Optional deterministic construction overrides are available primarily for tests and evidence:

```sh
--id '018c2f95-8b63-7c9e-bf39-c9657f320001' \
--time '2026-01-02T03:04:05Z'
```

Optional causality flags must be supplied together:

```sh
--correlation-id '<root-event-uuid>' \
--causation-id '<direct-causing-event-uuid>'
```

The CLI interprets these as the causal coordinates of the direct causing event and passes them through the SDK's `caused_by` construction path: `correlationid` identifies the causal-chain root, while `causationid` identifies the direct cause. For a direct child of the root event, both values are the root event id. Supplying only one flag is a usage error because one value alone cannot derive both contract relationships. Invalid UUIDs or impossible causality relationships are rejected by contract validation before any write.

There are deliberately no extension-attribute construction flags. CloudEvents extension attributes are expressible only through complete documents passed to `publish-file`.

### `publish-file <file>` — validate and publish a complete document

`publish-file` validates one complete pre-built event document and publishes it without constructing or modifying its envelope. It does not use `--actor` or `AI_FACTORY_ACTOR`; the document already carries its accountable actor. This is the only CLI mode that can carry CloudEvents extension attributes.

A complete example document can be generated locally for smoke evidence:

```sh
.venv/bin/python - <<'PY'
import json
import uuid
from ai_factory_events import construct_event

event = construct_event(
    type="ai_factory.contract_fixture.recorded.v1",
    source="urn:ai-factory:producer:event-cli",
    actor="urn:ai-factory:actor:manual.operator",
    subject="contract-fixture/publish-file-readme",
    data={"fixture_label": "fixture-cli-file", "sequence_number": 2},
    id=str(uuid.uuid4()),
)
event["clievidence"] = "publish-file-readme"
with open("/tmp/mp04-event.json", "w", encoding="utf-8") as output:
    json.dump(event, output, indent=2)
    output.write("\n")
PY
```

Validate and publish that exact document to smoke:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
    .venv/bin/python scripts/events/event_cli.py publish-file \
    /tmp/mp04-event.json \
    --topic ai-factory.smoke.v1
```

If validation fails, stdout contains machine-readable failure codes, stderr explains the failure, the exit status is `1`, and nothing is written to any topic.

### `tail <topic>` — finite read-only inspection

`tail` reads a finite newest-message sample from one approved factory topic and exits. It never follows or streams. Re-run the command to refresh the view. The default count is 10; use `-n`/`--count` to configure it:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
    .venv/bin/python scripts/events/event_cli.py tail \
    --count 10 ai-factory.smoke.v1
```

The readable topics are exactly:

- `ai-factory.events.v1`
- `ai-factory.deadletter.v1`
- `ai-factory.smoke.v1`

Any other topic is rejected before broker access. Reading is manual-partition-assignment only: the CLI never subscribes, never commits offsets, and never stores offsets. The underlying `confluent-kafka` client requires a `group.id` configuration value even for manual assignment, so the CLI supplies a fresh ephemeral value on every invocation; it is not used as a durable consumer group and no consumption position is created or mutated.

Each output line is one JSON object with these principal fields:

- `topic`, `partition`, `offset`, `timestamp`, `key`, `headers`: Kafka record metadata;
- `validation.status`: `valid`, `invalid`, or `error`;
- `validation.failureCodes` and `validation.failures`: machine-readable contract failures when invalid;
- `decoded.document`: the decoded JSON document when JSON decoding succeeds;
- `decoded.envelope`: every top-level member except `data`;
- `decoded.data` and `decoded.dataPresent`: the payload member;
- `decodeError`: decoding failure detail plus a safe raw fallback when the value is malformed.

Output is ASCII-escaped JSON, so control characters, Unicode noncharacters, unpaired surrogates, and undecodable bytes cannot crash or corrupt inspection. Undecodable byte strings are represented exactly as hex. Raw non-JSON MP-01 smoke messages therefore appear as invalid messages with `event-json-malformed` and a `decodeError`, while `tail` itself still exits zero because inspection succeeded.

The approved factory topics are currently single-partition, so the newest N records are exact log-order tails. The implementation also handles multiple partitions defensively by fetching at most N records per partition and merging by Kafka record timestamp; Kafka has no global ordering across partitions, so cross-partition ordering is necessarily an inspection approximation rather than a consumption-order contract.

### `query [topic]` — rebuild and print the work-item projection

`query` is the MP-07 projection surface. It performs a finite read-only replay of the complete selected topic from the beginning, derives work-item state through contract-validated messages, fully rebuilds a disposable SQLite database with the result, and prints the materialized rows as machine-parseable JSON Lines:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
    .venv/bin/python scripts/events/event_cli.py query \
    ai-factory.events.v1 \
    --database /tmp/ai-factory-work-items.sqlite
```

The topic argument defaults to `ai-factory.events.v1`. The only projection topics are `ai-factory.events.v1` and `ai-factory.smoke.v1`; smoke is for controlled mechanical evidence. `ai-factory.deadletter.v1` is deliberately not projected. `--database` must be a non-empty path; an empty or blank value is rejected as a command-line input error (exit 2). The SQLite path defaults to `.factory/projections/work-items.sqlite` and can be changed with `--database`. `--timeout-seconds` bounds finite metadata/replay waiting and defaults to 10.

The command never writes to any topic. It uses the SDK replay substrate's manual partition assignment only: no subscription, no offset commit, no offset storage, and no durable consumption position. As with `tail`, the underlying Kafka client requires a `group.id` key even in manual-assignment mode, so the SDK supplies a fresh ephemeral value on every replay; it is not a consumer-group programming model and no group position is committed or reused.

#### SQLite is disposable cache, never source

Every `query` run reads the log again and rebuilds wholesale. The rebuild drops and recreates the projection tables; it stores no high-watermark checkpoint, no consumer offset, and no incremental update cursor. The SQLite file can therefore be deleted at any time. For a fixed input log, deletion plus rebuild produces identical projection content, and two consecutive rebuilds produce identical projection content. SQLite file bytes are not the semantic contract; the ordered row content is.

#### Work-item state semantics

A correlation chain becomes a work item when it contains a contract-valid `ai_factory.pitch.approved.v1` event. The projection computes exactly one state per such work item from this closed set:

| State | Meaning |
| --- | --- |
| `approved` | a valid pitch approval exists and there is no valid implementation fact yet |
| `implemented` | the latest valid implementation fact has outcome `completed` and no valid audit fact caused by that implementation exists yet |
| `audit-passed` | the latest valid audit fact caused by the latest completed implementation has verdict `pass` |
| `audit-rejected` | the latest valid audit fact caused by the latest completed implementation has verdict `reject` |
| `blocked` | the latest valid implementation fact has outcome `blocked` |
| `merged` | a valid merge fact exists in the correlation chain; integration is terminal and dominates spurious post-merge noise |
| `escalated` | the latest valid intervention request is neither resolved nor superseded by later lifecycle progress |

“Latest” implementation means latest in the replayed log sequence. A newer implementation supersedes prior implementation and audit state; in a correction loop, the corrected implementation is caused by the rejecting audit and therefore returns the item to `implemented` until an audit of that newer implementation exists. Audits whose `causationid` identifies a superseded implementation do not change the state of the newer implementation. `merge.completed` is terminal integration reality. A resolved intervention no longer blocks the chain; resolution reveals the underlying lifecycle state until redispatched work produces newer facts. The projection reports these causal facts; it does not enforce workflow correctness or judge whether actors followed process.

UUID identity is semantic, matching the contract and the SDK validator: hex letter casing never affects chain grouping or causal matching, so `id`/`correlationid`/`causationid` values compare by UUID value (canonical lowercase form), not raw text. The reported `correlationId` preserves the pitch envelope's original text.

Only contract-valid registered state facts mutate state. Unknown or future event types never break derivation: parseable messages carrying a usable correlation id are counted in the chain and in `unknownTypeCount`, but ignored for state. Invalid messages are likewise counted in `eventCount` when their parsed envelope visibly attributes them to a chain, but they never mutate state. Malformed/non-JSON messages often have no trustworthy correlation id and therefore cannot be attributed to a chain; they are still explicit in the invalid-message summary rather than disappearing.

Each `work-item` line contains:

- `correlationId`: causal-chain root and work-item identity;
- `pitchTitle`: title from the valid pitch approval;
- `state`: one of the closed set above;
- `eventCount`: parseable messages visibly attributed to the chain, including invalid and unknown-type messages;
- `lastEventTime` and `lastEventType`: envelope values of the last visibly attributed chain message in replay order;
- `validEventCount`, `invalidEventCount`, and `unknownTypeCount` integrity/count annotations.

The final line has `kind: "invalid-message-summary"` and contains `totalInvalidMessageCount`, `malformedMessageCount`, and an `invalidMessages` array. Every entry identifies topic/partition/offset, validation status, machine-readable `failureCodes`, decode error when present, and visible type/correlation metadata when parseable. A successful rebuild exits zero even when invalid messages exist because those messages are part of the honest projection report; broker/replay failure exits non-zero instead.

Example shape (ASCII escaping omitted here only for readability):

```json
{"kind":"work-item","command":"query","correlationId":"…","pitchTitle":"MP-05 — Ingestion API and pitch.approved","state":"approved","eventCount":1,"lastEventTime":"…","lastEventType":"ai_factory.pitch.approved.v1","validEventCount":1,"invalidEventCount":0,"unknownTypeCount":0}
{"kind":"invalid-message-summary","command":"query","topic":"ai-factory.events.v1","database":"/tmp/ai-factory-work-items.sqlite","totalInvalidMessageCount":0,"malformedMessageCount":0,"invalidMessages":[]}
```

### `ingest` — submit an approved pitch to the ingestion API

`ingest` submits one approved pitch file to the ingestion API (`POST /v1/pitch-approvals`); implementation and audit facts are published through the domain-agnostic `publish` command instead. The pitch text must be explicitly approved by the user before ingestion — the tooling cannot detect an unapproved pitch.

With the ingestion API running (see the MP-05 server operation section):

```sh
.venv/bin/python scripts/events/event_cli.py ingest \
    --pitch-file .factory/pitches/example.pitch.md \
    --title 'Example pitch title'
```

Flags: `--pitch-file` (required; the complete UTF-8 file text becomes `pitch_text`), `--title` (required), `--api-url` (default `http://127.0.0.1:18080`), `--timeout-seconds` (default 15), and `--actor` with the same resolution rules as `publish` — the flag wins over `AI_FACTORY_ACTOR`, there is no default actor identity, and only the suffix after `urn:ai-factory:actor:` is accepted.

Success exits zero and prints one machine-readable JSON document containing the published event `id` and `correlationid` (equal for the root pitch event) plus broker delivery metadata, for example:

```json
{"command":"ingest","status":"published","published":true,"target":".factory/pitches/example.pitch.md","event":{"id":"…","correlationid":"…","type":"ai_factory.pitch.approved.v1","actor":"urn:ai-factory:actor:human.german"},"delivery":{"topic":"ai-factory.events.v1","partition":0,"offset":0}}
```

Failure modes fail closed, and success is never fabricated:

- unreachable API, connection failure, or timeout: exit `5`. A failure definitely before the request is sent means nothing was ingested, but a timeout or dropped connection can occur after the request bytes were sent; in that case the pitch may already have been ingested even though no acknowledgment arrived. Exit `5` is therefore not unconditional proof of absence: inspect the bus with `tail` before retrying whenever the send boundary is uncertain;
- API rejection: exit `6` with the machine-readable API error code or validation failure codes surfaced in the stdout JSON (`errorCode` or `validation.failureCodes`) and in stderr — for HTTP `4xx`/`422` responses nothing was published;
- transport-level malformed, incomplete, or dropped HTTP responses after the request was sent, and malformed success-shape responses (HTTP `201` without the documented acknowledged-publish body), also exit `6` with a warning that the pitch may or may not be ingested: inspect the bus with `tail` before any retry, because the log is immutable and duplicates cannot be deleted;
- missing actor identity, unreadable or non-UTF-8 pitch file, malformed API URL, or a surrogate code point in a command-line argument or actor identity: exit `2` before any HTTP attempt.

The request is never retried inside the command: ingestion is not idempotent-safe to retry blindly, so every retry decision belongs to the operator after inspecting the bus.

The complete manual factory cycle — ingest, verify with tail, emit `implementation.completed`, emit `audit.completed`, correction-loop chaining — is documented step by step in [`.factory/runbooks/manual-actor-cycle.md`](../.factory/runbooks/manual-actor-cycle.md).

### MP-06 phase-1 ingest integration evidence

The MP-06 evidence harness invokes the real CLI and the real ingestion API as external processes against `ai-factory.smoke.v1` only. It proves the ingest happy path (exit zero, event id plus correlationid in the output, independent `tail` readback valid), validation-failure surfacing with machine-readable codes, unreachable-API failure, missing-actor and unreadable-file fail-closed behavior, mechanical publish/tail round trips for both `implementation.completed` and `audit.completed` with correct causal chaining — and that events/deadletter watermarks are byte-identical before and after the whole run:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
    .venv/bin/python scripts/events/ingest_cli_evidence.py
```

The harness prints a JSON evidence report and exits non-zero when any check fails. All mechanical payloads are distinctly marked `MECHANICAL EVIDENCE ONLY` with actor `machine.mp06-mechanical-evidence` and must never be interpreted as operational factory history.

### MP-04 integration evidence

The integration harness invokes the real CLI as an external process. It writes exactly two valid fixture events, both only to `ai-factory.smoke.v1`, then proves constructed-publish and publish-file round trips in `tail`, extension preservation, no-write behavior for invalid publish attempts, clear failure modes, raw MP-01 malformed-message survival, unchanged events/deadletter watermarks, and unchanged broker topic count:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
    .venv/bin/python scripts/events/cli_integration_evidence.py
```

The harness prints a JSON evidence report and exits non-zero when any check fails. It uses the non-operational fixture type solely to prove CLI mechanics; this is evidence tooling, not factory workflow ingestion.

### MP-04 offline and failure evidence

The complete offline unit suite, including CLI validation of every valid and invalid contract fixture, requires no broker and no network:

```sh
.venv/bin/python -m unittest discover -s tests -t .
```

Run it with Python-level network access hard-disabled:

```sh
.venv/bin/python tests/no_network_runner.py
```

Where bubblewrap is available, run the same suite in a networkless namespace:

```sh
bwrap --unshare-net --ro-bind / / --proc /proc --tmpfs /tmp \
    bash -c '.venv/bin/python -m unittest discover -s tests -t .'
```

Individual offline CLI behavior can also be demonstrated without broker configuration, for example:

```sh
env -u AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS \
    .venv/bin/python scripts/events/event_cli.py validate \
    contracts/events/fixtures/events/valid/root.json
```

Missing actor identity fails before any broker configuration or network use:

```sh
env -u AI_FACTORY_ACTOR -u AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS \
    .venv/bin/python scripts/events/event_cli.py publish \
    --type ai_factory.contract_fixture.recorded.v1 \
    --data-file /tmp/mp04-payload.json \
    --topic ai-factory.smoke.v1
```

Missing broker configuration fails clearly after offline validation but before client creation:

```sh
env -u AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS \
    .venv/bin/python scripts/events/event_cli.py publish \
    --type ai_factory.contract_fixture.recorded.v1 \
    --actor manual.operator \
    --data-file /tmp/mp04-payload.json \
    --topic ai-factory.smoke.v1
```

An unreachable explicitly configured broker fails clearly with a non-zero exit:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='127.0.0.1:1' \
    .venv/bin/python scripts/events/event_cli.py publish \
    --type ai_factory.contract_fixture.recorded.v1 \
    --actor manual.operator \
    --data-file /tmp/mp04-payload.json \
    --topic ai-factory.smoke.v1 \
    --delivery-timeout-ms 500
```

The last three publish examples are expected to fail and must not write anything.

## MP-03/MP-07 event SDK

The importable package `ai_factory_events` at the repository root covers these capability groups: construct, validate, publish, and finite read/replay. MP-07 also exposes the pure work-projection fold and disposable SQLite rebuild helpers used by the CLI.

### Construct

```python
from ai_factory_events import construct_event

root_event = construct_event(
    type="ai_factory.contract_fixture.recorded.v1",
    source="urn:ai-factory:producer:example.producer",
    actor="urn:ai-factory:actor:example.actor",
    data={"fixture_label": "fixture-example", "sequence_number": 1},
)

caused_event = construct_event(
    type="ai_factory.contract_fixture.recorded.v1",
    source="urn:ai-factory:producer:example.producer",
    actor="urn:ai-factory:actor:example.actor",
    data={"fixture_label": "fixture-example", "sequence_number": 2},
    caused_by=root_event,
)
```

Construction generates `id` (UUID), `time` (canonical UTC `Z` form), and `specversion` (`"1.0"`) by default; each may be overridden explicitly for deterministic tests (`id=`, `time=`, `specversion=`). `datacontenttype` is fixed and `dataschema` is derived exactly from the event type. Correlation is always derived: a root event uses its own `id` as `correlationid`; a caused event (`caused_by=`) derives `correlationid` from the causing event's `correlationid` and sets `causationid` to the causing event's `id`.

### Validate

```python
from ai_factory_events import validate_event

issues = validate_event(event)
# [] means valid; otherwise each issue carries a machine-readable
# failure code and a human-readable reason
for issue in issues:
    print(issue.code, issue.message)
```

Validation enforces the MP-02 contract exactly: required envelope attributes, exact `type`/`dataschema` derivation, registry lookup, strict payload schemas, extension rules, duplicate JSON object member rejection anywhere in the document (pass raw JSON text as `str`/`bytes` for duplicate detection), RFC3339 canonical-UTC leap-second validation, and explicit rejection of year `0000` (the factory time profile accepts years `0001` through `9999` only).

The SDK loads schemas and the event-type registry from `contracts/events/` at runtime through `Contract.load(root)`; the path defaults to the repository copy and is never duplicated into the SDK.

### Deterministic serialization

Publish transmits exactly the bytes produced by `serialize_event`. Serialization is deterministic and part of the documented SDK contract: object members are ordered lexicographically at every nesting level, separators are compact (no whitespace), and output is UTF-8 without ASCII escaping. The same input document always serializes to exactly the same bytes.

### Publish

```python
from ai_factory_events import EventPublisher

publisher = EventPublisher()  # defaults to topic ai-factory.events.v1
metadata = publisher.publish(event)  # validates first, always
print(metadata.topic, metadata.partition, metadata.offset)
```

Publish semantics:

- publish always validates first; a validation failure raises `EventValidationError` (with machine-readable failure codes) before anything is written to any topic, and there is no bypass;
- the Kafka mapping is structured CloudEvents JSON: the complete JSON document is the message value in UTF-8, the key is exactly the event `correlationid`, and the `content-type` header is exactly `application/cloudevents+json; charset=UTF-8`;
- the producer is configured explicitly with `enable.idempotence=true`, `acks=all`, `allow.auto.create.topics=false`, and an explicit `delivery.timeout.ms` (default 120000, configurable per publisher); retries are client-level only inside the delivery timeout — there is no application-level retry loop and no Kafka transaction usage;
- publish returns `DeliveryMetadata` (topic, partition, offset) only after broker acknowledgment; any other outcome raises `EventPublishError` — never a silent success;
- the only publishable topics are the operational default `ai-factory.events.v1` and `ai-factory.smoke.v1`, the latter reserved for integration evidence.

Broker bootstrap configuration is explicit through the environment variable below, with no default:

```sh
export AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092'
```

### Finite replay (MP-07)

`replay_events` is the reusable SDK consumption substrate. It finitely replays an approved factory topic from the beginning and yields immutable `ReplayMessage` values independent of the Kafka client:

```python
from ai_factory_events import replay_events

for message in replay_events("ai-factory.events.v1"):
    print(message.partition, message.offset, message.validation.status)
    if message.is_valid:
        print(message.document)
    else:
        print(message.validation.failure_codes, message.decode_error)
```

Approved replay topics are exactly `ai-factory.events.v1`, `ai-factory.deadletter.v1`, and `ai-factory.smoke.v1`; anything else fails closed. Replay uses manual partition assignment from each partition's low watermark to the high watermark captured at startup. It exposes no consumer object, subscription API, offset-commit API, offset-storage API, or actor-oriented consumption abstraction, and it never writes to any topic. As documented for the CLI, the ephemeral `group.id` exists only because the Kafka client requires that configuration key for manually assigned consumers; no durable group position is created, committed, or reused.

Every yielded message is decoded when possible and annotated through the same runtime contract validation used before publication. `ReplayMessage.validation.status` is `valid`, `invalid`, or `error`; machine-readable issues are in `validation.issues`/`failure_codes`. Raw non-JSON bytes, invalid UTF-8, missing values, contract-invalid documents, and pathological decode failures are yielded as annotated entries instead of crashing iteration. Broker/metadata/poll failure is different: that means finite replay cannot complete honestly, so `EventReadError` is raised.

The currently approved factory topics are single-partition, so replay yield order is exact Kafka log order from offset zero. Kafka has no cross-partition total order if a future deployment adds partitions; in that case the substrate's finite client arrival order must not be misread as a global ordering contract.

The work projection separates pure fold logic from I/O. `derive_work_projection(messages)` is unit-testable over synthetic annotated messages. `rebuild_work_projection(messages, database_path)` folds the complete input and replaces the disposable SQLite cache wholesale; `projection_content_snapshot(database_path)` provides canonical row-content comparison for disposability/determinism evidence. The CLI `query` command documented above is the supported operator surface.


### MP-03 offline validation

Run the offline test suite from the repository root. It requires no broker, no broker configuration, and no network access:

```sh
.venv/bin/python -m unittest discover -s tests -t .
```

This includes the fixture-corpus evidence: SDK validation of the MP-02 fixture corpus with outcomes identical to the contract expectations (all valid fixtures pass; every invalid fixture is rejected with its expected machine-readable failure codes).

To prove the offline suite never uses network access, run it with Python-level network access hard-disabled:

```sh
.venv/bin/python tests/no_network_runner.py
```

Where bubblewrap is available, even stronger native-level evidence runs the same suite inside a network-isolated sandbox:

```sh
bwrap --unshare-net --ro-bind / / --proc /proc --tmpfs /tmp \
    bash -c '.venv/bin/python -m unittest discover -s tests -t .'
```

### MP-03 integration evidence

The integration harness proves the real transport end-to-end against the configured broker. It writes only to `ai-factory.smoke.v1`, consumes back as evidence, verifies byte-exact round-trip, key/header mapping, and delivery metadata, proves a validation-failing publish writes nothing, and proves `ai-factory.events.v1` and `ai-factory.deadletter.v1` watermarks are unchanged:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
    .venv/bin/python scripts/events/integration_evidence.py
```

The harness prints a JSON evidence report and exits non-zero when any check fails.

### MP-03 failure evidence

Missing broker configuration fails clearly (exit non-zero):

```sh
env -u AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS \
    .venv/bin/python scripts/events/integration_evidence.py
```

An unreachable explicitly configured broker fails clearly at publish time after the explicit delivery timeout — never a silent success. The probe exits zero only when the expected clear failure is observed:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='127.0.0.1:1' \
    .venv/bin/python scripts/events/publish_timeout_probe.py --delivery-timeout-ms 3000
```

## MP-02 event contract validation

From a clean checkout, create the Python environment and install the pinned dependencies:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Then run the local contract validation from the repository root:

```sh
.venv/bin/python contracts/events/validate_fixtures.py
```

The command validates only local files. It does not connect to Kafka, require broker configuration, or use network access. It exits zero only when all valid fixtures pass and all invalid fixtures fail with their expected failure reasons.

## MP-01 Kafka laboratory tooling

The tooling uses an existing external Kafka-compatible broker. It does not create, configure, restart, or provision a broker.

### Approved factory topics

The only factory topics in scope are exactly:

- `ai-factory.events.v1`
- `ai-factory.deadletter.v1`
- `ai-factory.smoke.v1`

The bootstrap command creates missing topics explicitly with one partition and replication factor one, which matches the current single-node local laboratory broker. The smoke command writes only to `ai-factory.smoke.v1`.

### Prerequisites

- Python 3.10 or newer.
- Network access to the external Kafka-compatible broker.
- For persistence evidence only: read access to the local Docker socket.

Create an isolated Python environment and install the pinned Python dependencies:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

The examples below invoke `.venv/bin/python` directly so shell activation is not required.

### Required explicit broker configuration

There is no application default broker bootstrap URL. Every Kafka operation requires the environment variable:

```sh
export AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092'
```

For the current local laboratory, `lenovo.local:9092` is the expected explicitly configured value. It appears here only as environment-specific configuration documentation, not as a code default.

The value must use `host:port` without a URL scheme. A comma-separated list of bootstrap servers is accepted. If the variable is missing, empty, malformed, unreachable, or rejected by the broker, the command exits non-zero and prints a failure message.

The variable may also be supplied per command instead of exported:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' .venv/bin/python scripts/kafka/verify.py
```

### Operations

Run commands from the repository root.

#### Verify topics

```sh
.venv/bin/python scripts/kafka/verify.py
```

The command lists topic metadata names only. It verifies that the `ai-factory` namespace contains exactly the three approved topics: no required topic may be missing and no unexpected topic whose name starts with `ai-factory` may be present. Unrelated topic names are included in the JSON report so before/after metadata can be compared, but unrelated topic contents are never consumed.

Before bootstrap, this command is expected to fail while still printing a JSON report showing the missing topics.

#### Bootstrap topics

```sh
.venv/bin/python scripts/kafka/bootstrap.py
```

The command explicitly creates only missing approved factory topics through the Kafka Admin API. It does not depend on broker auto-create behavior. Running it repeatedly is safe: topics that already exist are reported as already present and are not recreated.

#### Repeat bootstrap

```sh
.venv/bin/python scripts/kafka/bootstrap.py
```

A second run should succeed and show no duplicate creation failure.

#### Verify again

```sh
.venv/bin/python scripts/kafka/verify.py
```

After bootstrap, this should report `status: "ok"` and show all three required topics as present.

#### Smoke test

```sh
.venv/bin/python scripts/kafka/smoke.py
```

The smoke operation:

1. requires the approved topic namespace to be bootstrapped exactly;
2. disables client-side automatic topic creation;
3. captures watermark metadata for the three approved factory topics before writing;
4. writes one unique raw UTF-8 test message only to `ai-factory.smoke.v1`;
5. manually assigns only the `ai-factory.smoke.v1` partitions, starting at the pre-write high-water offsets;
6. consumes through the same configured external bootstrap servers until it finds that exact unique message;
7. uses a unique consumer group id with automatic commits and offset stores disabled;
8. captures watermark metadata after consuming and compares `ai-factory.events.v1` and `ai-factory.deadletter.v1` before/after values; and
9. exits non-zero if the unique message is not consumed or if the event/dead-letter offset evidence changes.

The smoke message is intentionally raw text. It is not a CloudEvent and does not establish an event schema.

#### Persistence evidence

```sh
.venv/bin/python scripts/kafka/persistence_evidence.py
```

This command performs read-only `docker ps` and `docker inspect` operations against the existing Redpanda container image. It reports whether `/var/lib/redpanda/data` is mounted on a Docker volume or bind mount. It does not execute inside the container and does not restart, stop, reconfigure, upgrade, or otherwise mutate the Coolify-managed service.

## Failure checks useful for operators

Missing configuration must fail clearly:

```sh
env -u AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS .venv/bin/python scripts/kafka/verify.py
```

An unreachable explicitly configured broker must fail clearly:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='127.0.0.1:1' .venv/bin/python scripts/kafka/verify.py
```

Both commands are expected to exit non-zero.
