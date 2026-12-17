---
type: decision
created_at: 2026-12-17T15:40:11Z
author: shaper
tags: [sdk, cli, api, mcp]
related: []
supersedes: null
---

# Ingestion and event tooling layers

## Context

The user wanted reusable layers for CLI, API and future dashboard, while also allowing humans to act as manual actors without leaving the bus.

## Entry

The correct layering is a reusable event SDK/core first. CLI and API are interfaces over that SDK. A future dashboard consumes the API.

The initial pitch ingestion bridge is CLI plus API: the CLI submits an approved pitch to the ingestion API, which validates schema and identity before publishing `pitch.approved` to Kafka.

A future MCP layer over the SDK is desirable, but it must expose constrained capabilities such as validated publication, reading, state query and human-intervention requests. It must not expose arbitrary mutation of historical events.

## Implications

Manual actors can participate traceably through the CLI before automated actors exist. Tooling becomes reusable rather than disposable glue.

## Evidence

User clarified SDK-first layering and approved CLI plus API ingestion.
