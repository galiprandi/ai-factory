# Runbook: manual-actor factory cycle (MP-06)

This runbook is the reproducible step-by-step procedure for a human operator to
walk the minimal factory cycle — ingest an approved pitch, emit implementation
facts as a manual Builder, emit audit facts as a manual Auditor — using only the
event CLI and the ingestion API. Every fact is contract-validated and causally
traceable in the primary event log.

The procedure is deliberately manual. Nothing here automates any actor decision;
the operator is the actor, and the event tooling is only the recording mechanism.

## 0. Preconditions

- Repository Python environment exists (`.venv/`). All commands run from the
  repository root.
- Broker access configured explicitly:

  ```sh
  export AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092'
  ```

- Your actor identity is the suffix after `urn:ai-factory:actor:` — for example
  `human.german`. Either export it once:

  ```sh
  export AI_FACTORY_ACTOR='human.german'
  ```

  or pass `--actor <suffix>` to every emitting command. There is no default
  actor identity; a missing actor fails closed before any write.

- The pitch text has been **explicitly approved by the user** before ingestion.
  Ingestion of an unapproved pitch is a factory-rule violation, not a tooling
  violation — the tooling cannot detect it.

- CLI shorthand used below:

  ```sh
  CLI='.venv/bin/python scripts/events/event_cli.py'
  ```

## 1. Start the ingestion API

In a separate terminal, from the repository root:

```sh
AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS='lenovo.local:9092' \
    .venv/bin/python scripts/events/ingestion_api.py \
    --host 127.0.0.1 --port 18080
```

The startup line must report `"publishTopic":"ai-factory.events.v1"` for the real
walkthrough. (For mechanical rehearsal only, pass `--topic ai-factory.smoke.v1`
and the smoke topic everywhere below instead — never mix the two.)

## 2. Ingest the approved pitch

```sh
$CLI ingest \
    --pitch-file .factory/pitches/<pitch-file>.pitch.md \
    --title '<pitch title>'
```

Success prints one JSON line with `"status":"published"` and the root event's
`id` and `correlationid` — equal for the root event. Record them:

```sh
PITCH_ID='<event id from the ingest output>'
CORRELATION_ID="$PITCH_ID"   # correlationid of the root pitch event, constant for the whole cycle
```

Failure handling:

- non-zero exit `2`: usage problem (missing actor, unreadable/non-UTF-8 pitch
  file, malformed API URL, surrogate code point in a command-line argument or
  actor identity). Fix input; nothing was sent.
- non-zero exit `5`: the API is unreachable or did not answer. A failure
  definitely before the request is sent means nothing was ingested, but a
  timeout or dropped connection can occur after the request bytes were sent;
  in that case the pitch may already have been ingested even though no
  acknowledgment arrived. Exit `5` is therefore not unconditional proof of
  absence: inspect the bus first (step 3) before retrying whenever the send
  boundary is uncertain.
- non-zero exit `6`: the API rejected the submission. The machine-readable
  error or validation failure codes are printed on stdout and stderr. Exit `6`
  after HTTP `4xx`/`422` means nothing was published. **Exceptions requiring
  bus inspection:** if stderr says the API answered `201` with a malformed
  response shape, or says the transport-level HTTP response was malformed,
  incomplete, or dropped after the request was sent, the pitch may or may not
  be ingested — do **not** retry blindly; inspect the bus first (step 3) and
  only retry if the event is absent.

## 3. Read the bus — verify the root fact

```sh
$CLI tail ai-factory.events.v1 -n 5
```

Locate the `pitch.approved` event. Verify in its JSON line:

- `validation.status` is `valid`;
- `decoded.document.id` equals `PITCH_ID`;
- `decoded.document.correlationid` equals `PITCH_ID` and `causationid` is absent
  (root event);
- `decoded.envelope.actor` is your actor URN;
- `decoded.data.title` and `decoded.data.pitch_text` are the approved content.

If the event is missing or invalid, stop: the cycle has not started. Do not
emit implementation facts for a pitch that is not traceable in the log.

## 4. Implement the pitch (manual Builder work)

Do the actual work in the repository — edit code, run tests — exactly as the
approved pitch scopes it. This step produces no events by itself. When the work
reaches a terminal outcome (`completed` or `blocked`), record the fact.

