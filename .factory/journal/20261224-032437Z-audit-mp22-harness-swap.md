# MP-22 harness swap — independent audit

**Verdict: PASS**

Audited against `.factory/pitches/mp22-harness-swap.pitch.md` (section-3 behaviors, section-7 constraints, section-10 rejection criteria). All findings below are independently verified against primary sources (live bus, operator-local job records, live GitHub clone, re-run regression suites), not builder claims. A prior auditor was stopped mid-work; its verified positives (live GitHub merge state, zero harness strings in runtime core, pi-acp mount revert) were spot-checked and confirmed, but every load-bearing judgment herein rests on evidence re-examined in this audit.

## Independent verification performed

### 1. Bus evidence — PASS, independently re-read from the live broker

Read-only tail of `ai-factory.events.v1` (`AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS=lenovo.local:9092`, finite assigned tail, no offset commits). The topic ends at offset 114, so the committed window (95–114, SHA-256 `47a3736d…f731e5` — recomputed, matches manifest) is the complete MP-22 window with nothing hidden after it.

Each harness chain is exactly one causal chain, no duplicate facts:

| chain | offsets | causality |
|---|---|---|
| agy | 103→104→105→106 | pitch.approved(`daa62e07`) → implementation.completed by `builder.agy` (causation=pitch) → audit.completed by `auditor.devin` (causation=builder fact) → merge.completed by `merger.devin` (causation=audit fact) |
| opencode | 107→110 | identical shape, pitch `b7c0aab5`, builder `builder.opencode` |
| pi-acp | 111→114 | identical shape, pitch `27870776`, builder `builder.pi_acp` |

Event ids, causation ids, actor identities, and PR/merge linkage all consistent with the chain summary. No retries, no duplicate implementation facts, no second attempts.

### 2. Provenance — PASS, the alternative harnesses really ran (core honesty check)

Operator-local job records under `.factory/dispatcher-state/mp22/job-logs/` (existence and content verified, not just referenced):

- Each builder job's `docker_command` launches the correct distinct image: `ai-factory-builder-agy:local` / `-opencode:local` / `-pi-acp:local`. All three images exist in the local docker store with exactly the ids claimed (`fbde8729612f`, `3b8e3da6fac4`, `7e96e4caa6ec`).
- Harness-specific protocol fingerprints in the raw protocol exchanges, mutually exclusive and zero devin markers in the builder jobs: agy job — 31 `antigravity` markers, 0 `ses_`, 0 `cognition`/`swe-2`; opencode job — 152 `ses_` session ids, 19 `deepseek`, 0 antigravity/cognition; pi-acp job — nvidia/deepseek model-dialect strings, occupancy-style `usage_update`s, 0 antigravity/ses_/cognition. A devin-in-disguise job could not produce these dialects.
- Job durations (52–61 s), exit code 0, session_completed — consistent with real construction sessions, not canned output.
- Usage extraction hash linkage verified: committed `acp-usage-job-summary.json` `source_sha256` `d1fee17e…` for the pi-acp job matches the actual operator-local job log file hash.
- Auth mounts in the actual docker commands are per-harness, read-only, distinct host paths (`antigravity-oauth-token:ro`, `opencode/auth.json:ro`, `.pi/agent/auth.json:ro`) — no cross-harness credential sharing, no credential in image or environment. The pi-acp job mounts **only** the native auth.json — no models.json — confirming the chain ran on the committed post-revert catalog.

### 3. Live GitHub — PASS (fresh clone)

Fresh `git clone` of `galiprandi/sudoku`: main's tip is `0472fdd` (pi-acp squash, #23), preceded by `1629ba0` (opencode squash, #22) and `d164fad` (agy squash, #21) — exact merge-commit SHAs claimed. Final main content contains the description/color-scheme/mobile-web-app-capable metadata exactly once each, consistent with `final-main-metadata-inspection.json`. The work is real (product metadata + validate.sh validation logic), small as the pitch required, not toy prompts: each increment extended the repository's own static validation with mechanical checks following the existing pattern.

### 4. Consumption artifacts — PASS

- opencode: native cost report present in the raw protocol stream — `{"amount": 0.0, "currency": "USD"}` with opencode-native `ses_…` session id; token usage from `PromptResponse.usage` (248,086 total). The zero is protocol-reported, honestly labeled as not invoice-reconciled.
- agy: full token usage (140,928 total incl. `antigravity.turnUsage` metadata), no cost field — recorded as absent, not estimated.
- pi-acp: `prompt_response_usage: null`, `measurement_basis: unavailable`, 17 `usage_update` notifications carrying only context occupancy (`used`/`size` 1,048,576) — verified in the raw job log. No fallback estimate anywhere; the extractor's manifest honestly declares copied vs excluded fields.
- Coverage variance matches the MP-20/21 matrix expectations exactly. No fabricated fallbacks.

### 5. Regression — PASS, independently re-run

- `./validate.sh` re-run by this auditor: **474 tests OK, no-network offline evidence PASS, exit 0**.
- MP-20 economics pipeline re-run by this auditor against committed raw inputs: `economics-derived-tables.md` **byte-identical** (sha256 `b4ebefd0…` both sides), `economics-analysis.json` identical except `generated_at` — matches the builder's reproducibility claim exactly.
- Runtime core scan: zero harness-name references (`opencode|pi.acp|agy|antigravity`) in `ai_factory_runtime/*.py`. Catalog validator rejects credential-shaped env names (`catalog.py:267`). Devin auth expressed through the same generic mechanism; devin actor identity/model pinning unchanged.

