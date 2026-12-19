# Full pitch: MP-06 — Manual-actor walking skeleton

## 1. Validated final objective

Prove the factory's core hypothesis end to end without any automation: a human operator, using only the event tooling, walks the minimal Shape Up cycle — ingest an approved pitch, emit implementation facts as a manual Builder, emit audit facts as a manual Auditor — with every fact contract-validated and causally traceable in the primary event log.

## 2. Problem and evidence

The validated architecture states that manual actors must participate through the bus emitting the same facts future automated actors will emit — otherwise the experiment validates nothing about traceability or orchestration (`.factory/journal/20261217-154016Z-learning-manual-actors-must-stay-traceable.md`). Today exactly one domain fact exists in the log (`pitch.approved` for MP-05) and no tooling path exists for a human to ingest a pitch or emit actor work facts. MP-06 is the moment the factory first operates as a factory.

All round decisions journalized: minimal Shape Up cycle, real domain contracts v1, two event types, outcome+references payloads, CLI ingest + documented runbook executed as real evidence (`20261218-200000Z`).

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. Payload contract `implementation.completed` v1: type `ai_factory.implementation.completed.v1`, dataschema `urn:ai-factory:schema:implementation.completed.v1`. Strict schema, `additionalProperties: false`, required fields: `outcome` (string enum: `completed`, `blocked`), `summary` (non-empty string), `repository` (non-empty string identifying the repo where work landed). Optional: `commit` (non-empty string when present), `branch` (non-empty string when present). No other fields.
2. Payload contract `audit.completed` v1: type `ai_factory.audit.completed.v1`, dataschema `urn:ai-factory:schema:audit.completed.v1`. Strict schema, `additionalProperties: false`, required fields: `verdict` (string enum: `pass`, `reject`), `findings` (non-empty string). Optional: `commit` (non-empty string when present — the commit state audited). No other fields.
3. Causality rules documented in the contract: an `implementation.completed` is caused by the `pitch.approved` it implements — or, for correction cycles, by the rejecting `audit.completed` it responds to; an `audit.completed` is caused by the `implementation.completed` it audits. Correlation id propagates through the whole cycle per existing contract rules.
4. Contract fixtures prove both payloads: valid cases pass; missing/empty/extra/wrong-typed/invalid-enum cases rejected. Harness and SDK corpus stay aligned with updated totals.
5. CLI `ingest` command: submits an approved pitch file to the ingestion API — flags for pitch file, title, API URL (default localhost), and actor resolution consistent with existing CLI rules. Success prints the published event id and correlationid; API failures surface machine-readable codes with non-zero exit.
6. Runbook document: reproducible step-by-step manual cycle using only the CLI — ingest pitch, read the bus with tail, emit implementation.completed, emit audit.completed — including failure handling and the correction-loop causal chaining rules.
7. Evidence walkthrough executed for real on `ai-factory.events.v1`: a small real micro-pitch — the programmatic surrogate-pair serialization hardening left as residual risk in MP-05 — is approved by the user, ingested via CLI, manually implemented, and manually audit-observed, producing the full causal chain in the primary log: pitch.approved → implementation.completed → audit.completed.
8. Every walkthrough event validated under the contract; every step reproducible from the runbook alone.
9. `README.md` updated: ingest command usage and runbook location.

## 4. High-level conceptual solution

Thin contract additions following the exact MP-05 pattern, one new CLI command over the existing ingestion API, and a runbook whose execution doubles as the integration evidence — the first time the primary log carries a complete causal work cycle.

## 5. Included scope

- Two payload schemas, registry updates, fixtures, contract documentation.
- CLI `ingest` command with offline and integration tests.
- Runbook document under `.factory/` or `docs/` (Builder freedom on exact location).
- Real walkthrough execution and its evidence.
- README updates.

## 6. No-gos

- No work-claim/assignment events, no dispatcher logic, no subscriptions.
- No consumption API in the SDK — reading stays in CLI tooling.
- No new event types beyond the two scoped.
- No changes to ingestion API behavior (it already accepts only pitch.approved — correct).
- No domain-specific emit commands in the CLI beyond `ingest` — implementation/audit facts are published through the existing domain-agnostic `publish` command.
- No validators, supervisor, merger, projections, or automation of any kind.
- No new runtime dependencies.
- No writes to events topic during mechanical tests — mechanical evidence uses smoke; only the deliberate walkthrough writes real events.
- No mutation of MP-01/02/03/04/05 implementation artifacts beyond contract registry/schema/fixture additions.

## 7. Critical constraints

- Walkthrough events must form one clean causal chain with correct correlation propagation.
- The walkthrough pitch (surrogate-pair hardening) is small and real — implementation must actually fix the issue and its audit must be honest; the walkthrough is not theater.
- The user approves the walkthrough pitch text before ingestion — same rule as every pitch.
- Mechanical/negative evidence never touches the events topic.
- ingest must fail closed: unreachable API, validation failure, missing actor identity — all clear non-zero exits, nothing fabricated.

## 8. Builder freedoms

- CLI ingest flag naming and output formatting details.
- Runbook structure and exact file location.
- Test organization.
- Ordering of work within the pitch (contracts first recommended).

## 9. Rabbit holes and risks

### Rabbit holes

- Richer workflow modeling (claims, assignments, retries, escalation events).
- Structured findings arrays, severity enums, machine-readable verdict taxonomies.
- Query/projection tooling to inspect chains.
- Automating any part of the walkthrough.

### Residual risks

- Two-field/minimal payloads may prove insufficient when automated actors arrive; accepted — immutable versioning exists precisely for that evolution.
- Manual walkthrough discipline depends on the operator following the runbook; nothing prevents skipping steps — accepted v1 posture, the experiment measures the trace not enforcement.
- The primary log accumulates walkthrough history permanently; content errors can only be corrected by new events.

## 10. Empirical done and acceptable evidence

1. Harness/SDK corpus green with updated totals including both new types' fixtures.
2. `ingest` offline tests pass with no network; integration evidence on smoke/API proves success output, validation failure surfacing, unreachable API failure.
3. Mechanical publish/tail evidence for both new types on smoke only.
4. Events/deadletter watermarks unchanged by all mechanical evidence.
5. The real walkthrough: primary log contains exactly one new complete chain — pitch.approved (root) → implementation.completed (caused by pitch) → audit.completed pass (caused by implementation) — all valid under contract, actor identities human.*, correlation consistent, verified by independent CLI tail reads.
6. The walked micro-fix is real: programmatic surrogate-pair serialization hardening implemented, tested, audit verdict honest.
7. Runbook reproducibility: every walkthrough step traceable to documented commands.
8. Offline suite green; no-network evidence passes.

## 11. Rejection criteria

- Any third event type, claim/assignment semantics, or dispatcher logic appears.
- Domain-specific emit commands beyond ingest.
- Mechanical evidence writes to events/deadletter.
- Causal chain broken or correlation inconsistent in the walkthrough.
- Schema validation reimplemented outside the SDK path.
- Walkthrough audit dishonest (pass verdict without real verification).
- New dependencies or mutation of prior audited implementation.

## 12. Shaper recommendation

**BET** — approved by the user 2026-12-18.
