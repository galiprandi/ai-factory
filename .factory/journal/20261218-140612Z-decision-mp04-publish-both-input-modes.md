---
type: decision
created_at: 2026-12-18T14:06:12Z
author: shaper
tags: [mp04, cli, events]
related: []
supersedes: null
---

# MP-04 publish supports construct-from-parts and complete-document modes

## Context

Manual actors cannot reasonably hand-craft conforming CloudEvents envelopes, but tests, fixtures, and replay scenarios need to publish complete pre-built documents.

## Entry

The CLI provides two publish modes: `publish` constructs an event from parts (`--type`, `--actor`, data file, causality flags, optional id/time overrides) using the SDK construction path; `publish-file` validates and publishes a complete event document. Both modes validate before publish with no bypass.

## Implications

Extension attributes are not constructable through CLI flags in MP-04; they remain expressible through `publish-file` documents. This keeps the CLI surface small without weakening the contract.

## Evidence

User answer in MP-04 interrogation round 2.
