# Decision: the Merger is the last auditor — stochastic risk arbitration

User correction during MP-16/17 shaping, binding: the Merger's single function is risk arbitration over already-validated work. Given semantic validation passed and the PR is mergeable (green checks), the Merger decides whether integration happens automatically — for simple, minor, non-dangerous changes — or escalates to a human because the change is sensitive, dangerous, or touches components that could cause production problems. Design intent explicit: the human must never be the bottleneck; invoked only when necessary.

Consequences: the merger is a stochastic agent (verdict-artifact pattern like the semantic Auditor), not a deterministic conjunction engine. Preconditions stay deterministic — green audit + green checks, same commit, same causal chain, re-verified at merge time. Escalate verdicts produce exactly one terminal human_intervention.requested with risk context.
