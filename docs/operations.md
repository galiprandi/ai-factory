# Operations (present tense)

Current operator commands for running the factory. Historical milestone-specific procedures are preserved in [`milestones.md`](milestones.md).

## Prerequisites

- Python 3 with the repository virtualenv (`.venv`) or `python3` on PATH; install dependencies from `requirements.txt` if needed.
- Docker available for actor containers.
- Access to the shared Kafka-compatible broker. Set:

```sh
export AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='<host>:<port>'
```

- Broker bootstrap/verification tooling lives under `scripts/kafka/` (see the historical record in [`milestones.md`](milestones.md) for the topic namespace procedures).

## Offline validation

No broker, no Docker, no network:

```sh
./validate.sh
```

## Unified operator CLI (`factory`)

`scripts/factory` is the machine-first unified operator entry point over the `ai_factory_ops` SDK; the legacy single-purpose scripts beneath it remain working. Its canonical output contract is one versioned JSON envelope per invocation (`schema_version`, `command`, `status`, `data`, `error`); `--human` appends a human summary. The interface is self-discoverable in flight — the complete machine-readable manifest (every command, parameter, enum, example) is generated from the same registry that implements the parser:

```sh
python3 scripts/factory discover        # complete JSON interface manifest
python3 scripts/factory status          # live board: genuinely in-flight chains only, concise; pending escalations, recent merges
python3 scripts/factory status --include-terminal   # also expose terminal history (merged/cancelled/rejected)
python3 scripts/factory status --full               # full per-chain detail instead of concise rows
python3 scripts/factory chains list [--state escalated]
python3 scripts/factory chains show <correlation-id>
python3 scripts/factory events tail [--count 25]
python3 scripts/factory events query --type ai_factory.merge.completed.v2
```

Write verbs validate-first through the event SDK and support `--dry-run` (validate without publishing):

```sh
# ingest one approved pitch file (complete UTF-8 text becomes pitch_text)
python3 scripts/factory pitch submit pitch.md --title 'My pitch' --dry-run   # validate
python3 scripts/factory pitch submit pitch.md --title 'My pitch'             # publish

# operator cancellation keyed by work id (intake submission id, chain root, or registration id)
python3 scripts/factory cancel <work-uuid> --reason 'superseded' --dry-run
python3 scripts/factory cancel <work-uuid> --reason 'superseded'

# resolve one open human intervention; discover what it expects first
python3 scripts/factory resolve <intervention-uuid> --show
python3 scripts/factory resolve <intervention-uuid> \
  --resolution 'restarted the dispatcher' --option '<verbatim declared option>'

# declare a merge fact for a merge performed outside the machinery
python3 scripts/factory merge declare --pr 27 --commit <merged-head-sha> --dry-run
python3 scripts/factory merge declare --pr 27 --commit <merged-head-sha>
```

Misuse exits non-zero and prints the error, the correct usage pattern, and a pointer to `factory discover` — never a bare traceback for user error. Operator identity defaults to `urn:ai-factory:actor:operator.human`; override per invocation with `--actor <suffix-or-urn>`.

**Sandboxed-environment note:** the shared Redpanda broker currently advertises the single listener `lenovo.local` (mDNS). On normal operator hosts this resolves fine and no special setup is needed. In restricted containers where it does not resolve (read-only `/etc/hosts`, no mDNS), the repository carries `kafka_shim/` — a pure-Python API-compatible transport shim over `kafka-python` with a process-local DNS fallback bridge to the bootstrap IP. It is activated only by a `PYTHONPATH` override and changes no validation or publication semantics:

```sh
PYTHONPATH=<repo>/kafka_shim python3 scripts/factory status
```

This is an environment compatibility layer, not a runtime dependency; the pinned `confluent-kafka` client remains the canonical transport wherever advertised-listener resolution works.

## goose-acp actor image

Build the pinned, hash-verified operational actor image:

```sh
bash actors/goose_acp/build-image.sh
```

The image contains no provider credential or provider configuration. Before starting a dispatcher with the goose catalog, materialize deployment-specific OpenAI-compatible provider configuration and a transient credential file **outside** the repository:

