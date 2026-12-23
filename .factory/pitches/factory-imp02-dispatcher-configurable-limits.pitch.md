---
target_repository: galiprandi/ai-factory
base_branch: main
---

# Factory improvement 02 — builder/auditor memory limit review

## Goal

Address the journalized resource-pressure observation (audit jobs killed with exit -9, 2g possibly tight for auditors running node harnesses) with a bounded, documented adjustment.

## Requirements

1. Review actual memory usage evidence in job logs and adjust the auditor container memory limit in the actor catalog with documented justification.
2. If evidence shows the builder also needs adjustment, adjust it the same way; if not, say so in the commit or docs.
3. Tests stay green; catalog documentation updated.
4. Changes must be minimal and evidence-driven — no speculative inflation.

## Out of scope

- No runtime machinery changes, no limit enforcement mechanism changes, no other resource dimensions.
