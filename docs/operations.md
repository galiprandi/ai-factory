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
python3 scripts/factory status          # live board: in-flight chains, pending escalations, recent merges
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
