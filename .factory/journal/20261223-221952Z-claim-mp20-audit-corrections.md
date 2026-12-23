# MP-20 audit corrections — Builder implementation claim

**This is an implementation claim, not acceptance evidence. Independent re-audit is required.**

Correction round for the REJECT in `20261223-221338Z-audit-mp20-factory-economics.md`. Narrow scope: exactly the three adjudicated findings, nothing more.

## Finding 1 — unsupported correction-overhead claim (corrected as: unmeasured)

Chosen option: **remove the quantitative claim, state the gap as unmeasured** — the honest treatment, since MP-15-era correction fixtures predate/outside usage capture and no measured chain has correction cycles.

- `ECONOMICS.md:74` rewritten. The "roughly doubling" sentence is gone. The paragraph now states: correction cost is exactly zero for the sustained cohort; four deliberate fixture chains each show one correction cycle in the derivation tables (re-derivable: `b88376a0`, `8d187682`, `059b7a1f`, `66903468` in `economics-analysis.json`); **none of those chains has usage captured in the committed extract**, so the evidence contains no measured correction-cycle consumption at all; the structural expectation that corrections are expensive is explicitly labeled "a hypothesis without data."

Verification performed: `usage.measured_chain_count = 9` in the committed analysis; none of the four correction-cycle chain roots appears in `usage.chains`; all measured chains have zero correction cycles. This matches the audit's own observations.

## Finding 2 — usage-completeness framing (corrected as: bounded + limitation disclosed)

Chosen option: **bound the statement explicitly to the extract** (extract not expanded — operator-local source trees are gitignored custody, and expanding the selection would have altered the audited sustained-cohort derivation tables) **plus committed coverage-scan evidence** for the wider universe.

- New script `scripts/economics/scan_usage_coverage.py`: scans all locally retained job-record roots (mp14/mp15/mp1617 evidence trees + mp18/mp19/mp20 dispatcher-state job logs), deduplicates by full job id across copies, and emits coverage facts only (identity, outcome, exit code, per-copy source SHA-256, usage presence) — no behavioral content.
- New committed artifact `.factory/evidence/mp20/raw/acp-usage-coverage-scan.json`. Scan output reproduces the audit's independent numbers exactly: **71 unique ACP job records, 70 with recoverable prompt usage, 1 without**. The one without is `2f9af003-6bb9-4589-905e-561d64ccbed5-attempt-2-ab18dbb1` — outcome `exit-error`, exit code 137, 175 protocol exchanges, 8 partial usage-update notifications, no final `PromptResponse.usage`.
- `ECONOMICS.md:46` rewritten: "27/27" is now explicitly extract-bounded ("27/27 ACP jobs in the extract, which spans the mp15–mp20 job-log eras"); the words "across all eras" as a universe claim are gone; the extract-is-a-selection disclosure and the 71/70/1 scan numbers are stated inline.
- `ECONOMICS.md` *What this evidence does not show* (line 96) rewritten: the "in this window that did not occur" sentence is gone. The bullet now discloses the no-final-usage failure mode as a coverage limitation with direct economic meaning — jobs that die before their final response have unmeasured or partially measured consumption — and explicitly connects it to the SIGKILL retry-waste finding: in exp04 the kills landed after session completion so usage survived, but mid-session kills are invisible to protocol-level capture.
- Reproduce-every-number section extended with item 2a pointing at the coverage scan artifact and its regenerating script.

## Finding 3 — denominator mismatch (corrected)

- `ECONOMICS.md:85` rewritten: "all 23 chains in the committed bus window — 12 escalation events occurred, concentrated in 8 chains." Both numbers re-derive from committed evidence: `human_cost.total_interventions = 12`, `human_cost.chains_with_interventions = 8`, `len(chains) = 23` in `economics-analysis.json` (independently re-verified during correction).

## Pipeline reproducibility and validation

- Re-ran `analyze_factory_economics.py` end-to-end against the committed raw inputs: `economics-derived-tables.md` regenerated **byte-identical**; `economics-analysis.json` identical except `generated_at` timestamp. Analysis inputs were not changed, so sustained-cohort numbers are untouched.
- `./validate.sh` green: 457 tests, OK; NO-NETWORK OFFLINE EVIDENCE: PASS.
- The coverage scan is deterministic in content except its `scanned_at` timestamp; regenerating it requires the operator-local trees, same custody model as the original extraction — disclosed in the artifact itself.

## Out of scope (not done)

- The usage extract itself was not expanded; the 27-job selection is unchanged.
- No attempt to measure correction-cycle consumption retroactively — that would require new evidence capture or stronger attribution evidence, i.e., a future pitch.
- No changes to actors, event contracts, or runtime instrumentation.

## Commits

- `a780c05` MP-20 audit corrections: coverage scan evidence, bounded usage-completeness framing, correction overhead marked unmeasured, escalation denominator fixed