```sh
python3 scripts/actors/materialize_goose_openai_compatible.py \
  --sops-secret /path/to/operator-secret \
  --endpoint https://provider.example/v1/chat/completions \
  --model operator-selected-model
```

The helper writes mode-0600 host material under `~/.ai-factory/goose-openai-compatible/` and prints only non-secret metadata. The catalog mounts that material read-only at job time. Treat the materialized credential as a secret, never commit or copy it into the repository, and remove the transient material when the deployment is finished.

### Self-healing image pre-flight

Actor images are locally-built artifacts that external cleanup (image prune timers) can silently delete because they are unreferenced between ephemeral jobs. Before launching any actor container, the dispatcher verifies the pinned image exists locally. If it is missing and the actor's repository-owned `build-image.sh` pins exactly that image reference, the dispatcher executes the script exactly once per job as a bounded recovery action (20-minute hard timeout) and re-inspects. If the image is still absent — no script, rebuild failure, or timeout — the job fails fast with outcome `image-missing` and a precise operator-actionable failure reason in the job log, instead of burning doomed retries as generic ACP connection errors. The pre-flight never pulls from external registries: recovery is regeneration from the pinned repository script only. Rebuild evidence (script path, exit status, output tails) is recorded in the `image_preflight` section of every job log.

### Model-capacity probe

A locally present image proves the container can launch, not that the deployed provider endpoint and model are actually serving. After the image preflight passes and before any container starts, the dispatcher runs one lightweight host-side probe for actor jobs whose catalog entry references an OpenAI-compatible provider mount: a single chat completion with one token requested against the same endpoint, model, and credential material the actor job would use. The probe reads the credential from the same host-side materialized path the catalog mount references; it runs host-side, never inside the container, and the credential is never logged or persisted — probe evidence in job logs carries only the model name, usage counters, and bounded error classifications. Actors without a provider mount (the echo fixture) skip the probe entirely.

Probe result handling:

- **Probe success** — dispatch proceeds normally. A response with an obviously broken body (empty content or zero/absent usage counters) counts as probe failure, not success.
- **Probe transport failure or non-2xx provider response** — the job does not start. The dispatcher holds the job on its own bounded backoff — 60 seconds, then 300 seconds, then 900 seconds — and retries the probe. Probe wait time never consumes the bounded attempt budget: the record's attempt counter is rolled back and probe cycles are accounted separately in `model_probe_failures`. The hold is visible in dispatcher state (status `scheduled`, `last_failure` carrying the probe evidence) and in heartbeat payloads through the `probe_hold` field, so a factory parked on an incapacitated provider is observably degraded rather than falsely idle.
- **Probe backoff budget exhausted (three failed probe cycles)** — the dispatcher escalates exactly once to a human, publishing `ai_factory.human_intervention.requested.v1` with the distinct evidence-of-incapacity reason `model probe failed`. This escalation is deliberately distinguishable from ordinary retries-exhausted escalations: it means the deployed provider endpoint or model is mechanically evidenced as not serving, so re-dispatch without operator action on the deployment would burn time again.

When a probe failure is operator-fixed (credential rematerialized, endpoint restored, model replaced), resolving the intervention with re-dispatch re-runs the probe first: a healthy probe resumes the chain with the full bounded attempt budget intact.

## Running the machinery

**Singleton invariant (critical):** run exactly one active dispatcher, one Reactor, and one Provisioner per event topic. Scan-then-publish is not atomic across independent processes; never start a second instance against a topic until the prior one is stopped.

### Dispatcher

```sh
mkdir -p .factory/dispatcher-state/{job-logs,workdirs}
python3 scripts/events/dispatcher_cli.py run \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
  --topic ai-factory.events.v1 \
  --group-id ai-factory-actor-dispatcher \
  --state-path .factory/dispatcher-state/dedup-store.json \
  --job-log-root .factory/dispatcher-state/job-logs \
  --workdir-root .factory/dispatcher-state/workdirs
```

The dispatcher fails closed at startup unless the configured topic is exactly partition `[0]` (single-partition invariant — see [`architecture.md`](architecture.md)).

### Reactor

