---
type: correction
created_at: 2026-12-17T17:39:33Z
author: shaper
tags: [mp01, redpanda, kafka, approval]
related: [20261217-170851Z-decision-mp01-broker-configuration.md]
supersedes: 20261217-170851Z-decision-mp01-broker-configuration.md
---

# MP-01 broker URL must have no default

## Context

The MP-01 pitch originally proposed `lenovo.local:9092` as the default bootstrap broker URL because the existing Redpanda container advertises that address. During final pitch alignment, the user rejected a machine-specific default.

## Entry

MP-01 must not provide a default broker bootstrap URL. Every environment must explicitly configure the bootstrap URL. For the current local laboratory, the expected configured value is `lenovo.local:9092`, but that value must be configuration rather than an application default.

## Implications

This correction supersedes the default-URL portion of the earlier MP-01 broker configuration decision. The URL remains overridable because it is always explicit configuration. Failure when configuration is missing must be clear.

## Evidence

User selected `Sin default` in final MP-01 alignment while approving the BET recommendation.
