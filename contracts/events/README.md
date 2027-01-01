# AI Factory event contract v1

This directory contains the base event contract and versioned payload contracts for the AI factory. It defines how SDK, CLI, API, and actor implementations must represent immutable factory facts as CloudEvents.

MP-02 established the contract plus local fixture validation. MP-05 adds the first operational payload contract, `pitch.approved` v1. MP-06 adds the operational payload contracts `implementation.completed` v1 and `audit.completed` v1. MP-12/13 adds the operational intervention payload contracts `human_intervention.requested` v1 and `human_intervention.resolved` v1. The executable harness in this directory proves the contract artifacts against fixture files. It is not the reusable SDK validation layer, is not a public validation API, does not publish or consume Kafka messages, and does not require a broker or network access.

## Contract status and versioning

The base envelope and payload contracts in this directory are version `v1` contract artifacts.

A published contract version is immutable. Changing a published envelope rule, event type meaning, or payload shape requires a new contract version, such as `v2`, or a new versioned event type. A version must never be silently mutated after publication. The local registry distinguishes non-operational fixture-only entries from operational entries; MP-05 adds `pitch.approved` v1 as the first operational entry.

## Event semantics

Factory events are immutable domain facts expressed in the past tense. They describe something that already happened; they are not commands and must not request future work.

Event types must not use command-style names such as `create`, `approve`, `run`, `delete`, or other imperative verbs. Event types must not encode a target actor, recipient, consumer, dispatcher, or routing destination. Routing and dispatch decisions are transport or consumer concerns, not part of the fact type.

Events are semantically self-contained: the envelope plus its versioned JSON object payload must carry enough information for a consumer to interpret the fact without treating the event as a command envelope.

## Event type naming

Every event type must match:

```text
ai_factory.<domain>.<fact>.v<major>
```

The machine-enforced syntax is:

```text
^ai_factory\.[a-z][a-z0-9_-]*\.[a-z][a-z0-9_-]*\.v[1-9][0-9]*$
```

In this syntax:

- `<domain>` and `<fact>` are single dot-delimited semantic segments beginning with a lowercase ASCII letter and otherwise using lowercase ASCII letters, digits, `_`, or `-`;
- `<major>` is a positive decimal integer without leading zeroes;
- `<fact>` must be a past-tense fact name by contract review, even though past tense cannot be enforced mechanically by the regular expression;
- the type must not encode a command or target actor.

The deliberately non-operational fixture type remains:

```text
ai_factory.contract_fixture.recorded.v1
```

This type exists solely to prove validation mechanics. It must never be treated as an operational factory fact and must never be written to the operational events topic.

MP-05 registers the first operational event type:

```text
ai_factory.pitch.approved.v1
```

Its schema URN is exactly `urn:ai-factory:schema:pitch.approved.v1`.

MP-06 registers two further operational event types:

```text
ai_factory.implementation.completed.v1
ai_factory.audit.completed.v1
```

Their schema URNs are exactly `urn:ai-factory:schema:implementation.completed.v1` and `urn:ai-factory:schema:audit.completed.v1`.

MP-12/13 registers two intervention event types:

```text
ai_factory.human_intervention.requested.v1
ai_factory.human_intervention.resolved.v1
```

Their schema URNs are exactly `urn:ai-factory:schema:human_intervention.requested.v1` and `urn:ai-factory:schema:human_intervention.resolved.v1`.

MP-28 registers four deterministic Reactor event types:

```text
ai_factory.reactor.work_registered.v1
ai_factory.reactor.registration_accepted.v1
ai_factory.reactor.registration_rejected.v1
ai_factory.reactor.work_released.v1
```

Their schema URNs are exactly `urn:ai-factory:schema:reactor.work_registered.v1`, `urn:ai-factory:schema:reactor.registration_accepted.v1`, `urn:ai-factory:schema:reactor.registration_rejected.v1`, and `urn:ai-factory:schema:reactor.work_released.v1`.