```sh
# run the singleton service (operational topic)
python3 scripts/events/reactor_cli.py run \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"

# register work with zero or more dependencies
python3 scripts/events/reactor_cli.py register \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
  --actor operator.<your-identity> \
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

#### Active-chain concurrency policy

The Reactor defers releases that would exceed the per-target-repository active-chain limit (default 1 for any unconfigured repository; see [`architecture.md`](architecture.md) for the contract). The policy is operator-specific deployment data living **outside** the repository: a small JSON document keyed by exact `owner/repository` names, for example:

```json
{
  "schema_version": "v1",
  "repository_limits": {
    "galiprandi/sudoku": 1
  }
}
```

Point the service at it at process start — either path injection works, the CLI argument takes precedence:

```sh
python3 scripts/events/reactor_cli.py run \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
  --concurrency-policy-file /path/to/operator-policy.json
# or
export AI_FACTORY_REACTOR_CONCURRENCY_POLICY_FILE=/path/to/operator-policy.json
```

Loading fails closed: a malformed or unreadable configured file prevents startup; only an *absent* configuration means the all-defaults policy. The initial explicit deployment entry (`galiprandi/sudoku: 1`, equal to the default, recorded for explicitness) is versioned at [`deploy/reactor-concurrency-policy.json`](../deploy/reactor-concurrency-policy.json) as reference data — copy it outside the repository and edit it there. The repository-owned fixture policy used by offline tests is `tests/fixtures/reactor-concurrency-policy.fixture.json`; never use fixture data for operations.

Deferred releases are visible without guessing: `reactor-cli status` rows carry `deferred`, `deferred_reason`, `deferred_position`, `concurrency_limit`, and `active_chains`, plus a `deferred_count` summary; the running service logs `release-deferred-concurrency` lines with the same fields. Deferral is transient and non-terminal — when an active chain for the same repository becomes terminal (merged, gatekeeper `not-buildable` verdict, or operator cancellation), the next evaluation pass releases the deferred chain in first-come-first-served original intake fact order.

### Provisioner

```sh
# run the singleton service
python3 scripts/events/provisioner_cli.py run \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"

# declare a permanent actor (example: the Reactor)
python3 scripts/events/provisioner_cli.py declare \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
  --actor operator.<your-identity> --actor-type reactor \
  --image-ref ai-factory-reactor:v1.0.0 \
  --config topic=ai-factory.events.v1 \
  --config bootstrap_servers=host.docker.internal:29092 \
  --extra-host lenovo.local:host-gateway

# retract a declared actor
python3 scripts/events/provisioner_cli.py retract \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
  --actor operator.<your-identity> --actor-type reactor

# read-only inventory of desired/live/unmanaged state
python3 scripts/events/provisioner_cli.py inventory \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"
```

The detailed provisioner operator runbook is [`.factory/runbooks/provisioner-runbook.md`](../.factory/runbooks/provisioner-runbook.md).

### Liveness supervisor

The repository ships the script and a systemd user unit template (`deploy/ai-factory-liveness-watch.service`); installing and enabling it is a deliberate operator act:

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

Manual operation without systemd (smoke topic or single-instance testing):

```sh
python3 scripts/events/liveness_supervisor.py run \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
  --heartbeat-file .factory/dispatcher-state/heartbeat.json \
  --stale-seconds 120 --check-seconds 15
```

Dispatcher heartbeat defaults: 30s cadence, file at `.factory/dispatcher-state/heartbeat.json`. Supervisor defaults: 120s staleness window checked every 15s.

The Reactor additionally emits contract-valid `ai_factory.liveness.heartbeat.v1` facts on the bus (subject `liveness/reactor`, 30s cadence, best-effort) so reactor silence is observable through the same bus-fact machinery: a reactor that stopped consuming — the failure class in which dependency and concurrency enforcement dies silently — leaves a bounded-window heartbeat gap instead of no signal at all. Bypassed intake (an `ai_factory.intake.submitted.v1` fact whose causal chain contains no reactor release) is surfaced by the running reactor as exactly one `ai_factory.human_intervention.requested.v1` escalation per bypassing intake fact, caused by that fact.

## Intake submission

**Registration is the single enforced intake path.** Work enters as `ai_factory.reactor.work_registered.v1` facts; the Reactor applies dependency and per-target-repository concurrency policy at release selection and publishes the `ai_factory.intake.submitted.v1` fact itself once the release fires. Direct publication of `intake.submitted` is not an intake path — the generic event CLI fails closed on it, and the Reactor loudly escalates any bypassing intake fact it observes on the bus.

The primary entry point is the unified operator CLI. The pitch file must carry routing frontmatter at the very start:

```sh
cat > /tmp/my-pitch.md <<'EOF'
---
target_repository: galiprandi/ai-factory
base_branch: main
---

