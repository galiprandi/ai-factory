
## 23:59Z — RESOLVED: main restored, protection enabled, pitch re-registered

- Restoration method: `git merge --no-ff 0d53eea` onto current main (cherry-pick abandoned: wrong tool, its 3-way base cb629a9 already contained the content producing phantom DU conflicts). The merge applied 100% clean — all MP-30 paths were pure adds.
- Validation before push: 748 tests green (645 pre-incident + 103 provisioner tests) in the restored tree, PYTHON pointed at the workspace venv (fresh clone lacks one — first validate run's 46 "errors" were environmental ImportErrors, not breakage; journalized so nobody panics at that log).
- Push: fast-forward 62d683c..42bc956, no force. Branch protection now active on main: force-pushes and deletion BLOCKED at GitHub level — the incident is now technically impossible to repeat.
- Packaging-fix pitch re-registered (previous chain ended terminal not-buildable — correctly, since its base assumption was false at the time).
- Lesson for the operating manual: never resolve divergent main with rebase+push of local commits while merges are landing; if a push is rejected non-fast-forward, STOP — never force. The protection rule now enforces this mechanically.

## 00:45Z — Post-incident operations: image prune root cause + operator errors journalized

### Root cause of the gatekeeper mass-failure: missing goose image
All locally-built ai-factory images vanished from the host between 23:33Z and 00:01Z
(including the reactor image rebuilt hours earlier). Prime suspect: Coolify's automated
unused-image cleanup, since factory images belong to no Coolify deployment and are
"unused" during idle windows. Rebuilt ai-factory-goose-acp:1.64.0 via the pinned
SHA-verified build script; lane recovered immediately (verdict 1min, build 4min).
OPEN RESILIENCE GAP: images need protection from external cleanup (tag pinning does not
help against prune; consider a watchdog or moving builds into a registry). Backlog candidate.

### Operator errors committed and corrected this episode (truthful record)
1. MISDIAGNOSIS-ABANDON: I resolved escalation f91e1de0 with "abandon" believing chain
   f54135d5 was the already-merged lifecycle refactor. It was actually Factory Docs 01
   (the second operator's chain), fully implemented but stuck on validate.sh verification.
   The work product never reached a PR and is unrecoverable. Repaired by re-registering
   the full docs chain verbatim from bus records: docs01=0d604887, docs02=96d9bc5a,
   docs03=a5309de1, with old orphaned registrations cancelled truthfully.
2. WRONG-CONCLUSION: I declared the re-dispatch dedup trap "confirmed live". FALSE — the
   first re-dispatch almost certainly fired but died silently on the missing goose image.
   The second resolution's re-dispatch worked immediately (verdict 30s after resolution).
   The dedup trap remains only a journalized hypothesis, not confirmed.
3. DOUBLE-REGISTRATION: retried a register command whose output I failed to parse,
   creating a duplicate docs-01 chain. Cancelled the duplicate within 30 seconds.
   Rule reinforced: parse once, verify on the bus before retrying any mutation.

### Machinery notes
- The correction-lesson stands: verify identity of a chain by scanning its TITLE before
  acting on it, never by guessing from timing.
- Monitor improvement needed: chains closed by resolution/cancellation should not
  re-alert as stalls (snooze mechanism).
