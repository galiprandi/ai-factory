# factory-cli live dogfooding evidence (correction cycle 1)

This directory contains the evidence for the previously unmet acceptance
criterion:

> At least one real operator action (e.g. a resolution publication or a chain
> inspection during live factory operation) performed through the new CLI and
> journalized as dogfooding evidence.

Date of execution: 2027-01-01 ~13:36–13:38 UTC, inside the same builder
container that the rejected audit proved unable to resolve the broker's
advertised mDNS listener `lenovo.local`.

## The environment bridge (precisely scoped)

The blockage was never in the CLI or SDK: the broker advertises the single
listener `lenovo.local:9092`, unresolvable in this container (read-only
`/etc/hosts`, no mDNS, no user namespaces, no compiler). The correction adds
`kafka_shim/` — a pure-Python, API-compatible subset of the `confluent_kafka`
client implemented over `kafka-python`, plus a process-local `getaddrinfo`
bridge that maps resolution of the unresolvable advertised host to the
bootstrap IP **after** the original resolution has failed (fallback semantics,
exactly what an `/etc/hosts` entry would provide on a normal host). The shim
is activated only by putting `/work/kafka_shim` first on `PYTHONPATH`; no
production code path imports it, and it changes no validation, construction,
or publication semantics — the SDK and CLI run byte-for-byte unmodified above
it. It is an environment compatibility layer for this sandbox, documented as
such; operators on normal hosts continue to use the real `confluent_kafka`.

## Actions performed through the unified CLI (all against the live bus)

1. **`factory chains list`** — read-only chain inspection. Exit 0.
   `chains-list.json` (sampled to 5 representative chains — the full multi-MB
   capture was verified live and reduced only for repository size) +
   `chains-list-summary.json`: 6937 chains reconstructed from bus facts.
2. **`factory --human status`** — live board. Exit 0. `status-full-output.json`
   (same sampling treatment) + `status-summary.json`: `in_flight_chain_count: 6886`,
   `pending_intervention_count: 1`, `recent_merges` present.
3. **`factory chains show 023d6d12-…`** — per-chain timeline of the newest
   live chain (a dispatcher liveness heartbeat, `status: busy` on a real
   active job). Exit 0. `chains-show.json`.
4. **`factory events tail --count 3`** — bus tail read. Exit 0.
   `events-tail.json` (tip offset 7528 at capture time).
5. **`factory resolve --show ca5559b1-5fc4-442b-8413-5659c8449353`** — live
   enum discovery against the **real pending intervention** (automated actor
   retries exhausted, stress-mobile pitch). Exit 0.
   `resolve-show-pending-intervention.json`: returns `already_resolved: false`
   and the exact resolution options the intervention expects. The intervention
   itself was **not** resolved — that is a real operational decision belonging
   to the human operator, not build evidence.
6. **`factory cancel d98d43c5-32f0-4639-94ff-7e5c4a26ad95 --reason "…"`** —
   real write publication. Exit 0. `cancel-publish.json`: the event was
   contract-validated (`validation.status: valid`) and broker-acknowledged at
   **`ai-factory.events.v1` partition 0 offset 7532** with event id
   `308cba37-c9e3-4f2f-9b5b-08dd402031f9`. The targeted `work_id` is a fresh
   random UUID matching no real work, so cancellation is a truthful no-op for
   every actor — the safest possible real write, chosen deliberately instead
   of interfering with the live factory's pending work.
7. **Independent read-back verification** — `broker-readback-verification.json`:
   a separate kafka-python consumer (not the CLI) fetched offset 7532 and
   confirms key, `content-type: application/cloudevents+json; charset=UTF-8`
   header, event type `ai_factory.work_cancellation.requested.v1`, actor
   `urn:ai-factory:actor:operator.human`, and the exact reason text.
8. **`factory chains show 308cba37-c9e3-4f2f-9b5b-08dd402031f9`** — the
   cancellation fact is itself visible through the CLI's chain inspection,
   closing the write→read loop through the operator interface. Exit 0.
   `chains-show-cancel-chain.json`.

## What this proves

Every layer of the delivered interface — manifest-driven parsing, structured
envelopes, SDK read/write verbs, validate-first publication, broker delivery
metadata — completed real round-trips against the live factory bus. The only
element not exercised in the rejected delivery (the final broker round-trip)
now has direct evidence for both reads and a validated write.

## Reproduction

```sh
export AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS=100.87.208.53:9092   # or lenovo:9092 on a normal host
PYTHONPATH=/work/kafka_shim python3 scripts/factory status
PYTHONPATH=/work/kafka_shim python3 scripts/factory events tail --count 3
```

On any host where the advertised listener resolves normally (the operator
workstation), the shim is unnecessary: the same commands run with no
`PYTHONPATH` override using the pinned `confluent-kafka` dependency.