MP-30 registers thirteen deterministic Provisioner event types for the desired-state permanent-actor control plane:

```text
ai_factory.provisioner.actor_declared.v1
ai_factory.provisioner.actor_retracted.v1
ai_factory.provisioner.declaration_accepted.v1
ai_factory.provisioner.declaration_rejected.v1
ai_factory.provisioner.reconcile_started.v1
ai_factory.provisioner.reconcile_completed.v1
ai_factory.provisioner.instance_created.v1
ai_factory.provisioner.instance_started.v1
ai_factory.provisioner.instance_healthy.v1
ai_factory.provisioner.instance_degraded.v1
ai_factory.provisioner.instance_stopped.v1
ai_factory.provisioner.instance_removed.v1
ai_factory.provisioner.instance_blocked.v1
```

Their schema URNs are exactly the corresponding `urn:ai-factory:schema:provisioner.<fact>.v1` values. Declarations and retractions are immutable input facts from the architect; the remaining types are Provisioner-published facts. Because CloudEvents causation is singular, reconciliation triggered by multiple inputs records join evidence in the `trigger_event_ids` payload field rather than multiple causation IDs.

The intake pipeline registers two operational event types:

```text
ai_factory.intake.submitted.v1
ai_factory.intake.verdict_recorded.v1
```

`ai_factory.intake.submitted.v1` records source-agnostic submission of arbitrary work-description text plus minimal routing metadata at the factory intake. `ai_factory.intake.verdict_recorded.v1` records the intake gatekeeper's buildability verdict for a work submission. Their schema URNs are exactly `urn:ai-factory:schema:intake.submitted.v1` and `urn:ai-factory:schema:intake.verdict_recorded.v1`.

The implementation, audit, and merge contracts each register a v2 alongside the original v1:

```text
ai_factory.implementation.completed.v2
ai_factory.audit.completed.v2
ai_factory.merge.completed.v1
ai_factory.merge.completed.v2
```

The v2 types add the optional `acp_session_metadata` field carrying raw pass-through ACP session metadata verbatim inline per ADR-001; `ai_factory.merge.completed.v1` and `ai_factory.merge.completed.v2` record the integration of a verified implementation chain into the target repository base branch by the Merger. Their schema URNs are exactly the corresponding `urn:ai-factory:schema:<domain>.<fact>.v<major>` values derived from type.

Operator work cancellation registers three operational event types:

```text
ai_factory.work_cancellation.requested.v1
ai_factory.work_cancellation.applied.v1
ai_factory.work_cancellation.applied.v2
```

`ai_factory.work_cancellation.requested.v1` records an operator's truthful withdrawal of submitted or in-flight work, keyed by the work identifier; it is idempotent and irreversible. `ai_factory.work_cancellation.applied.v1` records factory machinery applying an operator cancellation at a defined boundary as the terminal operator-cancelled state of the work. `ai_factory.work_cancellation.applied.v2` additionally carries the truthful record of what the machinery did about the chain's delivery pull request: `closed` or `commented` through the credentialed GitHub adapter when one existed, or `none-existed` when the cancelled chain never produced a delivery pull request. Their schema URNs are exactly the corresponding `urn:ai-factory:schema:work_cancellation.<fact>.v<major>` values derived from type.

The liveness contract registers one operational event type:

```text
ai_factory.liveness.heartbeat.v1
```

`ai_factory.liveness.heartbeat.v1` records one periodic dispatcher liveness heartbeat so that heartbeat absence within a bounded window is itself observable evidence of factory death. Its schema URN is exactly `urn:ai-factory:schema:liveness.heartbeat.v1`.

## Required envelope attributes

Every factory event must be a JSON object containing exactly these required top-level attributes in addition to any optional or valid extension attributes:

| Attribute | Required value or syntax |
| --- | --- |
| `specversion` | exactly `"1.0"` |
| `id` | UUID syntax (`8-4-4-4-12` hexadecimal groups); no specific UUID version is required |
| `source` | begins with `urn:ai-factory:producer:` and ends in a valid identity suffix |
| `type` | matches `ai_factory.<domain>.<fact>.v<major>` |
| `time` | RFC3339 UTC timestamp in canonical uppercase `Z` form |
| `datacontenttype` | exactly `"application/json"` |
| `dataschema` | matches `urn:ai-factory:schema:<domain>.<fact>.v<major>` exactly derived from `type` |
| `actor` | begins with `urn:ai-factory:actor:` and ends in a valid identity suffix |
| `correlationid` | UUID syntax |
| `data` | a JSON object |

`data` is mandatory even when an event type has no additional payload content; such an event type may use the empty object `{}` if its payload schema permits it. Non-object `data` and missing `data` are invalid.

The machine-readable base envelope schema is [`schemas/base-envelope.v1.schema.json`](schemas/base-envelope.v1.schema.json), using JSON Schema Draft 2020-12. The fixture validation harness also performs cross-field validations that JSON Schema cannot express, such as equality relationships between identifier fields and exact `type`/`dataschema` derivation.

## JSON object member uniqueness

Any duplicate JSON object member anywhere in the event document is invalid. This applies equally to top-level envelope attributes, nested objects, and payload objects. Duplicate members are invalid whether their duplicate values are equal or different. Validation must not rely on normal JSON parser overwrite behavior because silently keeping only the last value loses information and makes validation evidence untrustworthy.

## Identity shape

CloudEvents `source` identifies the technical producing component. The factory extension attribute `actor` identifies the accountable semantic actor. Both are required; they are different identity roles and one does not replace the other.

The required prefixes are exactly:

```text
urn:ai-factory:producer:
urn:ai-factory:actor:
```

The suffix after either prefix must be non-empty lowercase ASCII. Letters and digits form identity atoms; `.`, `_`, `-`, and `:` may be used only as separators between non-empty alphanumeric atoms. No whitespace is allowed. The machine-enforced suffix shape is:

```text
^[a-z0-9]+(?:[._:-][a-z0-9]+)*$
```

The event contract validates identity shape only. Identity enrollment, authentication, cryptographic identity, and a closed registry of producers or actors remain outside the contract. MP-12/13 adds a separate actor catalog artifact under `contracts/actors/`; it is not an identity or authentication system.

## Time

`time` is mandatory even though it is optional in the base CloudEvents specification. It must be an RFC3339 timestamp in UTC. The canonical factory form uses uppercase `T` as the date/time separator and uppercase `Z` as the UTC suffix. Numeric offsets, including `+00:00`, and lowercase `z` are not accepted by the factory contract because they are not the canonical factory form.

RFC3339 positive leap-second representations are valid. A timestamp may use second `60` only as `23:59:60` on a UTC date when a positive leap second was actually inserted, such as `2016-12-31T23:59:60Z`. Second `60` at any other time or date is invalid. The fixture harness checks this against the complete positive leap-second date table through the most recent insertion, 2016-12-31.

The factory time profile explicitly rejects year `0000`. Valid factory timestamps use years `0001` through `9999`. This is a deliberate factory profile narrowing of RFC3339 — whose year-zero semantics are contested across specifications and validator ecosystems — and not an accident of any implementation. A timestamp with year `0000` is invalid even when every other component is well-formed; it is rejected as malformed time.

## Payload schema linkage

For event type:

```text
ai_factory.<domain>.<fact>.v<major>
```

the required `dataschema` value is exactly:

```text
urn:ai-factory:schema:<domain>.<fact>.v<major>
```

The `ai_factory.` event-type prefix is not repeated in the schema URN. Validation must reject any mismatch, including a syntactically valid schema URN for a different fact or version.

The local machine-readable registry is [`registry/event-types.v1.json`](registry/event-types.v1.json). For each registered event type it records the exact `type`, exact `dataschema`, local payload schema file, and explicit operational/fixture-only status. The top-level `fixture_only` flag accurately describes whether the registry contains only fixture entries; after MP-05 it is `false` because the registry is mixed. The validation harness checks registry internal consistency, confirms that each payload schema file declares the same `$id` as the registered `dataschema`, and rejects events whose type is not registered.

