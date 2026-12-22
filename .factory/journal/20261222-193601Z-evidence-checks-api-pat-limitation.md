# Evidence: Checks API is unreachable for fine-grained PATs — adapter must read workflow runs

Live verification: GitHub's Checks endpoints (check runs/suites) document support only for GitHub App tokens — fine-grained PATs cannot use them at all, and no "Checks" permission exists in the fine-grained PAT UI. The MP-16/17 adapter implementation reads check-runs, which is why live check-reading 403s with the factory PAT.

Resolution path verified live: the Actions workflow-runs API (`/actions/runs` — status/conclusion per commit, job logs) IS readable with Actions:read on a fine-grained PAT. The PAT was extended with Actions:read by the user and verified returning validate workflow runs with conclusions for galiprandi/sudoku.

Consequence: adapter check-consumption must be re-implemented over the workflow-runs API (plus conservative degradation rules unchanged). This correction and the auditor's F3 dedup/terminality robustness defect are the two prerequisites before MP-18 — candidate for a small combined hardening pitch.
