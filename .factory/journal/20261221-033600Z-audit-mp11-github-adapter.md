# Audit: MP-11 minimal GitHub adapter — PASS

Independent audit of implementation claim `20261221-033025Z` against the
approved frozen pitch `.factory/pitches/mp11-github-adapter.pitch.md` (BET,
approved 2026-12-21). Audit posture: skeptical, empirical. Builder claims
were not trusted; the offline suite was re-run independently and every
evidence artifact was inspected for internal consistency. No credentialed
operations were re-run (the PAT is off-limits to the auditor); real-remote
truth is assessed through artifact consistency, not independent
verification — this limitation is stated honestly below.

## Verdict: PASS

Every appetite item is delivered and evidenced; every empirical done
criterion is met; no rejection criterion triggered. Residual risks and one
significant process-gap finding are journalized below for user decision —
none of them maps to any approved pitch criterion, and the custody rules
forbid rejecting against criteria the approved pitch does not contain.

## Verification performed by the auditor (not builder claims)

1. **Offline suite re-run independently**: `.venv/bin/python
   tests/no_network_runner.py` → 334/334 tests pass in 16s, with Python-level
   network access hard-disabled by the runner itself. Confirms done criterion
   6 empirically, not by claim.
2. **Implementation read in full**: `ai_factory_github/adapter.py` (497
   lines), `policy.py` (175), `secrets.py` (154),
   `scripts/github/github_cli.py` (197). No other implementation files
   exist for MP-11.
3. **All 18 real-evidence artifacts + summary read and cross-checked**.

## Appetite items — each verified

1. `prepare_workdir` credential-free invariant: implemented (adapter.py
   lines 141–207). Token injected only via `GIT_CONFIG_*` env vars — never
   argv, never disk. Post-clone recursive scan including `.git/`; any hit
   destroys the workdir and fails closed. Offline tests prove both the
   scan-hit destruction path and the clean path. Real evidence: artifacts
   01/04 (scan clean), 06 (independent scan), 18 (byte-wise global sweep
   for BOTH plaintext token and base64 transport encoding — zero hits).
   The scan covering the base64 form is strictly stronger than the pitch
   required.
2. `inspect_diff` with the four policy rule classes: all present in
   `policy.py` — denylist path (`.github/workflows/` unconditional minimum,
   extendable but never shrinkable), secret-pattern scan of added lines
   only, exact authorship match, empty-diff detection. Violations are
   machine-readable; the secret findings carry only sha256 fingerprints,
   never content. Verified behaviorally in offline tests (including the
   subtle case that a secret *removed* in the diff does not flag).
3. `push_branch` re-evaluates the policy internally at push time
   (adapter.py lines 362–370) — a caller-supplied earlier report is never
   trusted. Refuses with `PolicyViolationError` carrying the machine-
   readable report. No `--force`, no `+` refspec anywhere — verified by
   grep and by a dedicated offline test that spies argv. Real evidence:
   artifacts 08 (happy path), 11/12/13 (three independent negatives, each
   `pushed: false`).
4. `open_pr` existing-PR detection: GET-before-POST; real evidence
   artifact 10 shows re-run returns `already_existed: true`, same PR #1,
   no duplicate. Offline tests cover both paths with a faked API seam.
5. CLI: all five operations exposed (`prepare`, `inspect`, `scan`,
   `push`, `open-pr`) with documented exit codes 0/1/2/3 and stderr
   diagnostics. CLI tests exist (208 lines) and pass.
6. Secret handling: sops-decrypt-to-memory only; `PatSecret` redacts in
   repr/str; every error path (git stderr, API error bodies, network
   failures, unexpected responses) passes through redaction. Missing
   secret fails closed with exit 3 before anything proceeds (artifact 17).
   Redaction proven against a REAL GitHub API 422 error body (artifact
   15/16) plus a synthetic error embedding both plaintext and base64
   forms — fully redacted.
7. Real evidence against galiprandi/sudoku: full happy cycle plus all
   three required negatives, remote truth verified by API in artifact 14
   (exactly `main` + `mp11/actor-sudoku-solver`, zero negative branches,
   exactly one open PR).
8. No bus coupling: grep confirms zero references to events/dispatcher/
   kafka/bus in the implementation. Passive deterministic tool as pitched.
9. No new dependencies: `requirements.txt` untouched by the MP-11 commit;
   implementation is stdlib-only (urllib, subprocess) plus the git CLI.
10. README: 238 lines added covering operations, credential model, policy
    rules, CLI usage, and an evidence reproduction procedure matching the
    artifacts.

## Evidence integrity — internally consistent

