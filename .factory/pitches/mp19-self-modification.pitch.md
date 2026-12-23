# Pitch: MP-19 — self-modification: the factory improves itself end-to-end

## 1. Validated final objective

The factory performs real self-improvement through its own complete lifecycle: small real improvements to the factory codebase flowing pitch → build → semantic audit → the factory's own CI → risk-arbitrated merge on its own public GitHub repository — with the divergence between the running local tree and the remote repository explicitly managed, and honest evidence of what self-modification in regime means.

## 2. Problem and evidence

Sustained operation is proven on an external product (MP-18 audit PASS). The validated merge policy explicitly accepts auto-merge even when the target is the factory itself — but this has never been exercised. Structural prerequisites: the factory is local-only (never pushed) and the PAT is sudoku-scoped. Round decisions journalized (2026-12-22): public repository authorized, small real improvements as the work, dogfooded validation ownership.

## 3. Appetite: scope budget

Exactly these observable behaviors:

1. **Repository bootstrap**: galiprandi/ai-factory public repo created; full history pushed (authorized); PAT rescoped to both repositories (operator action, browser-automated or manual). The repo carries no secrets — verified by scan evidence.
2. **Dogfooded validation**: the factory repository gains validate.sh (runs the unittest suite offline) and a GitHub Actions workflow — living in the factory repo, through the normal delivery path or as disclosed bootstrap.
3. **Self-improvement series**: at least 2 small real improvements from journalized residuals (candidates: node availability in the builder image, documented robustness gaps, projection hardening — final selection in evidence artifacts) flow through the complete automated lifecycle on the factory repo: machine or arbitrated merges visible on main.
4. **Divergence management**: the running factory operates from the local working tree while remote main advances — the experiment documents exactly how states are reconciled (operator sync points), and the running machinery is never silently mutated mid-operation.
5. **In-regime evidence**: causal chains pitch → merge (or honest terminal state) for each improvement; arbiter verdicts captured — self-modification diffs are exactly the sensitive kind the arbiter exists for, so escalation is a legitimate and interesting outcome, not a defect.
6. **Experiment account**: honest bus-derived report — what auto-merged, what escalated, what self-modification revealed that external operation did not.
7. README updated: repository public status, self-modification operation, divergence management.

## 4. High-level conceptual solution

Same machinery, pointed inward. The experiment's interest is precisely the reflexive tension: the arbiter judging changes to the very system it belongs to. Bootstrap is a one-time operator act; everything after is the factory's own lifecycle.

## 5. Included scope

- Repo creation, push, PAT rescoping, validation bootstrap.
- The improvement series with full lifecycle evidence.
- Divergence management documentation; experiment account.

## 6. No-gos

- No mutation of the running machinery mid-operation — sync points are explicit and operator-controlled.
- No large or risky self-modifications — bounded small improvements only; the progress supervisor and architectural changes are out.
- No secrets ever in the public repository — scan evidence required.
- No forced auto-merges — arbiter escalation is a legitimate terminal outcome.
- No new actors/event types/contracts; no parallel jobs.
- No evidence fabrication — boring outcomes reported boringly.

## 7. Critical constraints

- The arbiter must see self-modification diffs honestly — no prompt tuning to bias toward auto-merge.
- Local/remote divergence must never produce silent state confusion in the projection or dedup stores.
- The public repo must not expose operational secrets, homelab topology beyond benign detail, or personal data — scan evidenced before push.
- Recovery path documented: if a self-merge breaks the machinery, manual fallback is the validated posture.

## 8. Builder freedoms

- Improvement candidate selection and sizing (within small-and-real).
- validate.sh/workflow contents for the factory repo.
- Sync-point mechanics documentation.
- Evidence organization; report format.

## 9. Rabbit holes and unknowns

- Self-modification merges may invalidate assumptions of the running system mid-experiment — sync discipline is the mitigation, honest reportage the requirement.
- The factory repo's test suite as CI validation is fast but the workflow bootstrap itself is a workflow-file pitch — the workflow-scope push limitation (journalized MP-16/17) may bite; honest handling documented.
- Arbiter behavior on reflexive diffs is genuinely unpredictable — escalation storms or rubber-stamping are both findings.

## 10. Rejection criteria

Audit rejects if: the public repo contains secrets or sensitive data; any self-merge happens without both verified signals; the arbiter is bypassed or biased; divergence produces silent state confusion; any experiment chain is unaccounted; evidence is fabricated.
