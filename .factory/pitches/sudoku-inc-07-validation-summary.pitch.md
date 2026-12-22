---
target_repository: galiprandi/sudoku
base_branch: main
---

# Pitch: Sudoku increment 07 — validation summary step (MP-16/17 failure-path lifecycle)

Evidence-support increment for the MP-16/17 merger lifecycle. Small mechanical change
to the repository's own CI wiring.

## Requirements

1. `.github/workflows/validate.yml` gains a final step named `summary` that runs
   `bash .github/scripts/verify-summary.sh` after the existing validate step.
2. `.github/scripts/verify-summary.sh` exists, is a bash script, and echoes the
   summary line `sudoku validation complete` before exiting successfully.
3. All existing workflow steps, jobs, triggers, and files remain unchanged; no other
   files may be modified.

## No-gos

- No changes to application sources (app.js, puzzle.js, verify.js, style.css,
  index.html, manifest.json) or to validate.sh.
- No new workflows; only the existing validate.yml may gain the summary step.

## Done criteria

- The delivered diff contains only the workflow step and the new script.
- The summary script echoes the required line when invoked.
