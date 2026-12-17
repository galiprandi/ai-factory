---
type: evidence
created_at: 2026-12-17T23:41:49Z
author: shaper
tags: [mp02, audit, events, cloudevents]
related: [20261217-231806Z-evidence-mp02-builder-completion-report.md]
supersedes: null
---

# MP-02 audit rejected leap-second validation failure

## Context

The independent Auditor inspected the MP-02 implementation against the approved pitch. Most criteria passed, but the Auditor reproduced one clear violation.

## Entry

Audit verdict was `REJECT` solely because the implementation rejected an otherwise valid RFC3339 leap-second timestamp: `2016-12-31T23:59:60Z`. The approved pitch requires RFC3339 UTC canonically ending in `Z`, and RFC3339 includes leap-second representations.

The Auditor classified this as a clear violation inside the approved pitch. Under post-pitch custody, the Builder must correct it and the result must return to audit; no reshape or renewed user approval is required.

## Implications

The implementation must not narrow RFC3339 by rejecting valid leap-second timestamps. Correction should include regression evidence.

## Evidence

Independent Auditor report for agent `de7ac558`, including copied-tree reproduction of `time-malformed` for `2016-12-31T23:59:60Z`.
