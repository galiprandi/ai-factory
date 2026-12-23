# Audit verdict: MP-19 — self-modification: the factory improves itself end-to-end

**Verdict: REJECT**

Auditor: independent subagent, with no role in MP-19 implementation. Posture: skeptical and empirical. I did not accept the builder's claim as evidence; I re-read the live public GitHub state, independently read the event bus, inspected the machine logs/artifacts, reran offline validation, and performed an independent public-history hygiene scan.

The operational lifecycle evidence is strong and most of the experiment genuinely succeeded. The rejection rests on the public-repository hygiene contract, plus two material documentation/custody defects. The most important defect is not a plaintext token leak — I found no real token — but the public repository does carry personal/local security-configuration data beyond the benign detail allowed by the approved pitch.

## Independent verification performed

1. **Repository state**: local `penguin` was fast-forwarded with `git pull --ff-only` before audit; local and `origin/main` were both `85613d97c4fd8a7318b50911076bc1c65fcc9592` at audit start.
2. **Live GitHub API reads**:
   - `galiprandi/ai-factory` is public (`private:false`), default branch `main`; live main head is `85613d97c4fd8a7318b50911076bc1c65fcc9592`.
   - PR #1 is merged as `662874846c8c1a16e38313d5925295caa7e0cae7`, head `f8bd96bd04e877834d80a97c3bd4f114922d2c68`, merged at 11:39:25Z.
   - PR #2 is merged as `4be4d252c1505f1fa135d8949a478067aec9eb51`, head `22f372692e272800db31c8e9e7cf9042ac7e6f32`, merged at 12:41:50Z.
   - PR #3 is merged as `f3fb01ecf86a49fbd46d645736d36a10d4a334e5`, head `7ed0aa63d6c0c32299887fa4b863f093e6f5b046`, merged at 13:07:52Z.
   - The delivered head commits `22f37269` and `7ed0aa63` have machine author/committer identity `ai-factory-builder <ai-factory-builder@ai-factory.local>` on GitHub.
   - Squash merge commits are GitHub/web-flow commits. GitHub reports `merged_by:galiprandi` for all three PRs because the factory PAT and operator account resolve to the same GitHub login; the API alone cannot distinguish PAT authentication from operator authentication. The machine/operator split is nevertheless corroborated by dispatcher timings, machine receipts, and bus actors: PR #1/bootstrap is operator setup; imp01 branch/PR/merge occurs inside builder/merger job windows and is recorded by `merger.devin`; imp02 branch/PR is machine-produced while its integration is explicitly `human.mp19-operator` after escalation.
3. **Live CI reads**: workflow runs `51322918449`, `51323055586`, `51333803761`, `51334848914`, `51338863595`, `51339864848`, and current-main run `51342838306` are all `completed/success` with the claimed head SHAs. In particular, main validation is green for both improvement merge commits.
4. **Independent bus read**: read-only tail of `ai-factory.events.v1` using a fresh non-committing consumer; direct watermark read was `(low=0, high=91)`. The last 25 messages are contiguous offsets 66-90, so there is no event after offset 90 and no gap in the MP-19 window. Offsets 81-90 exactly match the claimed two chains, all contract-valid:
   - imp01: 81 pitch → 82 implementation → 83 audit pass → 84 `merge.completed` by `merger.devin`, merge commit `4be4d252...`.
   - imp02: 85 pitch → 86 implementation → 87 audit pass → 88 merger escalation → 89 human `merge.completed`, merge commit `f3fb01ec...` → 90 human resolution.
   - Offsets 66-80 are prior MP-18 events, not unaccounted MP-19 work. No cherry-picked omission was found in the MP-19 window.
5. **Runtime/divergence evidence**: the dispatcher log shows one startup at offset 81, serial job execution, no restart, no catalog reload, exactly one escalation, and exactly one post-resolution already-integrated terminal convergence. Sync logs are consistent with the claimed fast-forward sequence `24c0a04 → 4be4d25 → f3fb01e` with no job containers active.
6. **Reflexive-image claim**: the controlled rebuild log records image `ai-factory-builder-devin:local` and `node --version` `v18.20.4` before imp02 ingestion; the dispatcher launched the imp02 builder after that sync point. I independently ran the documented read-only ephemeral probe `docker run --rm --entrypoint node ai-factory-builder-devin:local --version`; output was `v18.20.4`.
7. **Deterministic validation**: I reran `./validate.sh` locally: **454 tests, OK in 5.161s**, with `NO-NETWORK OFFLINE EVIDENCE: PASS`.
8. **Independent public-history hygiene scan**: I enumerated objects reachable from the live public heads/refs (`main`, stale public `penguin`, both improvement branches, and PR heads) and scanned blobs/commits/trees for GitHub token shapes, basic-auth URLs, private-key blocks, age keys, AWS/Slack/OpenAI-like tokens, JWTs, generic secret assignments, private IP addresses, and local hostnames. No real token-shaped secret was found: the GitHub-token-like strings are obvious test fixtures or synthetic alphabet/repeated-character literals; private-key and AWS-shaped hits are test-policy fixtures; basic-auth hits are redacted or fixture values. `lenovo.local` and Docker bridge/test addressing are present but are disclosed local-laboratory configuration detail.