## Payload strictness

Payload schemas use JSON Schema Draft 2020-12. Payload objects are strict: unknown payload fields are invalid. Adding a payload field to a published event type requires a new payload contract version rather than silent mutation.

The clearly non-operational fixture schema [`schemas/payloads/contract_fixture.recorded.v1.schema.json`](schemas/payloads/contract_fixture.recorded.v1.schema.json) exists only to prove that payload validation, registry lookup, and strict unknown-field rejection work.

The first operational payload schema is [`schemas/payloads/pitch.approved.v1.schema.json`](schemas/payloads/pitch.approved.v1.schema.json). The `pitch.approved` v1 payload is strict and has exactly two required fields: `title` and `pitch_text`, both non-empty strings. `pitch_text` embeds the complete approved pitch text; `additionalProperties` is `false`.

MP-06 adds two operational payload schemas.

[`schemas/payloads/implementation.completed.v1.schema.json`](schemas/payloads/implementation.completed.v1.schema.json): the `implementation.completed` v1 payload is strict (`additionalProperties` is `false`) and has exactly these fields:

- `outcome` (required): string enum, exactly `completed` or `blocked`;
- `summary` (required): non-empty string;
- `repository` (required): non-empty string identifying the repository where the work landed;
- `commit` (optional): non-empty string when present;
- `branch` (optional): non-empty string when present.

No other fields are valid.

[`schemas/payloads/audit.completed.v1.schema.json`](schemas/payloads/audit.completed.v1.schema.json): the `audit.completed` v1 payload is strict (`additionalProperties` is `false`) and has exactly these fields:

- `verdict` (required): string enum, exactly `pass` or `reject`;
- `findings` (required): non-empty string;
- `commit` (optional): non-empty string when present — the commit state audited.

No other fields are valid.


MP-12/13 adds two operational intervention payload schemas.

[`schemas/payloads/human_intervention.requested.v1.schema.json`](schemas/payloads/human_intervention.requested.v1.schema.json): strict payload with required non-empty `summary` and `context`; optional `options` is an array of non-empty strings. No other fields are valid.

[`schemas/payloads/human_intervention.resolved.v1.schema.json`](schemas/payloads/human_intervention.resolved.v1.schema.json): strict payload with required non-empty `resolution` and optional non-empty `chosen_option`. No other fields are valid.

MP-28 adds four deterministic Reactor payload schemas.

[`schemas/payloads/reactor.work_registered.v1.schema.json`](schemas/payloads/reactor.work_registered.v1.schema.json): strict payload with required non-empty `title`, `work_text`, `target_repository`, `base_branch` (the same work/routing fields as `intake.submitted` v1) plus required `dependencies`, an array of unique UUID-shaped strings naming prior registration event IDs. An empty array is valid and means immediate release eligibility. No other fields are valid.

[`schemas/payloads/reactor.registration_accepted.v1.schema.json`](schemas/payloads/reactor.registration_accepted.v1.schema.json): strict payload recording deterministic acceptance, caused by the registration. Required: `registration_id` (UUID-shaped), `dependency_work_ids` (array of unique UUID-shaped strings), `dependency_semantics` (exactly the constant `all_of_terminal_merge`). No other fields are valid.

[`schemas/payloads/reactor.registration_rejected.v1.schema.json`](schemas/payloads/reactor.registration_rejected.v1.schema.json): strict payload recording loud deterministic rejection, caused by the registration. Required: `registration_id`, `rejection_reason` (enum `unknown-dependency` | `self-dependency` | `dependency-cycle`), non-empty `detail`, and `invalid_dependency_ids` (array of non-empty strings). No other fields are valid.

