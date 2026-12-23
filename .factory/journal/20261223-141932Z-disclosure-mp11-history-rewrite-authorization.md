# Retroactive disclosure: MP-11 pre-publication history rewrite was explicitly user-authorized

This entry corrects the evidence-custody gap recorded as finding F2 of the MP-19 audit
(`.factory/journal/20261223-134251Z-audit-mp19-self-modification.md`). It is a retroactive
disclosure written on 2026-12-23 during the audit-remediation correction round; it records
facts about events of 2026-12-21 that were not journalized at the time.

## Facts

1. The MP-11 audit (`.factory/journal/20261221-033600Z-audit-mp11-github-adapter.md`)
   recorded that original commit `fac2617` accidentally included 82 files of
   `.browser-profile/` browser state with privacy-relevant host-personal browsing
   metadata, and that full remediation would require history rewriting subject to
   explicit user decision. The closure entry
   (`.factory/journal/20261221-033625Z-closure-mp11-github-adapter.md`) repeated that
   the data persisted in history unless a rewrite was separately authorized.
2. That authorization was in fact given: on 2026-12-21, in conversation, the user
   explicitly authorized the destruction of the browser-profile-laden history
   (the user's reply was "Autorizado"). The history rewrite was therefore
   user-authorized, conforming to the repository git policy — but the authorization
   was never journalized, which is the custody defect the audit correctly flagged.
3. Before rewriting, a local backup branch `backup-pre-rewrite` was created pointing
   at the original pre-rewrite lineage. The rewrite then proceeded and the sanitized
   lineage became canonical.
4. Consequently, the public repository `galiprandi/ai-factory` carries the
   **sanitized** history: the original pre-rewrite SHAs (`fac2617...`, `263966b...`,
   `eecbdd9...`) do not exist on GitHub and are not reachable through the live API.
   The public equivalent of the original MP-11 commit is the rewritten `3249ec1...`
   (same parent, timestamps, and message; tree differing exactly by the
   browser-profile file set plus `agent-browser.json`).

## Consequences for existing claims

- Every unqualified "full history pushed" statement in MP-19-era documentation means:
  the full **sanitized canonical** lineage was pushed — all commits reachable from the
  sanitized tip — not the original object-level experiment history referenced by the
  MP-11 journal entries. Those statements are being qualified in place wherever they
  appear outside the append-only journal.
- Journal entries written before the rewrite reference original SHAs that are not
  publicly resolvable. Per the append-only journal policy those entries are not
  edited; this disclosure entry is the resolution pointer.
- The rewrite protected the public repository from the browser-profile payload; the
  independent MP-19 audit confirmed no public browser-profile objects exist. The
  sanitation achieved its purpose. The defect was only the missing journalized
  authorization and disclosure, which this entry remedies.
