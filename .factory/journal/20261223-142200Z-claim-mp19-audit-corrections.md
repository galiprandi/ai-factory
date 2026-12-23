# Builder claim: MP-19 audit corrections implemented

**This is an implementation claim, not acceptance. Independent re-audit follows per workflow.**

Scope: exactly the four corrections defined by the adjudication
`.factory/journal/20261223-141210Z-adjudication-mp19-audit-remediation.md` for the audit
REJECT `.factory/journal/20261223-134251Z-audit-mp19-self-modification.md`. Nothing beyond
that scope was changed.

## Correction 1 — redaction of personal configuration metadata

`.factory/evidence/mp11-real/18-global-credential-sweep.json`: the raw host git-config dump
in `actor_workdir_git_config` was replaced with a redacted structural summary. The summary
preserves the probative facts — the config was inspected, which configuration areas it
covered, that no credential-helper material was present — with all personal values (name,
email, home paths, SSH key path, includeif workspace path) replaced by
`<redacted:personal-config>` markers. The boolean invariant
`actor_workdir_git_config_contains_token: false` is unchanged. A sibling field
`actor_workdir_git_config_redaction_note` records when and why the redaction happened and
honestly states that the unredacted version remains reachable in pre-remediation public
history (sanitize-forward; no history rewrite was performed). The file parses as valid JSON
(`python3 -m json.tool` verified).

## Correction 2 — retroactive disclosure and claim qualification

- New journal entry `.factory/journal/20261223-141932Z-disclosure-mp11-history-rewrite-authorization.md`
  records that the 2026-12-21 MP-11 history rewrite was explicitly user-authorized in
  conversation ("Autorizado"), that the local backup branch `backup-pre-rewrite` existed
  before the rewrite, that the public repository carries the sanitized history, and that
  original pre-rewrite SHAs (`fac2617...`, `263966b...`, `eecbdd9...`) do not exist on
  GitHub. It references the original audit and closure journal entries.
- `.factory/evidence/mp19/EXPERIMENT-ACCOUNT.md` line 9: the unqualified "full history"
  claim now reads "full **sanitized canonical** history" with an explicit qualification
  sentence and a pointer to the disclosure entry.
- README.md contained no unqualified "full history" claim; a repository-wide grep of
  `.factory/evidence/mp19/` confirmed no other unqualified occurrence (the only other
  matches are scan-metadata field names unrelated to the claim). Journal entries
  themselves were not edited, per the append-only journal policy; the disclosure entry
  is the correction pointer.

## Correction 3 — broken-machinery recovery path documented

README.md gained the section "MP-19 self-modification — broken-machinery recovery path"
covering: how to detect breakage after a self-merge (`validate.sh` failing, dispatcher
crash-looping, immediate job death), the manual fallback procedure (stop machinery and
confirm no active job containers, `git revert`/`git reset` to last-known-good main using
the SHAs recorded in the sync-point evidence, rebuild actor images, restart, validate
green before new pitches, journalize the incident), and the governing principle that the
factory never self-heals — the operator is always the recovery agent.

## Correction 4 — process rule journalized

New journal entry `.factory/journal/20261223-142000Z-process-rule-evidence-personal-config-hygiene.md`
establishes: evidence artifacts must never embed raw personal host configuration; credential
sweeps record hit counts and boolean invariants with at most redacted samples;
pre-publication scans must cover personal-config patterns (email, home paths, SSH paths,
includeif paths, local workspace paths, hostnames) in addition to secret shapes.

## Deterministic validation

`./validate.sh` rerun after all edits: **454 tests, OK in ~5.1s, NO-NETWORK OFFLINE
EVIDENCE: PASS** — unchanged from the pre-correction state.

## Known limitations of this claim

- The redaction is forward-only by design: the pre-remediation blobs remain in public
  history, as the redaction note itself discloses. Whether the sanitize-forward posture
  is acceptable is an audit/user question, not a builder one.
- The retroactive disclosure records facts asserted about the 2026-12-21 conversation;
  the auditor should treat it as a custody claim to be weighed, not self-evidencing proof.
