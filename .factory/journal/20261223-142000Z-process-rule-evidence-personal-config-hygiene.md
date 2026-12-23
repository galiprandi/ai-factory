# Process rule: evidence artifacts must never embed raw personal host configuration

Established during the MP-19 audit-remediation round, in response to finding F1 of
`.factory/journal/20261223-134251Z-audit-mp19-self-modification.md` and the adjudication
`.factory/journal/20261223-141210Z-adjudication-mp19-audit-remediation.md` (correction
scope item 4).

## Rule

1. **Evidence artifacts must never embed raw personal host configuration.** Host
   configuration captures (git config, shell environment, SSH configuration, cloud
   CLI configuration, and similar) are not evidence payloads. The MP-11 artifact
   `.factory/evidence/mp11-real/18-global-credential-sweep.json` violated this rule
   before the rule existed: it embedded the host user's raw git configuration as
   incidental over-capture when its probative purpose was only to prove zero
   credential hits.
2. **Credential sweeps record hit counts and boolean invariants, with redacted
   samples at most.** The probative shape of a sweep is: how many files were scanned,
   how many hits were found, what boolean invariants hold (e.g.
   `contains_token: false`). If a sample must be preserved to make a finding
   interpretable, it is preserved only with personal values replaced by redaction
   markers.
3. **Pre-publication scans must cover personal-config patterns, not only secret
   shapes.** Scanning for token shapes, private keys, and basic-auth URLs is
   necessary but not sufficient. Public-repository hygiene scans must also classify
   personal/local configuration data: personal email addresses, home-directory
   paths, SSH key/config paths, `includeif` conditional-include paths, local
   workspace paths, hostnames, and equivalent security-posture metadata. This data
   class requires explicit assessment before publication even when it contains no
   credential material.

## Rationale

The public repository is history-preserving: anything committed is effectively
permanent once pushed, because remediation by history rewrite destroys SHA
referents that bus events and journal entries depend on. Prevention at capture
time is therefore the only reliable control; redaction-after-the-fact is
forward-only and always leaves the unredacted version reachable in
pre-remediation history.
