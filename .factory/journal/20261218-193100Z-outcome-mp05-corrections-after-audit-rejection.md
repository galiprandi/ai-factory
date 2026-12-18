# Outcome: MP-05 corrections after audit rejection — Builder claim

- Timestamp: 2026-12-18T19:31:00Z
- Status: builder-claim (not acceptance)

## Scope

Corrections of the three violations from audit `ff8ecd50` under clarification `20261218-173253Z-decision-mp05-unpaired-surrogates-invalid-everywhere.md`.

## Builder claim (verified by the Builder, not yet audited)

1. Content-Length garbage now fails closed with machine-readable 4xx (`content-length-invalid` 400 for malformed/Unicode-digit values; deterministic 413 for absurd digit strings); never 500. Previous worker had partially implemented this; tests added.
2. Unpaired surrogates rejected document-wide with machine-readable code `document-string-unpaired-surrogate` (values and member names, any depth), aligned across SDK validation, MP-02 fixture harness, negative fixtures (3 new), expectations, and contract documentation. Control characters and noncharacters remain valid in payload data strings. Properly-paired escapes (legitimate astral characters) remain valid.
3. New crash found during adversarial verification and fixed: error documents echoing attacker-controlled surrogate input crashed `write_json` (connection drop); now ASCII-escaped fallback only when UTF-8 encoding fails.
4. README failure table corrected: 400 vs 411 split for `content-length-invalid`.

## Evidence claimed

- 200 offline tests OK (was 177); no-network offline evidence PASS.
- Fixture harness: valid 5/5, invalid 41/41.
- Integration evidence harness: all 25 checks true, including events-topic-unchanged and negative matrix.
- `ai-factory.events.v1` still exactly 1 message; deadletter 0.

## Residual notes

- Programmatically constructed high+low adjacent surrogate pair in a Python string is treated as a valid astral pair; JSON-parsed input can never contain it.
- `subject` with unpaired surrogate yields both `subject-invalid-characters` and `document-string-unpaired-surrogate` (two distinct rules violated); expectation matching is subset-based.

## Next step

Independent re-audit before any commit of MP-05 implementation.
