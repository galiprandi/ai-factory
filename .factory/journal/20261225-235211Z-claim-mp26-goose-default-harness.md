# Implementation CLAIM — MP-26 goose default harness validation and conditional migration

This is an implementation claim, not acceptance evidence. The implementation follows the approved MP-26 pitch and decision journal. An independent auditor must verify it before acceptance.

## Claimed outcome

All approved migration gates passed in real validation, so the conditional operational default flip was performed:

- pinned goose-acp packaging and hash-verified image construction implemented;
- strict goose validation catalogs implemented;
- builder, auditor, merger, and intake gatekeeper all validated through the shared narrow ACP surface;
- mediated MCP invocation was proven for every role;
- gatekeeper corpus evidence was preserved honestly, including the one expectation mismatch;
- a real negative intake → causally linked re-entry → positive gatekeeper verdict → builder → auditor pass → merger lifecycle reached `merged`;
- every goose lifecycle ACP job had populated `PromptResponse.usage`; the only zero-token lifecycle row was the intentionally mechanical missing-reference negative verdict;
- final offline validation passed after the default flip;
- no goose-specific runtime-core branch was introduced;
- operational default catalog, README, ADR, regression tests, and a preserved Devin fallback catalog were updated/created as conditional migration outcomes.

## Evidence index

- Packaging: `.factory/evidence/mp26/packaging/goose-image-build.log`, `.factory/evidence/mp26/packaging/goose-image-build.exitcode`, `.factory/evidence/mp26/packaging/goose-auth-materialization.json`, `.factory/evidence/mp26/packaging/goose-auth-materialization.exitcode`
- Final preflight: `.factory/evidence/mp26/preflight/20261225-233602Z-b835536a/preflight-summary.json`
- Superseded first preflight run (memory samples absent): `.factory/evidence/mp26/preflight/20261225-233354Z-3991f87d/preflight-summary.json`
- Gatekeeper corpus: `.factory/evidence/mp26/gatekeeper-corpus/20261225-233728Z-17f3eff7/harness-results.json`
- Corpus positive-trigger exact-count scan: `.factory/evidence/mp26/gatekeeper-corpus/20261225-233728Z-17f3eff7/positive-trigger-count-scan.json`
- End-to-end lifecycle proof: `.factory/evidence/mp26/e2e/20261225-234349Z-349ec1c6/e2e-proof.json`
- Honest comparative account: `.factory/evidence/mp26/comparative-account.json`
- Secret/endpoint/provider-name scan: `.factory/evidence/mp26/evidence-scan.json`
- Final regression output: `.factory/evidence/mp26/regression/validate.out`, `validate.err`, `validate.exitcode`

## Gate results claimed

### Packaging and configuration boundary

- goose-acp version: `1.64.0`.
- release archive SHA-256: `982f0781e641b9b8acfce6e5678f3089ed86d19e45b9c3dd1445f599fd3ff0e3`.
- extracted binary SHA-256: `bce1adfec842c5e51f084f62d3baa3731fd5dcb709f0b3c9dabbfad901347581`.
- extracted binary size: `24156160` bytes.
- image: `ai-factory-goose-acp:1.64.0`; measured Docker image size `347894081` bytes.
- the image contains no credential, provider secret, or provider-specific host state;
- deployment material is generated outside the repository in mode-0600/0700 host files and mounted read-only through generic catalog auth mounts.

### Role preflight

Final preflight run `20261225-233602Z-b835536a` passed for all four roles. For builder, auditor, merger, and gatekeeper, every required check was true: ACP initialize/session/prompt completed, expected artifact written, mediator host received exactly one invocation, mediated tool observed in ACP session updates, exact secret absent from copied evidence, and `PromptResponse.usage` populated.

Token usage by preflight role:

- builder: input `3388`, output `198`, total `3586`; peak observed memory `198914867` bytes;
- auditor: input `467`, output `100`, total `567`; peak observed memory `197342003` bytes;
- merger: input `3356`, output `113`, total `3469`; peak observed memory `195978854` bytes;
- gatekeeper: input `3401`, output `114`, total `3515`; peak observed memory `196608000` bytes.

Native protocol cost reports were zero USD because the configured validation provider metadata reports zero cost. This is explicitly not treated as invoice evidence or proof of free operation.

An earlier preflight run also passed the semantic checks but produced no memory samples; it is preserved as superseded evidence and was not used for the footprint claim.

### Gatekeeper corpus

Corpus run `20261225-233728Z-17f3eff7` exited successfully:

- positive pass rate: `4/4`, rate `1.0`; a direct bus replay count shows exactly one positive trigger for each of those four buildable verdicts (`all_exactly_one: true`);
- corruption detection rate: `3/3`, rate `1.0`;
- missing verdicts: `0`;
- expectation mismatches: `1`;
- thin-buildable variance: `3/3 buildable`, agreement rate `1.0`;
- measured ACP cases: `8`; total input tokens `47913`, output tokens `697`, total tokens `48610`.

