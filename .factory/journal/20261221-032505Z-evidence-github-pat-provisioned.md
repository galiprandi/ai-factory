# Evidence: GitHub PAT provisioned for MP-11

A fine-grained personal access token was provisioned for the MP-11 real-evidence phase:

- Name: `ai-factory`, expiration 30 days (2027-01-20)
- Scope: repository `galiprandi/sudoku` only — Contents read/write, Pull requests read/write (plus automatic read-only Metadata)
- Storage: sops+age encrypted at `~/secrets/ai-factory-github-pat` (mode 600), roundtrip-verified; no plaintext copy persists anywhere
- Live verification: authenticated API call against `galiprandi/sudoku` succeeded

Provisioning path note: PAT creation is impossible via API/`gh` (GitHub restriction, deliberate). The token was created through browser automation using the user's own logged-in GitHub web session, with the user's explicit direction. The runtime adapter never depends on this path — it only reads the encrypted secret.