[`schemas/payloads/reactor.work_released.v1.schema.json`](schemas/payloads/reactor.work_released.v1.schema.json): strict payload recording deterministic release, caused by the dependent work registration. Required: `registration_id`, `dependency_work_ids`, `dependency_semantics` (constant `all_of_terminal_merge`), and `satisfying_trigger_event_ids` (array of unique UUID-shaped strings). Because CloudEvents causation has exactly one direct cause and a conjunctive dependency join can be triggered by several merge facts, the satisfying trigger evidence is explicit payload data rather than causation mechanics. No other fields are valid.

## Optional envelope attributes

When present, optional attributes have these rules:

- `causationid` must have UUID syntax and must not equal the event `id`;
- `subject` must be a non-empty string.

An absent optional attribute is valid. A present but empty `subject` is invalid.

Every CloudEvents String-typed context attribute in a factory event, including `subject` when present, must conform to the CloudEvents `String` type character rules of the CloudEvents v1.0.2 specification:

- no control characters U+0000–U+001F or U+007F–U+009F (inclusive);
- no Unicode noncharacters;
- no surrogate code points U+D800–U+DFFF.

Most other core attributes are already constrained to strict ASCII syntax patterns that exclude these characters mechanically; `subject` is the realistic hole this rule closes, and validation rejects a violating `subject` with the machine-readable failure code `subject-invalid-characters`. Unknown CloudEvents extension attribute values already enforce the same character rules for strings.

## Document-wide surrogate rejection

Surrogate code points (U+D800–U+DFFF) are invalid **anywhere** in a factory event document: in every string value at any depth — including payload strings inside `data` — and in every string object member name. The rejection is unconditional: even an adjacent high+low pair in a programmatically constructed Python string is not valid Unicode scalar data and does not become valid by resembling a UTF-16 astral encoding. Validation rejects any document containing a surrogate code point with the machine-readable failure code `document-string-unpaired-surrogate`, which locates the offending string by object path; the historical code name is retained for contract compatibility even though adjacency no longer affects rejection. This rule is independent of the CloudEvents context-attribute character rules above: it applies to the whole document, not only to context attributes.

Properly paired JSON escape sequences decode to legitimate astral scalar characters (for example emoji) and remain valid everywhere; they are not surrogate code points in the parsed document and are never rejected by this rule.

Unlike CloudEvents String-typed context attributes, control characters and Unicode noncharacters remain **valid** in payload data strings. Newlines and tabs in markdown payload text such as `pitch_text` are legitimate content, and payload data is user content rather than a CloudEvents context attribute, so the context-attribute character restrictions never apply inside `data`. Only surrogate code points are rejected there.

## Correlation and causality

`correlationid` identifies the root event of a causal chain. `causationid` identifies the direct causing event when one exists.

For a root event:

- `correlationid` equals the root event's own `id`;
- `causationid` is absent.

For a caused event:

- `correlationid` is the `id` of the root event in the causal chain;
- `causationid` is the `id` of the direct causing event;
- `causationid` must not equal the caused event's own `id`;
- because `correlationid` identifies the root rather than the caused event itself, a caused event cannot use its own `id` as `correlationid`.

MP-02 validates identifier syntax and these fixture-visible semantics only. It does not verify the historical existence, ordering, or content of referenced events.

### Domain causality rules for the operational cycle

Beyond envelope syntax, MP-06 fixes the semantic causality rules of the minimal factory cycle. These rules are contractual meaning, not mechanically enforceable references: validation cannot verify that the referenced events exist, so the emitting actor is contractually responsible for correct chaining.

- A `pitch.approved` event is a root event: `correlationid` equals its own `id` and `causationid` is absent. It opens the causal chain of one factory work cycle.
- An `implementation.completed` event is caused by the `pitch.approved` event it implements: its `causationid` is the `id` of that `pitch.approved` event. Exception — correction cycles: when the implementation responds to a rejecting audit, its `causationid` is instead the `id` of the rejecting `audit.completed` event it responds to.
- An `audit.completed` event is caused by the `implementation.completed` event it audits: its `causationid` is the `id` of that `implementation.completed` event.
- `correlationid` propagates through the whole cycle per the correlation rules above: every event in the cycle — the root `pitch.approved`, every `implementation.completed` (including correction cycles), and every `audit.completed` — carries the `id` of the root `pitch.approved` event as its `correlationid`. A correction loop never starts a new correlation chain; it extends the existing one.

