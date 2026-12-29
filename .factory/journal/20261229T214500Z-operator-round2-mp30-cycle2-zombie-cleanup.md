# Operator round 2: MP-30 correction cycle converging, intervention surface truthful

## MP-30 cycle 2 — the correction loop works as designed, fast

Correction cycle 1 fixed exactly the diagnosed defect (case-insensitive absence detection, 9 regression tests) plus the audit-B image scan, and the builder self-found additional rerun-readiness defects. The work survived in the job workdir git despite never being pushed — recovered by cloning the workdir.

Harness cycle-2 rerun on host: **done criterion 1 passes** — container created/started, causal fact ordering verified, supervision restart behavior correct. Remaining blocker root-caused and reproduced in isolation: kafka advertised-listener problem — broker advertises lenovo.local:9092, mDNS-only, unresolvable inside containers (verified with gethostbyname inside the reactor image). Reactor crash-loops; harness kill phase hits a restart window. Resolution published with guidance: extra_hosts as contractual config (asset contract), lenovo.local:host-gateway for this environment. Builder correction commits + cycle-2 evidence pushed to PR branch (HEAD db19b1f).

## Intervention surface now truthful

Bus scan: 36 requested, 30 resolved, 6 unresolved — of which 5 were zombies (4 stress-era retry-exhaustion 2026-12-26, 1 impeccable-saga contradiction 2026-12-27) and 1 was the actionable MP-30 escalation. All 5 zombies resolved as abandoned with documented staleness. The intervention surface now reflects reality: zero stale items, everything pending is actionable.

## MP-35 shaped and registered

Reconciliation truthfulness pitch (zombie redispatch root cause family) registered in the reactor queue behind MP-32/33/34. Evidence inventory inside the pitch covers the four production instances.

## Operating doctrine note

The correction-loop + host-harness pattern is converging MP-30 in ~30min cycles. The operator role in this loop is mechanical (rerun harness, commit evidence, resolve with precise diagnosis). This is exactly the human-in-the-loop the design intends for environment-bound evidence.
