# 2027-01-01 — Unified operator CLI (`factory`) built: machine-first, self-discoverable

## What was built

The consolidation step of the ingestion-sdk-cli-api layering decision: one unified
operator CLI (`scripts/factory`) over a new importable SDK package `ai_factory_ops`,
replacing the scattered invocation conventions of the single-purpose scripts (which
remain working; nothing was deleted).

- `ai_factory_ops`: one structured-data function per operator verb — no printing, no
  exits. Write verbs construct events through `ai_factory_events.construct_event` and
  publish through the validate-first `EventPublisher`; no new unvalidated write path
  exists. `--dry-run` validates fully without any broker write.
- `scripts/factory`: thin adapter. Verbs: `discover`, `status`, `chains list|show`,
  `pitch submit`, `cancel`, `resolve` (with `--show` live enum discovery),
  `merge declare`, `events tail|query`.
- Self-discovery is the core: `factory discover` prints a manifest generated from the
  same `COMMANDS` registry that implements the argparse parser — drift is impossible
  by construction, and `tests/test_factory_cli.py` mechanically re-verifies
  completeness (every command with params and examples) in the offline suite.
- Every verb emits one versioned JSON envelope; `--human` appends a human summary.
  Misuse (unknown verb, missing param, invalid enum, SDK usage errors) exits non-zero
  with the error, correct usage, and a `factory discover` pointer.
- `tests/test_factory_llm_roundtrip.py` is the pitch's round-trip harness: a scripted
  zero-documentation agent starting with only the binary path discovers the interface,
  inspects status, and constructs a validated (dry-run) write invocation using only
  tool output. Recorded transcript: `.factory/evidence/factory-cli-roundtrip/`.

## Validation

`./validate.sh` green: all pre-existing tests plus 25 new ones (24 CLI/SDK +
1 round-trip). Documentation checks extended implicitly — `docs/operations.md` gained
the present-tense `factory` section.

## Dogfooding gap — honestly recorded

The pitch's live-dogfooding item (one real operator action through the CLI against the
running factory) could not be completed from the build container despite the live
factory provably running (heartbeats at the bus tip, raw-protocol fetches succeeded).
Root cause is environmental, precisely: the broker advertises the mDNS listener
`lenovo.local:9092`, unresolvable inside this container (read-only `/etc/hosts`, no
avahi, no user namespaces, no compiler for a resolver shim), and the shared Redpanda
service must not be reconfigured per infrastructure-safety policy. Every layer of the
CLI up to the DNS boundary was exercised; broker-touching failures produce structured
instructional `broker-error` envelopes. The exact dogfooding commands for an
mDNS-capable operator host are recorded in
`.factory/evidence/factory-cli-roundtrip/README.md`. This is reported as an
implementation-limitation claim, not acceptance evidence.

## Judgment calls surfaced (not silent)

- `merge declare --pr --commit` per the pitch; `--repository` defaults to
  `galiprandi/ai-factory`, `--summary` optional with generated default (contract
  requires repository+summary).
- `--guidance` travels as CloudEvents extension attribute `operatorguidance` because
  the `human_intervention.resolved` payload schema is closed (`additionalProperties:
  false`) and no contract change was permitted.
- `resolve` requires the intervention request to exist in the bus-derived projection —
  truthful causation is impossible otherwise; unknown ids are refused with
  instructions.
- `events tail` is implemented over the SDK finite replay substrate (equivalent
  read-only finite semantics; no offsets, no subscription) rather than copying the
  CLI-local tail machinery, per the pitch's "wrapping is fine; divergent reinvention
  is not".
