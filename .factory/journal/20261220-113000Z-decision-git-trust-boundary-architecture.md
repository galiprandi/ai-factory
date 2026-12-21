---
type: decision
created_at: 2026-12-20T11:30:00Z
author: shaper
tags: [security, github, mp11, mp14, trust-boundary]
related: [20261217-154012Z-decision-source-control-merge-policy.md]
supersedes: null
---

# Git trust boundary: credentials never enter the agent container

## Context

Before MP-14 the user raised the central security question: how agents access GitHub and deliver work, given that agent execution is untrusted by design (prompt injection surface in prompts and in everything the agent reads).

## Entry

Approved by the user — the trust boundary architecture:

1. **Approach B confirmed**: git transport stays outside the trust boundary. The factory (deterministic host process) clones the repo into an ephemeral workdir using factory credentials; the container mounts the workdir with NO git credentials; the agent writes code and commits locally; after the job dies, the factory inspects the diff deterministically and only then pushes branch + opens PR. An agent can never exfiltrate what it never sees — prompt injection blast radius collapses to code quality, which is what validators/Auditor/CI exist for.
2. **MP-11 (GitHub adapter) comes first**, shaped as a small deterministic credentialed service; MP-14 consumes it. The adapter is NOT an actor — it is the factory's credentialed deterministic git component.
3. **Factory credential for the lab**: fine-grained PAT scoped to the target repo (contents rw + pull-requests rw), stored in `~/.config/devin/secrets/` per user convention. Evolution path documented: GitHub App installation tokens.
4. **Actor git identity**: the runtime configures workdir git user.name/user.email from the actor's catalog identity before the agent starts. The adapter deterministically verifies commit authorship matches the expected actor — unexpected authorship blocks the push.
5. **First experiment target**: a toy repository, NOT the factory itself (delegated decision, Shaper criterion). Rationale: first real-agent contact will produce garbage, retries, test branches — that history must not pollute the serious repo. Self-experimentation on the factory remains validated for later. Prerequisite noted: user creates the toy repo or authorizes its creation during MP-11/MP-14 execution.
6. **Deterministic diff policy** validated as a concept: before push, mechanical checks — e.g. diff must not touch `.github/workflows/` (supply-chain vector), no secrets in diff, no out-of-scope paths.

## Implications

MP-11 shaping starts next. The actor trust model is settled: actors are credential-free code producers; verification chain (deterministic validators + semantic Auditor) carries the trust.
