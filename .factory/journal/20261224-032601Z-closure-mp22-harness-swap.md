# Closure: MP-22 harness swap — audit PASS

## Verdict

Independent audit PASS (`.factory/journal/20261224-032437Z-audit-mp22-harness-swap.md`). All 6 section-3 behaviors satisfied, zero rejection criteria triggered.

## What MP-22 establishes

The harness-agnosticism thesis is no longer design assertion — it is measured fact. A 4-harness matrix (devin, agy, opencode, pi-acp) built real software through the complete factory lifecycle, with three alternative harnesses merging chains as builder and zero harness-specific branches in runtime core. The one pre-existing implementation dent (hardcoded devin auth injection) was found, generalized into declarative catalog config, and honestly reported.

## Provenance verification — the strongest evidence

The auditor's core honesty check: mutually exclusive harness-native fingerprints in raw protocol streams (agy antigravity markers, opencode session ids + deepseek, pi-acp nvidia dialect) with zero devin markers in builder jobs — a devin-in-disguise could not produce this. Images physically present, timing of the pi-acp revert verified.

## Coverage variance as data (no-fallback principle in action)

- opencode: full usage + native cost field present but 0.0 USD (nonzero cost path unproven)
- agy: full tokens, no cost
- pi-acp: usage null — occupancy-only; measurement_basis honestly 'unavailable'

Harness coverage variance is exactly the finding type the user-defined measurement principle predicts.

## Follow-ups journalized

- request_human_help semantic invocation unexercised by alternative harnesses (mediation compat proven at session level).
- opencode nonzero-cost path unproven.
- No full devin-builder regression chain post-generalization (probe + audit/merger jobs + suites as evidence; documented limitation).
