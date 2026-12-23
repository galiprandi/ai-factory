---
target_repository: galiprandi/ai-factory
base_branch: main
---

# Factory improvement 01 — node availability in builder image

## Goal

Close the journalized builder-image gap: the builder container cannot run node-based verification, forcing agents to mirror-verify in Python.

## Requirements

1. The builder image (`actors/builder_devin/`) gains a working node.js runtime sufficient to execute `node verify.js`-style scripts.
2. The image build remains reproducible and documented; image size impact noted in commit or docs.
3. Evidence-independent verification: a documented command showing `node --version` succeeding inside the built image.
4. Repository tests stay green; README updated if image build docs change.

## Out of scope

- No auditor image changes (it already has node), no runtime machinery changes, no version pinning policy beyond what the Dockerfile needs.
