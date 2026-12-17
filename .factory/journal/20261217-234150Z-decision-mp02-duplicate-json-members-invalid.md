---
type: decision
created_at: 2026-12-17T23:41:50Z
author: shaper
tags: [mp02, audit, events, cloudevents]
related: [20261217-221002Z-correction-mp02-envelope-extensions-open.md]
supersedes: null
---

# MP-02 duplicate JSON object members are invalid

## Context

The Auditor found ambiguity in MP-02: Python's normal JSON parser silently keeps the last duplicate object member, so a fixture with duplicate keys could pass even though the raw document is ambiguous. The approved pitch did not explicitly address duplicate JSON object members.

## Entry

For MP-02 fixture validation, any duplicate JSON object member anywhere in the event document is invalid, whether the duplicate values are equal or different. This applies to envelope attributes and payload objects.

## Implications

This is a Shaper clarification within the approved pitch, not a scope change. The pitch already requires CloudEvents conformance, strict validation, and rejection of silent data loss. CloudEvents also clarifies that each context attribute may appear at most once. Allowing parser overwrite would make validation evidence untrustworthy.

## Evidence

Auditor ambiguity report for agent `de7ac558`; CloudEvents specification clarification that context attributes are singletons; Shaper integrity analysis of strict validation.
