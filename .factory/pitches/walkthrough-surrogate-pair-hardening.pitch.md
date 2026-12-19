# Micro-pitch: programmatic surrogate-pair serialization hardening

## Objective

Harden `ai_factory_events` serialization so that a programmatically constructed Python string containing an adjacent high+low surrogate pair does not crash `serialize_event` with an unhandled `UnicodeEncodeError`.

## Context

MP-05 audit residual risk: JSON-parsed input can never contain such pairs (Python's json decoder merges properly-paired escapes into single astral scalars), but a Python caller hand-constructing strings can. Validation currently accepts the adjacent pair as a legitimate astral encoding, yet UTF-8 encoding rejects lone surrogate code points at serialization time — an inconsistent fail-late path.

## Scope

- Decide and implement one coherent behavior: either validation rejects programmatically-constructed adjacent surrogate pairs too (fail early, machine-readable code), or serialization handles them deterministically. Shaper recommendation: validation rejects — a Python str containing surrogate code points is not valid Unicode scalar data regardless of adjacency, and the astral interpretation is meaningless at the API boundary.
- Tests proving the chosen behavior for envelope and payload positions.
- No change to JSON-parsed input behavior: properly-paired escapes in JSON documents remain valid astral characters.

## No-gos

- No change to the document-wide surrogate rejection rules for parsed input.
- No new dependencies.

## Done evidence

- Offline tests demonstrate the chosen behavior; full suite green; harness corpus unchanged in outcomes.