## 5. Emit `implementation.completed`

Write the payload JSON object to a temporary file, for example `/tmp/impl-data.json`:

```json
{
  "outcome": "completed",
  "summary": "<honest one-paragraph summary of what was implemented>",
  "repository": "ai-factory/penguin",
  "commit": "<full commit sha if committed>",
  "branch": "<branch name if applicable>"
}
```

`outcome` is exactly `completed` or `blocked`; `summary` and `repository` are
required non-empty strings; `commit`/`branch` are optional but non-empty when
present. Then publish — causally chained to the causing event:

**First implementation** (caused by the pitch approval):

```sh
$CLI publish \
    --type ai_factory.implementation.completed.v1 \
    --data-file /tmp/impl-data.json \
    --correlation-id "$CORRELATION_ID" \
    --causation-id "$PITCH_ID"
```

Success prints the full published event. Record its id:

```sh
IMPL_ID='<event id from the publish output>'
```

The CLI validates through the SDK before any broker write: a validation failure
(exit `1`) writes nothing — fix the payload and re-run.

## 6. Audit the implementation (manual Auditor work)

Independently verify the implementation against the approved pitch: scope,
no-gos, rejection criteria, empirical done criteria. Be honest — a `pass`
verdict without real verification is a rejection-criteria violation for the
whole experiment.

## 7. Emit `audit.completed`

Write the payload, for example `/tmp/audit-data.json`:

```json
{
  "verdict": "pass",
  "findings": "<honest audit findings: what was verified and how>",
  "commit": "<commit state audited, if applicable>"
}
```

`verdict` is exactly `pass` or `reject`; `findings` is a required non-empty
string. Publish — always caused by the implementation event it audits:

```sh
$CLI publish \
    --type ai_factory.audit.completed.v1 \
    --data-file /tmp/audit-data.json \
    --correlation-id "$CORRELATION_ID" \
    --causation-id "$IMPL_ID"
```

## 8. Verify the causal chain

```sh
$CLI tail ai-factory.events.v1 -n 10
```

Verify exactly one clean chain for the cycle:

1. `pitch.approved` — root: `correlationid == id`, no `causationid`;
2. `implementation.completed` — `causationid` is the pitch id (or the rejecting
   audit id for a correction, see below), `correlationid` is the root pitch id;
3. `audit.completed` — `causationid` is the implementation id it audited,
   `correlationid` is the root pitch id.

Every event's `validation.status` must be `valid`. Actor identities must be the
`human.*` actors who actually did the work.

## 9. Correction loop — causal chaining rules

When the audit verdict is `reject`, the cycle continues inside the **same**
correlation chain — a correction never starts a new chain:

1. The corrected implementation work is recorded as a **new**
   `implementation.completed` whose `causationid` is the id of the **rejecting
   `audit.completed`** it responds to — not the pitch id. `--correlation-id`
   stays the root pitch id.
2. The re-audit is a new `audit.completed` caused by that new implementation
   event, exactly as in step 7.
3. Repeat as needed. The chain grows linearly:
   `pitch.approved → implementation.completed → audit.completed (reject)
   → implementation.completed → audit.completed …`

A `blocked` implementation outcome ends the Builder's work but not the chain's
semantics: if the blocker is later resolved, the new implementation fact is
still caused by whatever fact it responds to (the pitch, or the rejecting
audit), never parentless.

## 10. Failure handling summary

- Any validation failure (exit `1` from `publish`): nothing was written. Fix
  the payload or causality flags and re-run — re-running a failed publish is
  safe because validation precedes any broker write.
- Broker/publish failure (exit `4`): the write was not acknowledged. Inspect
  the bus with `tail` before retrying to avoid a duplicate fact; if the event
  is absent, re-run. Duplicates cannot be deleted — the log is immutable — so
  when in doubt, verify first.
- An event published with wrong content is permanent. The only correction is a
  new event; document the mistake in the new event's summary/findings.

## 11. Topic discipline

- The real walkthrough uses `ai-factory.events.v1` only, exactly once per fact.
- Mechanical tests, rehearsals, and evidence harnesses use `ai-factory.smoke.v1`
  only and are always distinctly marked.
- `ai-factory.deadletter.v1` is never written by any manual procedure in this
  runbook.