SHA chain verified across artifacts: seed commit `07768dae…` appears
consistently as inspect head (02), pushed main head (03), actor base (04,
05, 07, and the negatives 11/12/13); actor head `09e96ef…` consistent
between inspect (07) and push (08); PR #1 identical across creation (09),
idempotence re-run (10), and remote verification (14). No contradictions
found. The empty-repo seeding decision is honest and disclosed: the repo
was verified empty via API first, the seed commit is labeled as fixture
setup, and crucially it was pushed *through the adapter itself* so all
credential use stayed inside the redaction machinery. A base branch is a
hard prerequisite for any PR, so this was forced by reality, not a scope
grab — accepted as within builder freedoms (see risk R2 below).

## The git-auth bug fix — in-scope correction, correctly handled

The Bearer→Basic (`x-access-token`) transport fix is a clear in-scope
correction: without it the implementation simply cannot meet the pitch's
done criteria against real GitHub (empirically verified 401 by the
builder before fixing). The fix also *strengthened* the invariant
(base64 form added to redaction and workdir scanning). No scope change,
no hidden requirement. Correct classification per post-pitch custody.

## Rejection criteria — none triggered

- Token in workdir/logs/output: zero occurrences in any artifact,
  byte-wise swept in both plaintext and base64 forms (artifact 18).
- Policy violation reaching remote: negatives blocked locally;
  API-verified remote truth (artifact 14).
- Force-push/history mutation: no capability exists; test-enforced.
- Merge/PR administration: absent.
- Bus coupling/event types: absent.
- Host gh OAuth token: never used — implementation and CLI docs are
  explicit; the only credential source is the sops PAT.

## Residual risks and findings worth journalizing

**R1 (significant process gap, user attention needed): the MP-11 commit
`fac2617` accidentally includes 82 files of `.browser-profile/` browser
state** (Chrome cache, Network Persistent State, Preferences,
TransportSecurity, Local State) plus `agent-browser.json` — none of it
related to the pitch. The auditor scanned these files: no PAT material
and no cookies file is present, but they do contain host-personal
browsing metadata (e.g. Google account service state). This does not
violate any approved pitch criterion — the pitch's secret-hygiene
criteria concern the PAT, and no criterion governs unrelated files in
the diff — so per the custody rules it cannot ground a rejection without
inventing a hidden requirement after the fact. It is nevertheless
objective scope pollution with a privacy-relevant dimension. Forward
correction (remove from tree, add `.browser-profile/` to `.gitignore`)
is trivial, but the data already persists in git history at `fac2617`
and full remediation would require history rewriting, which the git
policy forbids without explicit user decision. Recommend: user decides
whether history surgery is warranted, and a process rule is journalized
(builder commits must be limited to pitch-relevant paths; browser
profile dirs belong in `.gitignore` repo-wide).

**R2: empty-repo seeding was a builder improvisation on a genuine
ambiguity.** The pitch mandated PR evidence against a repo known to be
empty, but a PR requires a pre-existing base branch. The builder chose
to seed `main` through the adapter itself and disclosed it prominently
in the evidence summary. Accepted here as forced-by-reality fixture
setup within builder freedoms — but strictly, post-pitch custody says
ambiguity should return to the Shaper. No harm done; future pitches with
real-evidence requirements should specify fixture-setup rules explicitly.

**R3: scan granularity caveat (inherited, documented).** The credential
scan reads raw file bytes; content inside zlib-compressed git objects
would not match a plaintext needle. This does not weaken the actual
invariant — the token never enters workdir content because it is never
in argv/files/URLs — and the config layer, which is where git would
persist credential material, is uncompressed plain text and fully
scanned. Noted for completeness; no action needed.

**R4: PAT plaintext in memory during operations** — standard posture,
explicitly accepted in the pitch's residual risks. No action.

**R5: audit limitation, stated honestly.** The auditor did not and could
not independently verify the live state of `galiprandi/sudoku` (the PAT
is off-limits to the auditor by design, and the repo is private). Remote
truth rests on artifact 14's internal consistency with the SHA/PR chain
across 17 other artifacts. Fabricating such a consistent chain is
possible in principle; the auditor assesses the risk as low and the
evidence as verifiably produced (deterministic CLI output formats,
cross-referenced SHAs, real GitHub API error body in artifact 15 that
matches GitHub's documented 422 shape). If stronger assurance is ever
wanted, the user can eyeball the PR page directly.

## Tests quality assessment

The tests are genuinely behavioral, not superficial: they exercise real
git against local bare remotes (no mocking of git behavior itself), spy
argv/env for the credential-injection contract, test fail-closed workdir
destruction, verify no-force capability by inspecting actual subprocess
arguments, cover the added-vs-removed secret scanning distinction, and
fake only the GitHub API seam. The no-network runner itself hard-
disables sockets before discovery. 334/334 re-verified by the auditor.
