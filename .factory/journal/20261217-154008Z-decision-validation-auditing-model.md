---
type: decision
created_at: 2026-12-17T15:40:08Z
author: shaper
tags: [auditor, validation, testing]
related: []
supersedes: null
---

# Semantic audit is separate from deterministic quality validation

## Context

The Auditor role could have been interpreted as a general code-quality or security reviewer. The user clarified a narrower responsibility.

## Entry

The semantic Auditor validates whether the implementation satisfies business intent, acceptance criteria, scope and pitch constraints. It does not validate code quality, test quality or security.

Tests, security, static analysis and quality gates belong to deterministic actors or CI/CD-style tooling.

After `implementation.completed`, deterministic validators and the semantic Auditor conceptually run in parallel.

Test-writing strategies such as a TDD test writer, post-build test writer or builder-authored tests are deferred to later catalog expansion experiments.

## Implications

Acceptance validation and quality validation must emit separate evidence. The Merger needs both kinds of signals when required.

## Evidence

Explicit user clarification of Auditor responsibility and later approval of parallel fan-out.
