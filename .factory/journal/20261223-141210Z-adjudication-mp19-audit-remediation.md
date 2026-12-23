# Shaper adjudication: MP-19 audit REJECT remediation path

## Audit outcome

Independent audit verdict REJECT (`.factory/journal/20261223-134251Z-audit-mp19-self-modification.md`) with three findings: (1) personal git-configuration metadata embedded in `.factory/evidence/mp11-real/18-global-credential-sweep.json`, publicly reachable; (2) "full history pushed" claim materially incomplete — the public history is the sanitized rewrite, never formally journalized as user-authorized; (3) broken-machinery recovery path not documented as section 7 requires.

## User consultation and decision

User consulted on remediation of finding 1 with three options (sanitize-forward, history rewrite, accept-and-document). User response: delegated to shaper judgment, noting the data is not very concerning, it is his own repository, and part of the information is already public.

## Adjudication: sanitize-forward

Rationale: (a) the exposed data is genuinely low-sensitivity — personal email already semi-public, home paths, SSH public-key path (not the key), no credentials of any kind; (b) a history rewrite of the public repo would rewrite every SHA after the MP-11-era commit, including the squash-merge commits of imp01/imp02 that bus events reference — the cost to experimental evidence integrity outweighs the privacy gain for data the owner considers benign; (c) sanitize-forward is non-destructive and honestly disclosable.

## Correction scope (returns to Builder per workflow)

1. Redact the personal configuration metadata in the evidence file at tip while preserving the evidence's probative value (the file's purpose: proving zero credential hits — the raw config dump was incidental over-capture).
2. Retroactive disclosure: journalize that the MP-11 history rewrite was explicitly user-authorized in conversation (2026-12-21), and correct the unqualified "full history pushed" claim wherever it appears (README, experiment account).
3. Document the broken-machinery recovery path in README per pitch section 7.
4. Process rule: evidence artifacts must never embed raw personal host configuration; credential sweeps record hit-counts and boolean invariants, redacted samples at most. Pre-push/public scans must cover personal-config patterns, not only secret shapes.

Then re-audit.
