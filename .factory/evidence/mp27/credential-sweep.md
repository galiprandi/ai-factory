# MP-27 Credential Sweep Evidence — galiprandi/sudoku

## Methodology

- Date (UTC): 2026-12-26
- Clone: full history (`git clone https://github.com/galiprandi/sudoku`), 17 commits, 184 objects, 72 unique blobs.
- No trufflehog/gitleaks binaries available on host; scan performed with ripgrep over ALL blobs extracted from full git history (`git rev-list --objects --all` + `git cat-file`), covering every file version ever committed, not just HEAD.
- Pattern classes scanned:
  - Token prefixes: `ghp_`, `gho_`, `ghu_`, `github_pat_`, `xox[baprs]-`, `AKIA`, `AIza`, bearer tokens
  - Keyword proximity: api_key, secret, token, password, passwd, credential, private_key, `BEGIN ... PRIVATE`, aws_secret, client_secret (case-insensitive, context extracted)
  - High-entropy: hex strings >= 32 chars, base64-ish strings >= 40 chars
  - File indicators: .env, id_rsa, .pem, cert, ssh references
- Full file inventory of all paths ever present in history eyeballed: app.js, puzzle.js, index.html, style.css, manifest.json, service-worker.js, icons/, validate.sh, verify.js, verify-summary.sh, validate.yml, README.md, sudoku.py, test_sudoku.py, mp25/mp26 intake proofs.

## Results

- Token-prefix scan: 0 hits.
- High-entropy hex/base64 scan: 0 hits.
- Keyword scan: only benign matches — the word "token(s)" inside validate.sh referring to CSS color-scheme tokens (`light`, `only`), clearly not credentials.
- File indicator scan: 0 hits. No .env, no keys, no certs in any revision.
- File inventory: source files, CI, tests and intake proofs only — nothing anomalous.

## Verdict

ZERO HITS. History is clean. Proceeding with visibility change per MP-27 pitch mandatory ordering.
