---
type: decision
created_at: 2026-12-18T13:25:16Z
author: shaper
tags: [mp03, audit, cloudevents, validation]
related: []
supersedes: null
---

# Clarification: CloudEvents String character rules apply to subject and all String-typed context attributes

## Context

MP-02 documentation states the strict Unicode character rules only for unknown extension attributes, while its `subject` rule says only non-empty. The official CloudEvents v1.0.2 specification types `subject` as `String`, and the `String` type disallows control characters U+0000-U+001F and U+007F-U+009F, Unicode noncharacters, and unpaired surrogates. Most other core attributes are already pattern-constrained (UUIDs, URN prefixes, timestamps), which implicitly excludes those characters; `subject` is the realistic hole.

## Entry

Binding Shaper clarification: every CloudEvents String-typed context attribute in a factory event, including `subject` when present, must conform to the CloudEvents `String` type character rules. This applies equally in the MP-02 fixture harness/documentation and the MP-03 SDK. It is a clarification within the approved pitches, not a scope change: both pitches already require CloudEvents conformance and strict validation, and the spec is explicit. Same precedent as the MP-02 duplicate-key clarification.

## Implications

The Builder corrects both validation surfaces (fixture harness and SDK), aligns contract documentation, and adds negative fixtures. Because the strictened rule can only reject inputs that were never valid CloudEvents, and no real events exist in the bus, this does not mutate any published contract semantics.

Secondary corrections included in the same correction round because they fall inside approved pitch behavior 4 (structured errors, never silent/unstructured failure) and evidence truthfulness:

- non-string keys in a Python dict passed to SDK validation must produce coded validation failure rather than a raw `TypeError` crash;
- the integration report `noNewTopicsCreated` field must be measured, not hardcoded.

Out of correction scope, recorded as residual risks: deep-recursion hardening, weaker alternate-root consistency checks in `Contract.load`, malformed-input code naming differences, and the future need for a validation-code registry.

## Evidence

CloudEvents v1.0.2 spec type system verified directly; audit report for agent `577e419f`.
