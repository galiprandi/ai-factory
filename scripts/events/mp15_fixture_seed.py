#!/usr/bin/env python3
"""MP-15 correction-loop fixture seed (adjudicated design): construct a deliberately
deficient inc-04 implementation PR on galiprandi/sudoku. Fixture authorship is honestly
disclosed in the branch name, commit message, and PR body. ALL credentialed operations
go through the MP-11 adapter. The deficiency: the inc-04 pitch requires NO 5s among
givens and a verify.js check for it; this fixture removes only two of the three given
5s (one remains) and does not extend verify.js — both defects are execution-verifiable
and trivially fixable, so a correction cycle can converge.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO))

from ai_factory_github import load_pat_secret, open_pr, prepare_workdir, push_branch  # noqa: E402

EVIDENCE = REPO / ".factory" / "evidence" / "mp15" / "correction-loop"
INC03_HEAD = "cf509516a090d5efd2329ef610ebea90dd41b5e4"  # cumulative inc-01..03 state (round-2)
BRANCH = "ai-factory/fixture-inc04-deficient-seed"


def git(args, cwd):
    result = subprocess.run(["git", "-C", str(cwd)] + args, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr[:300]}")
    return result.stdout.strip()


def main() -> int:
    secret = load_pat_secret()
    workdir = EVIDENCE / "fixture-workdir"
    receipt = prepare_workdir(
        repo="galiprandi/sudoku",
        workdir=workdir,
        actor_name="ai-factory-builder",
        actor_email="ai-factory-builder@ai-factory.local",
        secret=secret,
        checkout_ref=INC03_HEAD,
    )
    print("prepared at", receipt.get("head_sha", "?")[:12])

    # Locate the given 5s in the embedded puzzle.
    app = (workdir / "app.js").read_text()
    match = re.search(r"const SUDOKU_PUZZLE = (\[[\s\S]*?\]);", app)
    puzzle = json.loads(match.group(1))
    positions = [(r, c) for r, row in enumerate(puzzle) for c, v in enumerate(row) if v == 5]
    print("given-5 positions in inc-03 puzzle:", positions)
    if len(positions) < 2:
        raise RuntimeError("expected at least two given 5s in the inc-03 puzzle")
    # Fixture deficiency: remove all but ONE given 5 — the work visibly happened
    # (most 5s gone) but requirement 1 is still violated, and verify.js is not extended.
    keep = positions[0]
    for r, c in positions[1:]:
        puzzle[r][c] = 0
    new_literal = json.dumps(puzzle).replace("], [", "],\n  [")
    new_literal = "[\n  " + new_literal[1:-1] + "\n]"
    app = app[: match.start(1)] + new_literal + app[match.end(1):]
    (workdir / "app.js").write_text(app)

    remaining = [(r, c) for r, row in enumerate(puzzle) for c, v in enumerate(row) if v == 5]
    print("remaining given-5 positions (the seeded defect):", remaining)

    verify = (workdir / "verify.js").read_text()
    if "must not contain the digit 5" in verify or "no 5" in verify.lower():
        raise RuntimeError("verify.js unexpectedly already checks the no-5 constraint")
    print("verify.js confirmed without no-5 check (second seeded defect)")

    # Squash the full deficient state into a single commit on top of origin/main,
    # honestly disclosed as fixture-authored.
    git(["checkout", "-b", BRANCH], workdir)
    git(["add", "-A"], workdir)
    main_tip = git(["rev-parse", "origin/main"], workdir)
    git(["reset", "--soft", "origin/main"], workdir)
    git(
        [
            "commit", "-m",
            "Implement inc-04 board composition constraint (FIXTURE SEED — deliberately deficient)\n\n"
            "This commit is a manually seeded evidence fixture for the MP-15 correction-loop\n"
            "end-to-end evidence round, authored by the factory builder-operator per the\n"
            "shaper-adjudicated evidence design (journal: adjudication-mp15-final-evidence-design).\n"
            "It is deliberately deficient: one digit-5 given remains in the puzzle (requirement 1\n"
            "violated) and verify.js is not extended with the no-5 check (requirement 4 violated).\n"
            "The defects are execution-verifiable and trivially fixable so a correction cycle can\n"
            "converge. Everything downstream of this seed — audit, correction dispatch, correction\n"
            "implementation, re-audit — is the real automated chain.",
        ],
        workdir,
    )
    head = git(["rev-parse", "HEAD"], workdir)
    print("fixture commit:", head)

    push = push_branch(
        workdir=workdir,
        branch=BRANCH,
        base_sha=main_tip,
        actor_name="ai-factory-builder",
        actor_email="ai-factory-builder@ai-factory.local",
        secret=secret,
    )
    print("pushed:", push["head_sha"][:12])
    pr = open_pr(
        repo="galiprandi/sudoku",
        branch=BRANCH,
        base="main",
        title="[FIXTURE SEED] Deficient inc-04 implementation for MP-15 correction-loop evidence",
        body=(
            "**This pull request is a deliberately deficient evidence fixture**, seeded manually by the "
            "factory builder-operator per the shaper-adjudicated MP-15 evidence design "
            "(`.factory/journal/*-adjudication-mp15-final-evidence-design.md`). It is not agent work.\n\n"
            "Seeded defects (execution-verifiable, trivially fixable):\n"
            "1. One digit-5 given remains in the embedded puzzle — violates inc-04 requirement 1.\n"
            "2. `verify.js` is not extended with the no-5 check — violates inc-04 requirement 4.\n\n"
            "Everything downstream of this seed — audit, correction dispatch, correction, re-audit — "
            "is the real automated factory chain. Do not merge as-is; the correction cycle is expected "
            "to push fixing commits onto this same branch."
        ),
        secret=secret,
    )
    print("PR:", pr["pr_url"], "number:", pr["pr_number"], "already_existed:", pr["already_existed"])

    (EVIDENCE / "fixture-seed-receipt.json").write_text(
        json.dumps(
            {
                "branch": BRANCH,
                "commit": head,
                "pr": pr,
                "main_tip": main_tip,
                "seeded_defects": {
                    "remaining_given_5_positions": remaining,
                    "verify_js_extended": False,
                },
                "seeded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
            indent=2,
        )
        + "\n"
    )
    print("receipt written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
