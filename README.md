# AI Factory

This repository is the AI factory laboratory. MP-01 adds only repository-owned operational tooling for validating access to an external Kafka-compatible broker and the factory topic namespace. It is not an SDK, event schema system, CloudEvents implementation, dispatcher, or broker provisioning mechanism.

MP-02 adds the local event contract artifacts under `contracts/events/` and a fixture-only validation harness. That harness is not a reusable runtime validation library or public validation API.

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
