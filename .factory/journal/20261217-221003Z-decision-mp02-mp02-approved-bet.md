---
type: decision
created_at: 2026-12-17T22:10:03Z
author: shaper
tags: [mp02, events, cloudevents, approval]
related: []
supersedes: null
---

# MP-02 approved as a bet with open envelope amendment

## Context

The Shaper presented the MP-02 full pitch with a BET recommendation and final alignment questions covering strictness, fixture-only payload scope, canonical UTC/content-type details, and approval.

## Entry

The user explicitly approved MP-02 as a BET with the amendment that unknown CloudEvents envelope extensions are allowed while payload validation remains strict. The user confirmed fixture-only payload scope, approved canonical UTC `Z`, approved the future Kafka structured content-type requirement, and authorized continuation through Builder and Auditor flow.

## Implications

MP-02 may be handed to a Builder only in its amended form. Any implementation that rejects valid unknown CloudEvents envelope extensions violates the approved pitch; any implementation that permits unknown payload fields also violates it.

## Evidence

User selected `Apruebo BET` after selecting `Aflojar envelope`, `Confirmo fixtures`, and `Aprobar ambos` in final MP-02 alignment.
