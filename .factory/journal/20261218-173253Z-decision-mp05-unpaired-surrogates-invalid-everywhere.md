---
type: decision
created_at: 2026-12-18T17:32:53Z
author: shaper
tags: [mp05, audit, validation, cloudevents]
related: []
supersedes: null
---

# Clarification: unpaired surrogate code points are invalid anywhere in the event document

## Context

MP-05 audit found that payload strings containing escaped unpaired surrogates pass validation but cannot be UTF-8 serialized, producing crashes. The MP-02/MP-03 contract work already established CloudEvents String rules for context attributes; payload string content was never explicitly addressed. Control characters and noncharacters are legitimate in payload text (newlines in markdown, arbitrary Unicode), so the clarification must be narrow.

## Entry

Binding Shaper clarification: unpaired surrogate code points (U+D800-U+DFFF not properly paired) are invalid anywhere in a factory event document, including payload strings at any depth. Rationale: they cannot be faithfully serialized as UTF-8, they make validation-passing events unpublishable, and accepting them makes validation evidence untrustworthy — the same integrity logic as the duplicate-key and subject-string clarifications. This is a clarification within the approved pitches, not a scope change.

Control characters and Unicode noncharacters remain valid in payload strings — this clarification covers only surrogate code points, which are not Unicode scalar values and cannot be encoded.

## Implications

SDK validation gains surrogate rejection across the full document surface; the MP-02 fixture harness stays aligned; negative fixtures prove it. The MP-05 API then correctly classifies such input as 422 validation failure instead of 500.

## Evidence

MP-05 audit report for agent `ff8ecd50`; same precedent as `20261218-132516Z-decision-mp03-cloudevents-string-rules-all-string-attributes.md` and the MP-02 duplicate-key clarification.