# Approved pitch

Add one sentence to README.md documenting intake submissions.
EOF

python3 scripts/factory pitch submit /tmp/my-pitch.md --title 'Document intake submissions' --dry-run  # validate
python3 scripts/factory pitch submit /tmp/my-pitch.md --title 'Document intake submissions'            # register
```

Dependencies on other registrations are declared at registration time (repeatable):

```sh
python3 scripts/factory pitch submit followup.md --dependency <registration-event-uuid>
```

The lower-level `reactor-cli register` entry point (see the Reactor section above) registers the same way. Before registering, run the local deterministic lint — it applies the same mechanical checks the gatekeeper applies host-side (schema validity plus existence of explicitly referenced existing paths in the target repository at the declared base branch) so deterministic rejections are caught before submission:

```sh
python3 scripts/events/event_cli.py lint-intake \
  --data-file /tmp/intake-payload.json
# exit code 0: lint passed; non-zero: fix the reported references or schema issues first
```

The lint clones the target repository shallowly and credential-free; pass `--repo-root <path>` to reuse an existing checkout at the base branch state instead. The lint payload shape is the intake shape (`title`, `work_text`, `target_repository`, `base_branch`); the registration carries the same fields plus `dependencies`.

Re-entry after a negative verdict is a **new registration** of the sharpened work text. The causal link to the abandoned chain is human-auditable through the work text and title; there is no causal re-entry publication outside the registration path.

### Real-broker dogfooding of the enforced intake path

`scripts/events/intake_dogfooding_harness.py` proves the enforced path end to end against the real broker using only the isolated smoke topic — the same evidence class as the MP-28 reactor harness. It submits a fresh routed pitch through the exact production entry-point function, runs a real Reactor instance against the real broker, and verifies the full causal chain registration → acceptance → release → intake, the same-repository batch serialization (chain two held while chain one is non-terminal, exactly one release after chain one's terminal merge), and the reactor liveness-heartbeat surface. It never writes to the operational topic and never starts a dispatcher or gatekeeper, so no production construction can be triggered. The evidence artifact lands in `.factory/evidence/intake-dogfooding/`:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS=lenovo.local:9092 \
  python3 scripts/events/intake_dogfooding_harness.py
# sandboxed containers without mDNS resolution: prefix PYTHONPATH=<repo>/kafka_shim
```

## Human intervention resolution

When automated retries are exhausted or an agent escalates, a `ai_factory.human_intervention.requested.v1` fact is published and the chain halts awaiting the human. The primary path never requires transcribing UUIDs by hand:

```sh
# list open interventions: request UUID, chain correlation UUID, title, reason, time
python3 scripts/events/event_cli.py resolve-intervention

# resolve one intervention — the correct correlation and causation ids are
# derived from the bus automatically
python3 scripts/events/event_cli.py resolve-intervention \
  --resolve '<request-uuid>' \
  --resolution 'Operator corrected the condition and approved re-dispatch.' \
  --actor operator.<your-identity>

# or use the standard re-dispatch resolution statement
python3 scripts/events/event_cli.py resolve-intervention \
  --resolve '<request-uuid>' --redispatch \
  --actor operator.<your-identity>
```

Manual fallback (equivalent raw publish — the operator must extract the request UUID from a bus tail and hand-compose the correct `--correlation-id` (chain root) and `--causation-id` (request UUID)):

```sh
python3 scripts/events/event_cli.py publish \
  --type ai_factory.human_intervention.resolved.v1 \
  --actor operator.<your-identity> \
  --data-file resolution-payload.json \
  --correlation-id '<chain-root-uuid>' \
  --causation-id '<request-uuid>'
```

