# Decision: MP-27 shaping round — sudoku public deployment on GitHub Pages

## Context

User asked where to try sudoku online — answer: nowhere, it was never deployed. Shaping round for public deployment. Facts verified: sudoku repo is private with token admin access; static PWA at repo root (no build step); existing validate.yml CI; ai-factory public evidence links to sudoku PRs nobody can open.

## Validated decisions

1. **Sudoku goes public**: aligns experiment evidence with the public philosophy (audit links become openable), enables Pages without plan dependency. Requires pre-publication credential scan of full history — once public, history is exposed forever.
2. **Traditional MP construction** (builder subagent), NOT the intake chain. User decision despite shaper's recommendation of chain-first-real-work; the chain's first real work item remains open for a future bet.
3. **Builder authorized to mutate repo settings via API**: first time an experiment builder modifies repository configuration rather than only pushing code — authorized explicitly for this pitch: make sudoku public + enable Pages with Actions source. Journalized as a scoped precedent, not a general permission.
4. **Actions-based deployment** (modern path): real code delivered — deploy workflow gated by validation, post-deploy verification. Not bare branch-pages.

## Implications

Shaping proceeds to pitch MP-27. Note: this MP's artifacts live mostly in the TARGET repo (sudoku), not the factory — a first; the audit must verify target-repo state and live deployment empirically.
