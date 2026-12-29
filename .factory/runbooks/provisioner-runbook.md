# Provisioner runbook (MP-30)

The Provisioner is the factory's deterministic desired-state control plane
for permanent actors. This runbook documents how to operate it, its
invariants, and its deliberately irreducible operator custody.

## What the Provisioner does

The architect declares desired permanent actors through additive bus events
(`provisioner.actor_declared` / `provisioner.actor_retracted`). The
Provisioner reconciles that desired state against Docker reality: creating,
starting, supervising (bounded restart), and removing managed containers,
publishing every action and observation back to the bus as lifecycle facts.
The MP-28 Reactor, packaged as a container image, is the first managed
permanent actor.

It is a reconciler, not an agent: no LLM, no stochastic judgment, no rescue
heroics beyond bounded restart plus visible degradation.

## SINGLETON INVARIANT — read this first

**Exactly one active Provisioner instance may run against a given topic.**

Scan-then-act is not atomic across independent processes. Running two
Provisioner instances against the same topic can duplicate corrective
mutations (double container creation, double stop/remove). The service
implements no distributed locking; the singleton constraint is an operator
responsibility, exactly like the MP-28 Reactor's own invariant.

## Deliberately irreducible root custody

The Provisioner is bootstrap-critical infrastructure: it is the only factory
component besides the dispatcher with Docker mutation authority, and the only
one mutating permanent-actor lifecycles. Its own lifecycle is
operator/systemd-custodied in v1 — **and that custody is deliberately
irreducible root, not forgotten scaffolding**. Bootstrap terminates at the
operator: nothing inside the factory can provision the Provisioner itself
(`No self-provisioning` is a pitch-level no-go). Do not try to eliminate this
custody; document it, monitor it, and restart the service through systemd or
manually when needed. A Provisioner restart is safe: bus replay plus live
Docker scan reconstructs state with no duplicate instances and no repeated
already-applied mutations.

## Operating the Provisioner

```sh
# run the singleton service (operational topic)
python3 scripts/events/provisioner_cli.py run \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"

# declare the Reactor permanent actor (pinned image, required config)
python3 scripts/events/provisioner_cli.py declare \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
  --actor operator.alice \
  --actor-type reactor \
  --image-ref ai-factory-reactor:v1.0.0 \
  --config topic=ai-factory.events.v1 \
  --config bootstrap_servers=host.docker.internal:29092

# retract a declared actor (managed container is stopped and removed)
python3 scripts/events/provisioner_cli.py retract \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
  --actor operator.alice \
  --actor-type reactor

# rich read-only inventory (desired, live, unmanaged, reconciliations)
python3 scripts/events/provisioner_cli.py inventory \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"
```

## Building the Reactor actor image

```sh
actors/reactor/build-image.sh ai-factory-reactor:v1.0.0
```

The image is pinned (never a floating tag) and reproducible from the
repository tree. Image builds are operational steps outside `./validate.sh`
and never require network access at validate time.

## Managed container identity

Managed containers are mechanically distinguishable so foreign-container safety
is enforceable:

- name: `ai-factory-actor-<actor_type>` (deterministic; Docker name uniqueness
  is the basis of the exactly-one-instance invariant);
- labels: `ai-factory.managed=true`, `ai-factory.managed-by=provisioner`,
  `ai-factory.actor-type=<type>`, `ai-factory.image-ref=<pinned ref>`,
  `ai-factory.topic=<topic>`.

Containers without the managed label are **never** adopted, mutated, stopped,
or removed — even if they look factory-related. A conflicting unmanaged
container occupying the managed identity produces a visible
`provisioner.instance_blocked` bus fact and zero mutations.

## Declaration contract

- A declaration references a repository-registered asset identity
  (see `contracts/assets/assets.v1.json`) with a pinned image reference
  (never `latest`, never tagless) and exactly the required non-secret config
  keys (for the Reactor: `topic`, `bootstrap_servers`).
- Invalid declarations (unknown asset, missing/extra config keys, unpinned
  image, image/asset mismatch) are rejected loudly as
  `provisioner.declaration_rejected` bus facts and never enter desired state.
- Declarations are immutable facts; desired state is the replay-derived
  latest-accepted-declaration-wins projection. Retraction is a fact, not a
  deletion. Redeclaring with a new pinned version replaces the container
  through the same reconciliation mechanism (stop/remove old, create/start
  new).

## Supervision semantics

- A managed container that exits is restarted with exponential backoff
  (`backoff_base_seconds * 2^attempt`), bounded by `max_restart_attempts`.
- After the bounded attempts are exhausted the actor surfaces as a visible
  `provisioner.instance_degraded` fact — never an infinite tight restart
  loop, never silent eternal failure.
- A container that runs stably for `stable_run_seconds` resets its restart
  budget.
- Configuration is injected exclusively through the asset contract's
  environment mapping; no credentials are ever injected in v1.

## Redispatching the Reactor inside the factory

The Reactor remains a normal bus participant once provisioned. Its
registration/release/in-take contracts (MP-28) are unchanged; provisioning
only replaces the host-venv process custody with a supervised container.
`scripts/events/reactor_cli.py register` and `status` keep working from the
host exactly as before.

## Real-Docker evidence harness

```sh
export AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS=<host-reachable broker>
actors/reactor/build-image.sh ai-factory-reactor:v1.0.0
docker tag ai-factory-reactor:v1.0.0 ai-factory-reactor:v1.0.1
python3 scripts/events/mp30_provisioner_harness.py
```

The harness runs only against the isolated smoke topic, never mutates
Redpanda/Coolify infrastructure, and fails closed when a conflicting
`ai-factory-actor-reactor` container pre-exists. Its evidence artifact lands
in `.factory/evidence/mp30/`.
