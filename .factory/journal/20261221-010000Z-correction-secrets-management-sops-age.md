---
type: correction
created_at: 2026-12-21T01:00:00Z
author: shaper
tags: [secrets, security, infrastructure]
related: [20261220-113000Z-decision-git-trust-boundary-architecture.md]
supersedes: null
---

# Correction: secrets management is sops+age, not ~/.config/devin/secrets/

## Context

The trust-boundary decision referenced `~/.config/devin/secrets/` per the then-active global rule. The user rejected that location: it mixes secrets with tool configuration, is obscure to audit, and plaintext-at-rest regardless. The global rule has been eliminated and replaced.

## Entry

1. Secrets management is sops+age: encrypted at rest in `~/secrets/`, single age master key at `~/.config/sops/age/keys.txt`. Operational details live in the `secrets-management` skill (`~/.agents/skills/`).
2. The factory's future GitHub PAT (MP-11) will be stored encrypted under this scheme, never plaintext.
3. Scope correction recorded: non-factory secrets are each project's own concern — migration of legacy plaintext secrets is a coordinated per-project decision, never done wholesale. The factory currently uses no secrets.

## Implications

MP-11 shaping must specify encrypted-secret handling for the GitHub PAT consistent with the skill.