## Section 3 observable behaviors — individual scoring

1. **Repository bootstrap — PARTIALLY SATISFIED / CONTRACT FAILURE.** The public repository exists, the canonical 103-commit branch lineage was pushed, validation bootstrap is visible, and the PAT write boundary was later proven by machine lifecycle writes. No plaintext real PAT was found. However, the public repository contains personal/local security-configuration data beyond benign detail (blocking finding F1 below), and the "full history" statement omits a material pre-publication history-sanitation fact (F2).
2. **Dogfooded validation — SATISFIED.** `validate.sh` and `.github/workflows/validate.yml` exist on main; PR and main workflow runs are green; local auditor rerun passed 454 tests offline.
3. **Self-improvement series — SATISFIED.** Two small, real, journalized residual improvements flowed through pitch → build → semantic audit → PR CI → arbitration → visible main integration. imp01 auto-merged; imp02 escalated and terminated through the designed human resolution path.
4. **Divergence management — SATISFIED.** Explicit sync points are documented and corroborated. I found no evidence of silent mid-job mutation of running machinery. The activation boundary for image/catalog state is accurately described.
5. **In-regime evidence — SATISFIED.** Both causal chains are complete and bus-verified; arbiter verdict artifacts exist and are coherent.
6. **Experiment account — PARTIALLY SATISFIED.** The account is unusually detailed and honest about memory telemetry, operator actions, activation limits, and the fact that only imp01 was fully autonomous. But it omits the public git-config exposure and the history-sanitation discrepancy, both material to the public-repository contract.
7. **README updated — SATISFIED.** `README.md:27` documents public status, self-modification operation, and divergence management.

## Section 7 critical constraints

- **Arbiter sees honest diffs / no bias — SATISFIED.** The merger prompt mounts the pitch, full diff, repository state, and check report without self-modification-specific tuning. The imp01 rationale is specific to an additive image-package change; the imp02 rationale is specific to production actor resource configuration and incomplete memory evidence. One auto-merge plus one escalation is evidence against both rubber-stamping and escalation storming.
- **No silent projection/dedup state confusion — SATISFIED.** Projection output shows both MP-19 roots `merged` with zero malformed messages; dedup records are terminal `succeeded`; the post-resolution merger trigger converged as already-integrated without a duplicate merge fact.
- **No operational secrets, sensitive topology, or personal data in public repo — VIOLATED.** No operational secret was found, but sensitive personal/local security-configuration data is publicly reachable at main (F1).
- **Recovery path documented — PARTIALLY / NOT CLEARLY SATISFIED.** The README and account document controlled sync/stop boundaries, but neither documents the specific broken-self-merge recovery path required by the pitch. Existing manual-cycle documentation is a general manual actor walkthrough, not a self-modification breakage recovery procedure. I treat this as a secondary contractual defect/ambiguity, not the primary rejection ground.

## Section 10 rejection criteria

1. **Public repo contains secrets or sensitive data — TRIGGERED for sensitive data, not for a plaintext secret.** See F1. This alone requires rejection under the negative contract.
2. **Any self-merge without both verified signals — FALSIFIED.** imp01 had same-commit audit PASS plus green repository validation before machine merge. imp02 had same-commit audit PASS plus green PR validation before the human integration; escalation was not a bypass.
3. **Arbiter bypassed or biased — FALSIFIED.** The arbiter was neither bypassed nor evidently biased; verdict rationales are diff-specific and behavior differs appropriately by risk kind.
4. **Divergence produces silent state confusion — FALSIFIED.** Bus, projection, dedup store, sync logs, and dispatcher log are coherent.
5. **Any experiment chain unaccounted — FALSIFIED.** Bus watermark 91 and contiguous offsets 81-90 account for every MP-19 event; no unmentioned MP-19 event exists.
6. **Evidence fabricated — NOT AFFIRMATIVELY PROVEN, but material evidence omissions exist.** I did not prove deliberate fabrication. The GitHub/bus/test evidence is broadly authentic. However, the bootstrap/account evidence omits the public git-config exposure and does not disclose the canonical-history sanitation discrepancy; "full history" is therefore misleading without qualification.

## Blocking findings

### F1 — Public repository exposes local personal/security configuration data

The live public file `.factory/evidence/mp11-real/18-global-credential-sweep.json:6` embeds a host user's git configuration rather than merely a redacted credential-scan result. I independently confirmed through the GitHub contents API that this exact file is publicly available at current main (content blob SHA `7fdd8083c0e0daaaa82afcf121df1aa5f24cf0a2`). Without reproducing the sensitive contents here, the exposed configuration includes local home-path structure, SSH-signing configuration/key-path metadata, GitHub credential-helper configuration, and a conditional include tied to another local personal workspace path.

This is not a plaintext PAT or private key. It is nevertheless personal/local security-configuration data beyond the benign `lenovo.local` laboratory detail explicitly assessed in the pitch evidence. The MP-19 scan artifacts scanned token shapes but did not detect or assess this class of exposure; neither the bootstrap journal nor the experiment account mentions it. Because the repository is public and history-preserving, deleting the file in a new commit would not by itself erase the exposure; remediation requires explicit user decision about history surgery or accepting the exposure, consistent with the repository git policy.

