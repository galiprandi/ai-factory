# Approved pitch: MP-05 — Ingestion API and `pitch.approved`

Status: approved as BET by explicit user confirmation on 2026-12-18.
This artifact preserves the canonical approved pitch text. It is shaping output, not implementation.

## 1. Validated final objective

Prove the factory's ingestion path end to end for the first time: define the first real domain event contract (`pitch.approved` v1), expose a minimal local HTTP API that validates identity and schema before publishing, and write the first real fact — the approval of MP-05 itself — into `ai-factory.events.v1`.

## 2. Problem and evidence

Everything built so far is mechanics without domain meaning: the bus, contract, SDK, and CLI have never carried a real factory fact. The validated architecture says the first event enters the bus only after explicit user approval of a pitch, published through an ingestion API that validates schema and identity. MP-05 is that moment. All round decisions are journalized: contract+API coupled scope, full-text+minimal-metadata payload, stdlib HTTP, first real write confirmed, two-field payload, actor suffix in request body, CLI ingest deferred to MP-06, `.factory/pitches/` artifact location.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. A strict JSON Schema payload contract `pitch.approved` v1 exists: exactly two required fields, `title` and `pitch_text`, both non-empty strings; `additionalProperties: false`; registered in the event-type registry as the first operational entry with exact type `ai_factory.pitch.approved.v1` and dataschema `urn:ai-factory:schema:pitch.approved.v1`.
2. Contract fixtures prove the new payload validation: valid pitch payload passes; missing/empty/extra/wrong-typed fields rejected; the MP-02 harness and SDK corpus outcomes remain green with updated totals.
3. A minimal HTTP ingestion API exists using only the Python standard library, binding localhost by default with configurable host/port, with no authentication in the documented v1 laboratory posture.
4. The API accepts ingestion requests carrying JSON body with `actor` (suffix), `title`, `pitch_text`; composes the actor URN; validates shape, payload, and contract through the SDK; publishes `pitch.approved` with producer identity for the API.
5. Successful ingestion returns the published event id, correlationid, and delivery metadata.
6. Validation failures return machine-readable failure codes with HTTP 4xx and write nothing. Broker/config failures return clear 5xx errors.
7. Malformed JSON, wrong content types, unknown fields, empty strings, invalid actor suffixes, and oversized/garbage input all fail closed.
8. The API's publish target is configurable at server startup/construction, defaulting to `ai-factory.events.v1`; automated happy-path evidence uses `ai-factory.smoke.v1` through that configuration, never the default path.
9. Negative-path evidence proves: no validation-failing request ever reaches any topic.
10. The canonical approved MP-05 pitch text exists as `.factory/pitches/` artifact (authored by the Shaper as shaping output).
11. Exactly one deliberate real ingestion publishes the MP-05 pitch approval to `ai-factory.events.v1` — the first real event in the primary log — verified by reading the log through the MP-04 CLI tail.
12. Repeated mechanical evidence never writes to the events topic; the real-write procedure is documented as deliberately one-shot.
13. `README.md` documents server operation, ingestion requests, failure modes, and the first-write procedure.

## 4. High-level conceptual solution

A thin stdlib HTTP service layer over the MP-03 SDK: parse request, validate identity and payload, construct via SDK, publish via SDK, report delivery. Contract artifacts gain the first operational payload schema. Evidence splits into repeatable mechanical tests (smoke topic, negative paths) and one deliberate real write (events topic).

## 5. Included scope

- `pitch.approved` v1 payload schema, registry update, contract fixtures.
- Ingestion API implementation and startup configuration.
- Negative-path and smoke happy-path evidence harness/tests.
- Documented first-real-write procedure and its execution evidence.
- README documentation.

## 6. No-gos

- No CLI ingestion command (deferred to MP-06).
- No generic event ingestion endpoint — only `pitch.approved`.
- No authentication, TLS, user management, or multi-tenancy.
- No web framework or new runtime dependencies.
- No consumer/subscription API, projections, actors, or dispatch.
- No deduplication/idempotent-ingestion machinery (documented residual risk).
- No repeated real writes to the events topic in evidence; no fixture-type writes to events ever.
- No mutation of MP-01/02/03/04 artifacts beyond the contract registry/schema/fixture additions this pitch explicitly includes.
- No secrets.

## 7. Critical constraints

- Registry gains its first operational entry without breaking fixture-only entries; harness/registry consistency checks must pass.
- Every request validation uses the canonical contract artifacts through the SDK — no reimplemented validation in the API layer.
- The one-shot real write must embed exactly the canonical `.factory/pitches/` artifact text.
- The first real event is a root event: `correlationid` equals its own `id`, no `causationid`.
- API failure modes never leak partial success: a request either publishes exactly one event and reports it, or writes nothing.

## 8. Builder freedoms

- Endpoint paths, response shapes beyond required content, server module layout.
- Exact producer identity suffix for the API.
- Request size limits and their values.
- Test/evidence organization within constraints.
- Server lifecycle mechanics for evidence (start/stop, port selection).

## 9. Rabbit holes and risks

### Rabbit holes

- OpenAPI/Swagger tooling, versioning negotiation, content negotiation.
- Auth design, rate limiting, production hardening.
- Idempotent ingestion or duplicate detection.
- Generic event ingester abstraction.

### Residual risks

- Duplicate submissions create duplicate approval events — accepted v1 behavior, not yet guarded.
- Declared (unverified) actor identity can be spoofed by any local client — accepted v1 laboratory posture.
- stdlib HTTP server is single-threaded/simple; fine for local lab, not production.
- The first real write is irreversible log history; content errors cannot be edited, only corrected by new events.

## 10. Empirical done and acceptable evidence

1. Harness and SDK corpus pass with updated totals including pitch.approved fixtures.
2. Smoke happy path: API started with smoke target; valid ingestion returns event id + metadata; message visible on smoke with correct type/actor/payload, validated through CLI tail.
3. Negative matrix evidence: at least malformed JSON, missing actor, invalid actor suffix, missing/empty/extra/wrong-typed payload fields, unknown content-type — each returns 4xx/non-zero with codes, zero bytes written (watermarks prove it).
4. Broker-down evidence: clear failure response, no hanging, no silent success.
5. First real write: `ai-factory.events.v1` contains exactly one event after the procedure — the MP-05 pitch approval, root event, valid under contract, embedding the canonical artifact text, actor identity of the approving human — verified by independent read.
6. Events topic contains nothing else; no fixture-type messages in events ever.
7. Offline test suite green; no-network evidence for offline portions.
8. README reproduction.

## 11. Rejection criteria

- Any validation reimplemented outside the SDK path.
- Any negative-path request writes to a topic.
- More than one real write in events, or any fixture/test write there.
- New dependencies, framework, auth scope creep, CLI ingest command, or generic ingestion endpoint.
- First real event invalid under the contract or not matching the canonical artifact text.
- Registry/harness inconsistency.

## 12. Shaper recommendation

BET.

Evidence: all MP-05 round decisions journalized; MP-02/03/04 artifacts audited and committed; decomposition map positions this as the walking-skeleton ignition point.

Objections: the first real write is irreversible history; the API is intentionally fragile laboratory tooling and must never be mistaken for production design.

Accepted v1 residual risks confirmed by the user: duplicate ingestion without dedup, declared unverified identity, local API without auth.