The one mismatch is preserved rather than coerced: `judgment-call-uncertainty` was expected `uncertain` but goose returned `not-buildable` with actionable feedback. The same mismatch existed in the MP-25 agy baseline. No uncertainty intervention path was semantically exercised by goose in this live corpus.

### End-to-end lifecycle

End-to-end run `20261225-234349Z-349ec1c6` result:

- terminal status: `merged`;
- terminal reason: positive re-entry chain reached automatic merge completion;
- exactly one positive trigger: `true`;
- re-entry causally linked: `true`;
- causal chain fact count: `8`;
- proof artifact: `mp26_intake_proof_20261225234349z349ec1c6.md`;
- target PR: `galiprandi/sudoku#26`;
- merge commit: `6e8796f3330132651347878cba2f3cdb2f341dab`.

Lifecycle ACP token usage:

- positive gatekeeper job: input `4156`, output `50`, total `4206`;
- builder job: input `3475`, output `62`, total `3537`;
- auditor job: input `4248`, output `48`, total `4296`;
- merger job: input `4406`, output `81`, total `4487`.

The initial negative gatekeeper row was `not-applicable`/zero-token because deterministic missing-reference checks decided the rejection before any ACP execution. All four actual goose lifecycle ACP jobs had populated `PromptResponse.usage`; no missing-usage job IDs remain. `factory-mediator` extension success was observed in all four lifecycle ACP sessions.

### Secret, endpoint, and wording scan

The exact deployment credential was loaded only from outside the repository for scanning and was never printed. Scan result: zero exact secret hits across `.factory/evidence/mp26/`. Exact local endpoint values tested from deployment configuration also had zero hits.

The provider-gateway product name prohibited in public wording appears 60 times across 10 MP-26 validation artifacts only because raw ACP capability/provider-option metadata is passed through verbatim under ADR-001. These are unavoidable non-secret local validation artifacts, not dependencies, endpoint configuration, secrets, or rationale wording. README, ADR, operational/fallback/validation catalogs, goose actor packaging, materialization/preflight/accounting implementation files were separately scanned and contain no occurrence. No internal local endpoint string appears in repository source.

### Regression and runtime-core boundary

Final post-flip `./validate.sh`: exit code `0`, `NO-NETWORK OFFLINE EVIDENCE: PASS`, `Ran 539 tests`, `OK`.

A grep of `ai_factory_runtime/` plus the parameterized MP-25 harness implementations finds no goose mention. Harness selection is catalog/image/deployment data. Runtime changes are generic: catalog auth mounting already existed, and redaction was strengthened generically for credential-shaped mounted auth filenames. The MP-25 harnesses were parameterized with catalog/proof-label arguments rather than copied or forked.

## Implementation surface claimed

Implementation commit `77c6003` contains the goose image packaging, validation catalogs, materialization helper, preflight harness, generic redaction strengthening, harness parameterization, and offline tests. The post-evidence migration working-tree changes additionally include:

- `contracts/actors/actor-catalog.v1.json` — operational default now selects goose for all four ACP roles;
- `contracts/actors/actor-catalog.devin-fallback.v1.json` — preserved pre-migration Devin fallback/control catalog;
- `README.md` — provider-agnostic operator documentation and validation commands;
- `ADR.md` — ADR-002 deploy-time goose/provider-configuration decision;
- `tests/test_actor_catalog.py`, `tests/test_runtime.py` — updated generic catalog/auth expectations and fallback regression coverage;
- `scripts/events/mp26_collect_comparative_account.py` — extraction utility for the durable comparative account;
- `.factory/evidence/mp26/` — preserved validation evidence;
- this claim journal.

No commit has been pushed. No history was rewritten. No broker or unrelated project topic was mutated.

## Honest limitations and non-goals

1. This is a Builder claim only; it is not acceptance evidence.
2. Protocol cost is zero-valued deployment metadata, not independently reconciled provider spend.
3. Memory was measured only in the preflight sampler; corpus and lifecycle jobs were not memory-instrumented.
4. Goose harness-native role permission granularity is weaker than the prior proprietary harness. The approved pitch accepted the ephemeral container as the principal isolation boundary for this MP.
5. Corpus behavior does not prove the uncertainty intervention path for goose because goose returned a decisive negative verdict in the judgment-call case; that mismatch is disclosed rather than coerced.
6. The account does not claim cross-harness commensurate cost/performance superiority; MP-22 historical controls used different tasks/models/providers.
7. Lifecycle evidence used one uniform deploy-selected model for all roles as approved; no per-role matrix exists.
8. Public operator documentation intentionally describes only portable OpenAI-compatible provider configuration and does not canonically depend on any local provider arrangement.