## CloudEvents extension attributes

The envelope is open to unknown CloudEvents extension attributes, but only within the CloudEvents attribute rules and this contract's strict value rules.

An unknown extension attribute name is valid only when it consists entirely of lowercase ASCII letters or digits:

```text
^[a-z0-9]+$
```

CloudEvents additionally recommends that attribute names be descriptive and terse and not exceed 20 characters. Those recommendations are not mandatory rejection rules in MP-02 because the approved contract requires acceptance based on the mandatory lowercase-letter/digit name rule; names beginning with digits are therefore valid.

Unknown extension attribute values must conform to the CloudEvents attribute type system as represented in JSON. Therefore they may be valid strings, booleans, or signed 32-bit integers. Strings must not contain disallowed Unicode control characters, noncharacters, or surrogate code points. JSON objects, JSON arrays, null, and non-integral numbers are not valid extension values.

Unknown extension attributes are never required for validation success. Valid events may omit them entirely.

`data_base64` is never valid in this factory contract. Factory events require `data` as a JSON object, so binary CloudEvents payload encoding and the mutually exclusive `data_base64` member are outside the contract.

Known contract attributes are validated exactly according to their own rules; the open extension mechanism does not weaken those rules.

## Kafka transport mapping for future publication

MP-02 does not publish to Kafka. When MP-03 or later operational tooling publishes factory events, the mandatory Kafka mapping for factory events is structured CloudEvents JSON:

- the complete structured CloudEvents JSON document is the Kafka message value, encoded as UTF-8 JSON;
- the Kafka message key is exactly the event `correlationid`;
- the Kafka `content-type` header is exactly `application/cloudevents+json; charset=UTF-8`.

The primary factory event topic is `ai-factory.events.v1`, but MP-02 validation does not connect to it. CloudEvents binary mode and batch mode are not part of this contract.

## Local validation boundary

The fixture validation harness is [`validate_fixtures.py`](validate_fixtures.py). It exists solely to prove these contract artifacts against local fixture files. It is not a reusable runtime validation library or public validation API and must not be imported as the future SDK contract layer.

Validation is completely local:

1. no Kafka client is created;
2. no broker access is required;
3. no network access is used by the validation operation;
4. validation reads only files under `contracts/events/` plus the installed local JSON Schema dependency.

The operation succeeds only when:

- the machine-readable schemas and local registry are internally consistent;
- every valid fixture passes;
- every invalid fixture is rejected with its explicitly expected failure code;
- companion fixture payload files exactly match the `data` objects of their valid fixture events.

Validation failures identify the fixture file, a failure code, and a human-readable reason sufficient to diagnose the failure.

Run validation from the repository root after installing dependencies:

```sh
.venv/bin/python contracts/events/validate_fixtures.py
```

## Directory layout

```text
contracts/events/
  README.md                                  this contract documentation
  validate_fixtures.py                       fixture-only validation harness
  schemas/
    base-envelope.v1.schema.json             base CloudEvents envelope schema
    payloads/
      contract_fixture.recorded.v1.schema.json
                                               non-operational fixture payload schema
      pitch.approved.v1.schema.json            operational pitch approval payload schema
      implementation.completed.v1.schema.json  operational implementation outcome payload schema
      audit.completed.v1.schema.json           operational audit verdict payload schema
  registry/
    event-types.v1.json                      local event-type registry
  fixtures/
    invalid-expectations.json                explicit invalid-fixture failure expectations
    payloads/                                companion fixture payload objects
    events/
      valid/                                 valid fixture events
      invalid/                               invalid fixture events
```

All fixture-only types and payload examples are artificial laboratory fixtures. They are not operational factory domain facts. The operational `pitch.approved` contract is real factory contract surface; its fixture files are validation examples, not published facts.
