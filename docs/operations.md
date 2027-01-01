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

## Intake submission

Work enters as `ai_factory.intake.submitted.v1` facts through the generic event CLI (no separate intake HTTP endpoint):

```sh
cat > /tmp/intake-payload.json <<'JSON'
{
  "title": "Document intake submissions",
  "work_text": "Add one sentence to README.md documenting that intake submissions use event type ai_factory.intake.submitted.v1.",
  "target_repository": "galiprandi/ai-factory",
  "base_branch": "main"
}
JSON

python3 scripts/events/event_cli.py publish \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
  --type ai_factory.intake.submitted.v1 \
  --actor human.example-submitter \
  --data-file /tmp/intake-payload.json \
  --subject intake/example
```

Re-entry after a negative verdict is a **new** intake submission whose causation points at the rejecting verdict and whose correlation matches the original chain root:

```sh
python3 scripts/events/event_cli.py publish \
  --bootstrap-servers "$AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS" \
  --type ai_factory.intake.submitted.v1 \
  --actor human.example-submitter \
  --data-file /tmp/sharpened-intake-payload.json \
  --correlation-id '<original-chain-root-uuid>' \
  --causation-id '<rejecting-verdict-event-uuid>' \
  --subject intake/example-reentry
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

## Manual recovery after self-merge breakage

The factory never self-heals; the operator is always the recovery agent. Breakage signals after a self-merge: `./validate.sh` fails where it previously passed; the dispatcher crash-loops or jobs die immediately; other long-running components fail similarly.

1. **Stop the machinery**: terminate the dispatcher and any other services; confirm no job container remains active (`docker ps`).
2. **Restore last-known-good main**: `git revert` the offending merge commit — or, only for local-only state that nothing downstream depends on, `git reset --hard` to the last-known-good main SHA recorded in the experiment evidence. Never force-push over public history that downstream evidence references.
3. **Rebuild** the actor images and refresh runtime dependencies exactly as the ordinary operator sync point does.
4. **Restart** the machinery, confirm the dispatcher replays/reconciles cleanly, and run `./validate.sh` green before approving any new pitch.
5. **Journalize** the breakage and the recovery: what broke, which commit caused it, and the exact fallback actions taken.

A merger escalation is never a failure of the experiment — it is the machinery correctly deferring recovery-significant judgment to the human.
