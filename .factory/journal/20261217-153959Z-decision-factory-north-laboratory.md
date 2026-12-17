---
type: decision
created_at: 2026-12-17T15:39:59Z
author: shaper
tags: [factory, vision, north]
related: []
supersedes: null
---

# Factory north: single-tenant laboratory inside the client environment

## Context

The initial draft described an enterprise-ready factory for arbitrary client environments, while earlier framing described this factory as the first project that would later fabricate other projects.

## Entry

The factory is not a multi-tenant SaaS. It always lives inside the environment of one client. In this first implementation, the user is the client. The factory must eventually support any type of client project, including multi-repo projects.

Its immediate purpose is to be a laboratory for validating event-driven agent orchestration. The goal of v1 is not to prove every final business benefit; it is to enable end-to-end experiments.

## Implications

Enterprise concerns such as multi-tool adapters, full dashboard UX and advanced multi-client hardening should not dominate the first decomposition. The architecture must nevertheless preserve future adaptability.

## Evidence

Explicit user answers clarifying that the user is the first client and that the factory is a laboratory.
