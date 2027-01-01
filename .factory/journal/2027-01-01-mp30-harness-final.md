# 2027-01-01 — MP-30 final harness: 7/8 phases pass, one product bug left

## Harness run 01:05Z (evidence: .factory/evidence/mp30/mp30-provisioner-harness-20270101-010556Z.json)

Against complete main (provisioner + extra_hosts + packaging fix):

PASS: preflight, bus preconditioning, provisioner startup validation, declaration
accepted, container created+started with managed labels, causal ordering
(acceptance causation + correlation rooted in declaration), external docker kill
detected, BOUNDED RESTART VERIFIED (restart_attempt 1 — the crown jewel of MP-30).

FAIL: retraction phase — after declaration retraction, timeout waiting for
instance_removed. Bus evidence: retraction processed (desired drops to 0) but
every scan reports actions: 0 — cleanup never attempts removal. Registered as
factory micro-pitch "Provisioner retraction-removal fix" with the evidence path
and investigation pointers. This is the LAST known defect between here and
MP-30 closure.

## Significance

The harness failure is now a narrow product bug, not infrastructure, not DNS,
not packaging, not operability. Every layer peeled this week held: the onion is
down to its core. When the retraction fix merges, the harness re-run is the
final MP-30 evidence artifact.
