---
type: correction
created_at: 2026-12-17T22:10:02Z
author: shaper
tags: [mp02, events, cloudevents, approval]
related: [20261217-214732Z-decision-mp02-strict-validation.md]
supersedes: 20261217-214732Z-decision-mp02-strict-validation.md
---

# MP-02 envelope allows unknown CloudEvents extensions

## Context

The MP-02 pitch initially required strict rejection of unknown top-level envelope attributes. During final alignment, the user chose to loosen the envelope while keeping payload validation strict.

## Entry

MP-02 validation must allow unknown top-level CloudEvents extension attributes when they conform to CloudEvents extension naming and type rules. Known factory/CloudEvents attributes must still be validated exactly. `data_base64` remains invalid because factory events require `data` as a JSON object. Payload schemas must still reject unknown payload fields.

## Implications

This correction supersedes the envelope-strict portion of the earlier strict-validation decision. Strict immutable versioning still applies to defined contract semantics, but independent envelope extensions may appear without automatically invalidating an event.

## Evidence

User selected `Aflojar envelope` in final MP-02 alignment while approving the BET recommendation.