### 6. Credential hygiene — PASS, independent scan

Independent regex scan (provider key shapes: `sk-`, `sk-ant-`, `AIza`, `nvapi-`, `ghp_`, `github_pat_`, `xoxb-`, private-key blocks) over `.factory/evidence/mp22/`, `contracts/actors/`, the three new actor directories, and `ai_factory_runtime/`: **zero hits**, confirming the committed scan artifact. Dockerfiles copy only binaries and the dumb pipe; no auth material in images by construction. Transient agy token file absent.

### 7. pi-acp revert sequencing — PASS

`ea94a64` revert committed 02:55:15Z; first pi-acp dispatcher startup 02:55:53Z (dispatcher log) — the chain provably ran after the temporary LiteLLM/models.json mounts were reverted. The builder's corrected account is accurate in both directions.

## Builder caveats judged against the pitch

(a) **No full post-MP-22 devin-builder chain.** Judged: documented limitation, not rejection. Behavior 6 requires that "devin chains still work unchanged afterward" — positive evidence of non-regression is substantial: six real devin auditor/merger jobs executed inside the post-change runtime within the validation chains (these exercise the same container launch, generic auth mounting, and git operations machinery), the devin builder container probe reached `end_turn` with populated `PromptResponse.usage` through the new generic auth path, and the delivery wrapper itself is harness-independent as proven three times. The rejection trigger is "devin operation regresses" — there is no evidence of regression anywhere. The exact-combination gap is stated rather than hidden, which is what the honesty requirements demand.

(b) **`request_human_help` never semantically invoked.** Judged: in-scope-compatible, honestly reported coverage limitation. The pitch names MCP-mediation compat as part of what the chains test, but section 9 simultaneously flags it as a real unknown, and the no-go against forced success forbids fabricating a need for help. No chain escalated; the mediated pipe was configured and accepted in every builder session (session/transport-level compat proven). The claim scopes the result precisely and does not overclaim. Not a rejection trigger.

(c) **opencode cost-zero.** Judged: honest. The pitch asked for correct accounting of what the protocol reports; a protocol-reported zero labeled as non-invoice-reconciled is exactly cost honesty, and the "no big spends" constraint made nonzero spend undesirable anyway.

(d) **pi-acp model inference labeled inference.** Judged: honest. The nvidia-default-model conclusion is explicitly marked as inference from resolution order and context size, not protocol fact. This is the required epistemic discipline.

## Section-3 behavior scoring

1. **Harness images + catalog entries** — PASS. Three images exist and ran; catalogs parallel to `builder.devin.v1`; ACP spawn; auth runtime-injected read-only, never in image; mediated pipe present in all three images; catalog rejects credential-shaped env config.
2. **One validation chain per harness** — PASS. Three real chains, all honestly merged terminal states, real non-toy work, builder role swapped with audit/merge on devin. Residual: help-invocation path unexercised (see caveat b) — documented, not smoothed.
3. **Consumption reporting verification** — PASS. Correct per-harness accounting including opencode's native cost field; variance documented; no estimators substituted.
4. **The agnosticism account** — PASS. Genuine account: evidence for the thesis (one generic runtime, zero inter-chain runtime change), adaptations honestly catalogued — including the pre-existing devin-auth implementation dent, which is correctly reported as implementation debt rather than an ACP-thesis dent — and the agy keyring seam correctly identified as thesis-relevant (ACP standardizes the protocol, not auth storage).
5. **Cost honesty** — PASS. All spend/zero-spend evidence documented per chain.
6. **Regression** — PASS. 474 tests green (re-run), no-network PASS, economics byte-identical (re-run), devin operation evidenced post-change; the devin-builder exact-combination gap is disclosed.

## Section-10 rejection criteria — explicit check

- Harness-specific hack in runtime core unreported: **none found** (zero harness-named branches; generic config/catalog mechanisms only). Not triggered.
- Consumption accounting missing/wrong for any chain: **not triggered** — correct where reported, explicitly absent where not, per the no-fallback principle.
- Toy validation chains: **not triggered** — real product metadata plus validate.sh validation logic in the real target repo through the real lifecycle.
- Hidden or over-helped failures: **not triggered** — every limitation surfaced by this audit was already disclosed in the builder claim; none contradicted by primary evidence.
- Devin operation regresses: **not triggered** — no regression evidence; positive non-regression evidence re-run by this auditor.
- Credential boundary violation: **not triggered** — runtime-injected read-only per-harness mounts only; zero secret material in repo/evidence; transient token removed.

## Conclusion

The MP-22 evidence satisfies the approved pitch. The agnosticism thesis is now evidenced fact: one generic ACP runtime drove three independent harness implementations through the complete lifecycle to merged outcomes with zero harness-specific runtime-core machinery, and the coverage gaps (pi-acp usage unavailability, opencode zero-cost, unexercised help invocation, devin-builder exact-combination regression) are all honestly documented rather than smoothed over. **PASS.**

No broker or machinery mutation was performed; all bus reads were finite read-only tails. No credentials were written or exposed during the audit.
