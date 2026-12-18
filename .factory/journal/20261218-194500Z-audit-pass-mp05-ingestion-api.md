# Audit pass: MP-05 — Ingestion API and pitch.approved

- Timestamp: 2026-12-18T19:45:00Z
- Status: audit-pass (independent auditor, corrected state)

## Process

1. First audit: REJECT (3 violations) — journalized in commit `5bc14a0` region.
2. Shaper clarification `20261218-173253Z`: unpaired surrogates invalid document-wide; control chars/noncharacters valid in payload data.
3. Builder corrections — claim journalized `20261218-193100Z`.
4. Independent re-audit: PASS.

## Re-audit verification highlights

- Content-Length adversarial matrix (raw sockets): Unicode digits, 4300/5000-digit strings, non-numeric, signed, fractional, empty, missing, duplicated — all machine-readable 4xx, zero 500s/crashes/hangs.
- Unpaired surrogates rejected document-wide (values and member names, any depth) with `document-string-unpaired-surrogate`; SDK/harness/fixtures/docs aligned; 3 new negative fixtures; properly-paired astral escapes and control chars/noncharacters in payload remain valid (verified live: 201 published).
- write_json surrogate-safe fallback verified end-to-end — no connection drop.
- README failure table accurate against live behavior.
- Regression: 200/200 offline tests, no-network PASS, fixture harness 5/5 valid + 41/41 invalid, integration evidence 25/25 checks.
- `ai-factory.events.v1` exactly 1 message before and after all audit activity; deadletter 0; no new dependencies; no scope creep.

## Residual accepted risks

- Programmatically constructed adjacent high+low surrogate pair passes validation but crashes serialization — unreachable through JSON input (Python's json decoder merges paired escapes into astral scalars); future hardening note only.
- `subject` with surrogate yields two failure codes (expected subset-matching semantics).

## First real factory event (permanent log history)

- Topic `ai-factory.events.v1`, offset 0, id `aadb9184-d03e-43ee-a491-57082afd4809`
- type `ai_factory.pitch.approved.v1`, actor `urn:ai-factory:actor:human.german`, source `urn:ai-factory:producer:ingestion-api`, root event
- pitch_text byte-identical to canonical artifact `.factory/pitches/mp05-ingestion-api.pitch.md`
