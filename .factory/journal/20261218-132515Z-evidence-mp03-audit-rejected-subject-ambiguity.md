---
type: evidence
created_at: 2026-12-18T13:25:15Z
author: shaper
tags: [mp03, audit, cloudevents, validation]
related: []
supersedes: null
---

# MP-03 audit rejected: subject string-rules ambiguity

## Context

The independent Auditor verified nearly all MP-03 evidence but rejected acceptance because of a contract-level ambiguity: the SDK and MP-02 harness accept `subject` values containing escaped unpaired surrogates or control characters, yet CloudEvents types `subject` as `String`, and the CloudEvents `String` type disallows control characters, Unicode noncharacters, and unpaired surrogates. A validation-passing event with an unpaired surrogate in `subject` cannot even be UTF-8 serialized by the SDK, producing a raw `UnicodeEncodeError` instead of a structured outcome.

## Entry

Audit verdict for MP-03: `REJECT`. Classification: ambiguity in the approved contract/pitch requiring Shaper clarification, not a Builder violation, because the Builder faithfully matched the executable MP-02 harness, whose documentation applies strict character rules only to unknown extension attributes.

The Auditor also confirmed extensive passing evidence: 102-test offline suite, MP-02 harness 4/4 + 29/29, byte-exact smoke round-trip with exact key/header/value, unchanged events/deadletter watermarks, validation-before-publish, explicit producer posture, networkless offline runs, and no-go conformance. All ten flagged Builder interpretations were judged within freedom.

## Implications

Under post-pitch custody, the Shaper must clarify the ambiguity. If the clarification is supported by the approved pitch, the Builder corrects and the result returns to audit without reshape.

## Evidence

Independent audit report for agent `577e419f`; official CloudEvents v1.0.2 specification type system and `subject` attribute definition.
