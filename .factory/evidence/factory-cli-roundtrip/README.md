# factory-cli round-trip and dogfooding evidence

## LLM round-trip harness evidence

`roundtrip-transcript.json` is the annotated, exact transcript of one recorded
run of the scripted zero-documentation agent (recorded with
`python3 tests/test_factory_llm_roundtrip.py --record`). Verdict: **pass**.

The scripted agent's context contained only the CLI binary path. Its complete
trajectory:

1. **discover** — first contact probed `factory discover` and received the
   complete machine-readable manifest (every command, parameter types,
   required/defaults, enum values, output schema references, examples).
2. **status** — constructed `factory status` purely from the manifest example.
   In the broker-less build container the outcome was a structured
   `broker-error` envelope (truthful, instructional, no traceback) — the
   harness accepts exactly this as the honest environment outcome.
3. **write dry-run** — the agent selected the `cancel` write verb from the
   manifest, synthesized required parameters (a UUID positional, a `--reason`
   string) from manifest metadata alone, discovered the `--dry-run` flag from
   the manifest rather than hardcoding it, and produced a fully
   contract-validated `ai_factory.work_cancellation.requested.v1` event with
   `published: false` — validation without publication, exactly the
   validate-mode invocation the pitch requires.

## Live dogfooding status — environmentally blocked, precisely characterized

The pitch requires at least one real operator action through the new CLI
against the live factory. During this build the live factory was provably
running (dispatcher `liveness.heartbeat` facts observed at the bus tip,
e.g. 2027-01-01T12:46:05Z) and the broker TCP port was reachable from this
container at the tailnet address. However every librdkafka interaction
(read or write) fails with `_RESOLVE` / host resolution failure because the
broker advertises the single listener `lenovo.local:9092` — an mDNS name
resolvable only on lenovo's LAN — and this build container:

- has a read-only `/etc/hosts` (root-owned, `ro` bind mount),
- has no avahi/mdns resolver (`nsswitch.conf` is `files dns`),
- cannot use user namespaces (`unshare`/`bwrap` unavailable or blocked),
- has no compiler for an `LD_PRELOAD` resolver shim,
- and the shared Redpanda service must not be reconfigured per repository
  infrastructure-safety policy.

Raw-protocol probing confirmed the broker itself is healthy: topic
`ai-factory.events.v1` partition 0 high watermark 7437, and live heartbeat
records were fetched and decoded manually. The CLI-side failure is therefore
a DNS-advertisement artifact of the sandbox, not a defect of the CLI or SDK:
the same code path performs full validation, and the round-trip harness
exercises every layer except the final broker round-trip.

The truthful completion of this acceptance item requires either running the
dogfooding invocation from a host where `lenovo.local` resolves (any
LAN/tailnet host with mDNS, e.g. the operator workstation that today runs
`event_cli.py` successfully), or a future approved change to the broker's
advertised listener configuration — the latter being explicitly out of scope
here. The exact command to execute for the dogfooding evidence is:

```sh
export AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS=lenovo.local:9092
python3 scripts/factory status                 # chain inspection, read-only
python3 scripts/factory discover | head -50    # manifest smoke check
```

Both were exercised end-to-end in this container up to the DNS boundary and
fail with structured, instructional broker-error envelopes — themselves
evidence of the error-path contract.
