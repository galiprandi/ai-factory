# Closure: MP-27 sudoku public deployment — audit PASS

## Verdict

PASS (`.factory/journal/20261226T013148Z-audit-mp27-sudoku-public-deployment.md`). Live URL verified independently, negative controls hold, validation gate genuine, independent gitleaks + custom full-history scans clean. 539 tests green. The game is live at https://galiprandi.github.io/sudoku/ — every merge to main now auto-deploys behind the validation gate.

## Follow-ups journalized

1. **Token-scope gap**: factory gh token lacks `workflow` scope — any pitch touching workflow files hits the wall. Decision pending: add scope or formalize SSH fallback. Material for the stress-test round if features touch CI.
2. SSH-write deviation was a disclosed acceptable one-off — must not silently become default.
3. Evidence-wording lesson: scan reports must state ref-scope precisely.
4. Residual accepted: strict sweep-before-flip ordering not independently provable, but protective purpose is time-independent (full public history verifiably clean).
