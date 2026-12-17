---
type: decision
created_at: 2026-12-17T17:08:51Z
author: shaper
tags: [mp01, redpanda, kafka]
related: []
supersedes: null
---

# MP-01 default broker URL is configurable

## Context

The Redpanda container advertises its external Kafka listener as `lenovo.local:9092`. Both `lenovo.local:9092` and `localhost:9092` accepted TCP connections during inspection, but Kafka clients can be affected by advertised broker metadata.

## Entry

MP-01 will use `lenovo.local:9092` as the default bootstrap broker URL and must allow the URL to be overridden through configuration.

## Implications

The factory does not hard-code a dependency on the current machine without an override path. Exact environment variable names and configuration mechanics are builder implementation details.

## Evidence

User selected the `lenovo.local` recommendation.