## Cancellation

Publish the operator-only `work_cancellation.requested` fact (payload: `work_id` — intake submission id, chain correlation id, or registration id — plus a human-readable `reason`):

```sh
python3 scripts/events/event_cli.py publish \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
  --type ai_factory.work_cancellation.requested.v1 \
  --actor operator.<your-operator-identity> \
  --data-file cancellation.json
```

Only operator-identity facts count. Cancellation is idempotent, irreversible, and honored at defined machinery boundaries only — never mid-job. The `work_cancellation.applied` fact carrying the boundary is the queryable terminal evidence; its `pull_request` payload member records truthfully what was done about the chain's delivery pull request (`closed`, `commented`, or `none-existed`).

## Observability CLI

```sh
# what is in process right now, according to bus facts
python3 scripts/events/operational_cli.py live

# drill down into one chain (full event payloads incl. verbatim metadata)
python3 scripts/events/operational_cli.py live --chain <correlation-id>

# operational history in a UTC window
python3 scripts/events/operational_cli.py range \
  --start 2026-12-20T00:00:00Z --end 2026-12-24T23:59:59Z
```

## Correction budgets and merge-conflict recovery

The correction loop is bounded, and the budgets are class-separated:

- **Semantic-reject class** (any chain carrying a semantic audit `reject`, including mixed chains): at most 2 correction cycles — 3 builder runs total per implementation chain. CI-failure corrections in such chains share this budget.
- **Merge-conflict class** (chains whose correction history is exclusively mechanical integration feedback, with no semantic reject anywhere): at most 4 correction cycles — 5 builder runs total. When this budget is exhausted, the dispatcher automatically re-dispatches the original triggering pitch **exactly once** per chain (an additive re-publication of the original event, marked with `merge_conflict_redispatch_of` in its payload). Only after that second chance is also exhausted does the chain escalate to a human; the intervention context states explicitly that both budgets were spent.

Before any builder correction cycle runs for a merge conflict, the deterministic merger layer attempts a **purely mechanical reconciliation**: if the delivery branch merely fell behind the base branch (sibling chains merged meanwhile), the machinery merges `origin/<base>` into the delivery branch inside an ephemeral workdir — no agent involvement, no rebase, no force push — pushes the updated branch, and re-observes repository checks at the reconciled commit. When the merge applies cleanly and checks are green, the merger proceeds with no model cycle spent at all. Only genuinely conflicting merges (semantic collisions) enter the builder correction loop.

Operator consequences:

- A `merge-conflict-budget-exhausted` intervention means the chain consumed 4 correction cycles AND the one automatic re-dispatch; manual integration or reshape is genuinely required — the machinery will not retry further on its own.
- A chain escalated after only 3 builder runs carries a semantic reject somewhere in its causal history; inspect the audit findings rather than the integration state.
- The automatic re-dispatch is bounded and bus-visible: at most one `pitch.approved` fact per chain carries the `merge_conflict_redispatch_of` marker for the same original pitch id. Never hand-publish that marker; it exists so the machinery can count its own consumed budget.

## Manual recovery after self-merge breakage

The factory never self-heals; the operator is always the recovery agent. Breakage signals after a self-merge: `./validate.sh` fails where it previously passed; the dispatcher crash-loops or jobs die immediately; other long-running components fail similarly.

1. **Stop the machinery**: terminate the dispatcher and any other services; confirm no job container remains active (`docker ps`).
2. **Restore last-known-good main**: `git revert` the offending merge commit — or, only for local-only state that nothing downstream depends on, `git reset --hard` to the last-known-good main SHA recorded in the experiment evidence. Never force-push over public history that downstream evidence references.
3. **Rebuild** the actor images and refresh runtime dependencies exactly as the ordinary operator sync point does.
4. **Restart** the machinery, confirm the dispatcher replays/reconciles cleanly, and run `./validate.sh` green before approving any new pitch.
5. **Journalize** the breakage and the recovery: what broke, which commit caused it, and the exact fallback actions taken.

A merger escalation is never a failure of the experiment — it is the machinery correctly deferring recovery-significant judgment to the human.
