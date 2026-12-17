---
type: decision
created_at: 2026-12-17T16:56:17Z
author: shaper
tags: [mp01, redpanda, kafka, broker]
related: []
supersedes: null
---

# Redpanda existing broker selected for v1 laboratory

## Context

While shaping MP-01, the local environment already had a running Redpanda broker and Redpanda Console. The user decided not to create a separate Apache Kafka broker for the first laboratory.

## Entry

V1 may use the existing Redpanda broker as its Kafka-compatible event backbone. Redpanda is accepted for this phase even though it is not Apache Kafka. The factory configuration must still allow configuring a different broker URL for production or future environments.

## Implications

MP-01 should validate Kafka-compatible behavior against Redpanda rather than spend scope provisioning Apache Kafka. Port collisions and dependence on the existing container must be handled explicitly.

## Evidence

User explicitly chose to use the existing Redpanda and accepted Redpanda after being told it is Kafka-compatible but not Apache Kafka.
