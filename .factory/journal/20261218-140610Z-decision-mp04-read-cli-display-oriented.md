---
type: decision
created_at: 2026-12-18T14:06:10Z
author: shaper
tags: [mp04, cli, events]
related: []
supersedes: null
---

# MP-04 read capability is CLI display-oriented, not an SDK consume API

## Context

Round 2 asked whether bus reading should become a reusable SDK consumption capability or CLI-local tooling. A reusable validated deserialization API is architecturally necessary for future automated actors, but building it now would significantly expand MP-04 before any consumer-facing use case is shaped.

## Entry

MP-04 read capability is CLI display-oriented: the CLI reads raw messages, decodes the JSON document, and prints envelope plus data with validation status annotated. No reusable SDK consume/deserialize/subscribe API is created. Malformed or invalid messages are displayed with their failure annotation rather than crashing the inspection path.

## Implications

The future actor-facing consumption pitch must still shape validated deserialization, duplicate detection at ingestion boundaries, offset semantics, and error taxonomy as its own scope. The MP-04 CLI read path is inspection tooling and may be superseded later without contract impact.

## Evidence

User answer in MP-04 interrogation round 2.