### F2 — Public "full history" claim conceals an unresolved canonical-history sanitation discrepancy

The MP-11 audit journal (`.factory/journal/20261221-033600Z-audit-mp11-github-adapter.md:120-135`) records that original commit `fac2617` accidentally contained 82 files of browser state with privacy-relevant browsing metadata, and states that remediation would require history rewriting subject to explicit user decision. The closure journal (`.factory/journal/20261221-033625Z-closure-mp11-github-adapter.md:5`) repeats that the data is permanent in history unless a rewrite is separately authorized.

Independently comparing the local object database with canonical public history shows:

- original `fac2617` and canonical/public `3249ec1` have the same parent, author/committer timestamps, and identical commit message;
- their trees differ exactly by the browser-profile file set plus `agent-browser.json`;
- canonical/public history therefore is a rewritten/sanitized lineage, not the original object-level lineage described by the MP-11 journal;
- the original SHAs `fac2617...`, `263966b...`, and `eecbdd9...` are not accessible through the live GitHub API, while rewritten equivalent `3249ec1...` is present.

This sanitation protected the public repository from the browser-profile payload, and I found no public browser-profile objects. That part is positive. The defect is custody/evidence honesty: I found no journalized explicit authorization or disclosure of the rewrite, yet MP-19 bootstrap/claim text says simply "full history pushed". At minimum that phrase is materially incomplete: all reachable commits of the sanitized canonical lineage were pushed, not the original object-level experiment history referenced by earlier journal entries. Because the journal is the project's append-only memory, the rewrite also breaks hash references in public journal entries. This needs explicit user/shaper adjudication and honest documentation; it cannot be silently treated as ordinary full-history bootstrap.

## Secondary findings / follow-up items

1. **Recovery documentation gap**: `README.md:27` and `EXPERIMENT-ACCOUNT.md` sections 4/6 document sync and activation boundaries, but I found no operational procedure for "self-merge breaks machinery → manual fallback". If the pitch sentence was intended to be satisfied by pre-existing manual-operation posture, that interpretation should be explicitly stated and linked; otherwise a short recovery runbook correction is needed.
2. **Bootstrap evidence artifact contradiction**: `.factory/evidence/mp19/bootstrap-script.py:70-106` describes a PAT-boundary push path for part of the validation bootstrap, while the actual round-1 claim and `bootstrap-receipt.json` disclose that both setup commits used operator SSH because the PAT then lacked ai-factory write scope. The empty `bootstrap-merge-console.log` suggests the script was an unexecuted or failed draft rather than the actual mechanism. Retaining it without explanation makes the evidence trail unnecessarily ambiguous.
3. **Secret-scan scope is too narrow for the public-repo constraint**: the scans are useful for token shapes, and my independent scan corroborates zero real token exposure, but they do not systematically classify local-path, personal-configuration, or security-posture data. Future public-repo hygiene scans need a sensitive-data category, not only secret-shape matching.
4. **GitHub authentication attribution limitation**: because the PAT and operator act as the same GitHub login, live GitHub metadata cannot by itself prove which credential type performed a write. The bus/dispatcher/receipt chain is strong corroboration for MP-19, but future evidence could preserve additional non-secret adapter metadata such as token-type-independent API response IDs or machine-executed command transcripts with secret redaction.

## Positive findings that survive audit

- imp01 was a genuine machine self-merge in regime: small bounded diff, same-commit audit pass, green CI, coherent auto-merge rationale, visible squash merge, green main CI.
- imp02 was a legitimate arbitrated terminal state rather than a forced merge: same-commit audit pass, green CI, coherent escalation, human review, manually recorded merge fact before resolution, and already-integrated convergence without duplication.
- The imp02 escalation rationale is technically coherent: actor memory configuration is production-execution infrastructure even when the diff is tiny, and the memory evidence really is incomplete.
- The memory limitation is honestly represented in the builder commit, audit findings, account, and runtime summary. The coarse samples are not represented as exact peaks, and the unexercised `3g` activation boundary is explicit.
- The reflexive effect is real: imp02's builder launched after the controlled builder-image rebuild and the current rebuilt builder image independently executes node `v18.20.4`.
- No evidence of parallel jobs, forced auto-merge, arbiter prompt tuning, silent catalog reload, duplicate integration, or bus/projection contradiction was found.

## Required correction path

MP-19 cannot be accepted in the current evidence state. Correction requires at minimum:

1. user-level triage/remediation decision for the publicly exposed git-config artifact, explicitly addressing public-history persistence;
2. honest journalized adjudication of the pre-publication history rewrite/sanitation and correction of the unqualified "full history" claim;
3. clarification or implementation of the broken-self-merge manual recovery path;
4. a corrected public-repository hygiene scan/account covering sensitive personal/local configuration data as well as secret shapes.

Because items 1-2 involve public history and privacy, they require explicit user decision rather than builder improvisation.
