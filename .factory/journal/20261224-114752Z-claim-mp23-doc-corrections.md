# CLAIM: MP-23 post-audit corrections — implementation claim, not acceptance evidence

Builder corrections for the non-blocking mandatory findings of audit
`20261224-113853Z-audit-mp23-behavioral-visibility.md` (verdict PASS). Exactly the four
mandated items, nothing more. These are implementation claims; per the audit's
non-blocking status the corrections fold into the closure record without full re-audit.

## F1 — factual error in prose (corrected)

SHADOW-EXPERIMENT.md and SCHEMA.md claimed `tool_target_detail_observed: false` "for both
harnesses" (pi-acp and opencode). The corpus itself recorded the flag `true` for opencode.
Both files now state precisely:

- pi-acp emits no `rawInput` at all — presence and detail flags both false.
- opencode emits **hollow** `rawInput` — empty dicts for read/edit/search, `{"cwd": …}`
  alone for execute calls — so loose presence is true but no usable target detail exists.
- The substantive mechanism (neither harness emits usable tool-call targets) was already
  correct and is unchanged.

## F2 — coverage metric tightened (schema v2, corpus regenerated)

`tool_target_detail_observed` previously measured rawInput non-emptiness; opencode's
cwd-only payloads counted as "target detail". Tightened in
`ai_factory_runtime/behavior.py` (schema version bumped 1 → 2):

- `tool_target_detail_observed` now requires a non-empty string in a target-bearing key
  (`command`/`cmd`/`path`/`file_path`/`filePath`/`uri`, plus the agy dialect's capitalized
  `CommandLine`/`Path`/`Target` — the coverage question is what the harness emits).
- Companion field `tool_rawinput_presence_observed` preserves the loose presence signal.

Resulting per-harness coverage unions: pi_acp presence false / detail false; opencode
presence true / detail false (hollow correctly distinguished); agy true / true; devin
true / true for all substantive jobs.

**Discovered and documented, not silently fixed:** agy emits substantive target detail but
under capitalized keys the `_tool_target` extractor does not read, so agy repetition
signatures and target excerpts are under-populated in this corpus for pipeline reasons.
This is an extraction limitation, distinct from harness coverage; it is now disclosed in
SCHEMA.md and the SHADOW-EXPERIMENT.md prose corrected accordingly (the audit's own
parenthetical — "devin and agy expose rawInput, so their signatures are meaningful" — is
accurate about emission but not about this pipeline's extraction). Reading capitalized
keys is a future dialect-normalization correction, out of scope here.

**Regeneration impact — measured:**

- `behavioral-facts.jsonl` — regenerated (schema version, new companion field, tightened
  flags, DQ1 field trace).
- `distillation-manifest.json` — regenerated (harness coverage unions, facts hash).
- `behavioral-chains.json` — byte-identical to pre-correction (no chain field depends on
  coverage flags).
- `behavioral-surface.md` — byte-identical (surface renders counts only).
- `shadow-experiment.json` — byte-identical (no shadow signal consumes coverage flags);
  no shadow computation or verdict altered, matching the audit's expectation.

Determinism re-verified: double-run of `scripts/distill_behavior.py` byte-identical, and
output byte-identical to the committed corpus.

## plan_entry_count — traced, kept

Kept and traced to DQ1 in both `DECISION_QUESTIONS` (machine copy, embedded in every fact)
and SCHEMA.md: plan updates are the actor's structured re-planning activity — a progression
signal for the loop/stall question (looping actors stop re-planning; heavy re-planning with
little tool output is itself a stall shape).

## Era count nit — corrected

SHADOW-EXPERIMENT.md said 24 of 36 chains pre-merger-era; the auditor measured 23.
Independent recount: chains composed entirely of mp1213/mp14/mp15/mp1617 job records =
8 (mp1617) + 7 (mp15) + 6 (mp1213) + 1 (mp14) + 1 (mp14+mp15) = **23**. The auditor is
right; the report is corrected to 23 with the precise composition basis. (mp1617-era chains
precede the merger's end-to-end operation in mp18, so the confounding argument stands.)

## Regression

`./validate.sh`: 485 tests OK, no-network offline suite PASS.
