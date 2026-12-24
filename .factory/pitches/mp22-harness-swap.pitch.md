# Pitch: MP-22 — harness swap: the agnosticism thesis, evidenced

## 1. Validated final objective

The factory's harness-agnostic claim moves from design assertion to demonstrated fact: real chains run with three alternative ACP harnesses (opencode, agy, pi-acp) as builder, each producing honest lifecycle outcomes and correct consumption reporting — with zero machinery modification beyond actor catalog entries and images. Devin remains the operational default afterward.

## 2. Problem and evidence

Every architectural claim of the factory is evidence-backed except one: harness agnosticism. All chains to date ran devin. The ACP exploration (journalized MP-20 shaping) proved usage reporting across harnesses in isolation, but never inside the lifecycle. The user-validated strategy: validation exercise, not migration — devin's swe-2-1-* models have no quota limits, alternatives cost real provider money, so proof must be minimal and precise. Terminal validation done: opencode (deepseek), agy, pi all respond; pi-acp adapter exists on npm, needs installation.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **Harness images + catalog entries**: opencode, agy, pi-acp packaged as actor images following the devin builder pattern — ACP spawn, auth injected at runtime never in image, mediated tools pipe where applicable. Catalog entries parallel to builder.devin.v1.
2. **One validation chain per harness**: a small real sudoku or factory improvement per harness, builder role swapped, audit/merge remain devin. Each chain reaching honest terminal state: merged, or honestly reported failure with diagnosis. The chains test whether non-devin harnesses can actually build software inside the lifecycle — prompt-mode quirks, MCP mediation compat, git delivery wrapper cooperation all included.
3. **Consumption reporting verification**: per harness, the ACP usage capture (MP-20/21 machinery) produces correct accounting — including opencode's native cost field (the only harness that populates it). Coverage variance documented per harness, consistent with the no-fallback principle.
4. **The agnosticism account**: honest report — what worked out of the box (evidence FOR the thesis), what needed adaptation (evidence ABOUT the thesis: how standard is the standard really), what failed. If harnesses need harness-specific accommodation in the runtime, that is a thesis-denting finding and must be reported as such.
5. **Cost honesty**: provider spend per validation chain documented — this is real money, deliberately small.
6. Regression: tests green, economics pipeline byte-identical, devin chains still work unchanged afterward.

## 4. High-level conceptual solution

The actor catalog already abstracts harness identity; the runtime already speaks generic ACP. The thesis says: new image + catalog entry = working actor. MP-22 tests exactly that sentence against reality.

## 5. Included scope

- Three harness images/catalog entries; three validation chains; consumption verification; the agnosticism account.
- pi-acp adapter installation/setup as needed.

## 6. No-gos

- No harness-specific hacks in the runtime core — if a harness needs accommodation, generic mechanisms only (config/catalog surface); anything harness-specific in core machinery is a reported thesis dent.
- No migration: devin stays default; no change to existing catalog entries.
- No big spends: validation chains minimal; if a harness burns abnormal cost, stop and report rather than feeding it.
- No forced success: a harness that cannot build inside the lifecycle is a finding, not a failure of the MP — fabricating or over-helping success is a rejection trigger.
- No sharing of credentials across harness boundaries; keys injected per-harness at runtime only.

## 7. Critical constraints

- The provider keys for opencode/agy/pi enter containers exactly like devin's auth: runtime-injected, never in images/logs/repo, consumption-only blast radius.
- Validation chains must be real work — no toy prompts that dodge the actual question (can it build software in the lifecycle).
- Each harness's quirks documented as data, not smoothed over.

## 8. Builder freedoms

- Image construction details; which improvements the chains target; chain sizing.
- Order of harness validation; pi-acp setup mechanics.
- Whether validation chains target sudoku or factory repo.

## 9. Rabbit holes and unknowns

- Non-devin harnesses may handle the MCP mediation pipe differently (request_human_help compat) — real unknown.
- agy/pi auth inside containers may be more complex than terminal auth (key formats, token refresh).
- ACP dialect differences: prompt response shapes, session update dialects, permission handling — the "standard" may have per-harness accents.
- deepseek model capability for real construction work is uncertain — cheap models may fail at builder tasks; failure is data but distinguishing harness-transport failure from model-capability failure requires care.

## 10. Rejection criteria

Audit rejects if: any harness-specific hack lands in runtime core without being reported as a thesis dent; consumption accounting is missing or wrong for any validation chain; validation chains are toy work; failures are hidden or over-helped; devin operation regresses; credential handling violates the boundary.
