#!/usr/bin/env python3
"""MP-16/17 adjudicated failure-path fixture seed — round 2 (disclosed experiment design).

Round 1 (sudoku-inc-05 fixture) was rejected by the semantic audit on legitimate grounds:
the seed had replaced rather than preserved the cumulative inc-01..04 implementation. The
correction cycle converged and merged — genuine correction-loop evidence, but not the
check-failure flavor the pitch requires.

Round 2 design (sudoku-inc-06, same-digit highlighting):

1. The fixture is a REAL implementation of the pitch on top of current main — every
   requirement genuinely satisfied, all existing files preserved byte-for-byte except
   app.js and style.css, which the pitch legitimately modifies.
2. The planted defect exploits the asymmetry between the semantic audit's instruments
   and repository CI: the appended feature listener in app.js is left with an
   unterminated closing (`});` missing at end of file). ``node --check app.js`` —
   which validate.sh runs in CI — fails with "Unexpected end of input". ``node
   verify.js``, JSON validation, and every other validation stage pass. The defect is
   honest JavaScript reading, not a hidden condition: documented here, in the commit
   message, the PR body, and the implementation fact summary.
3. Expected machinery path, honestly: audit pass (the pitch's requirements are genuinely
   met and the defect is syntactic, in browser code the audit does not execute) ->
   merger evaluation reads check-state FAIL -> never mergeable, no merge ->
   CI correction dispatched with the fetched failure output -> convergence or budget
   exhaustion with escalation. Whatever actually happens is documented.

Same disclosed experiment-setup mechanics as round 1: the pitch is ingested through the
real ingestion API, then pre-consumed in the dispatcher dedup store so the fixture — not
a real builder — is the chain's implementation; everything downstream is the real chain.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT))

from ai_factory_events import EventPublisher, construct_event, replay_events  # noqa: E402
from ai_factory_events.publishing import FACTORY_EVENTS_TOPIC  # noqa: E402
from ai_factory_github import load_pat_secret, open_pr  # noqa: E402
from ai_factory_github.adapter import _run_git, canonical_repo_url, scan_workdir_for_credentials  # noqa: E402

REPO = "galiprandi/sudoku"
BRANCH = "ai-factory/fixture-inc06-ci-fail-seed"
FIXTURE_ACTOR_NAME = "ai-factory-builder"
FIXTURE_ACTOR_EMAIL = "ai-factory-builder@ai-factory.local"

# Feature code appended to app.js. The planted defect: the final `});` closing the
# addEventListener call is intentionally omitted — the file ends mid-expression.
# `node --check` fails; every other validation stage passes. Disclosed fixture design.
FEATURE_SNIPPET = '''
boardElement.addEventListener("focusin", (event) => {
    const target = event.target;
    if (!(target instanceof HTMLElement) || !target.classList.contains("cell")) {
        return;
    }
    const selectedValue = (target.textContent || "").trim();
    cells.forEach((cell) => {
        const match = selectedValue !== "" && (cell.textContent || "").trim() === selectedValue;
        cell.classList.toggle("cell--same-value", match);
    });
'''

STYLE_SNIPPET = """
.cell--same-value {
    background: #dbeafe;
}
"""


def log(message: str) -> None:
    print(f"[fixture-seed2 {time.strftime('%H:%M:%S')}] {message}", flush=True)


def seed(pitch_event_id: str) -> dict:
    secret = load_pat_secret()
    workdir = Path(tempfile.mkdtemp(prefix="inc06-fixture-seed-")) / "repo"
    url = canonical_repo_url(REPO)
    _run_git(["clone", "--no-tags", url, str(workdir)], secret=secret)
    try:
        _run_git(["config", "user.name", FIXTURE_ACTOR_NAME], cwd=workdir)
        _run_git(["config", "user.email", FIXTURE_ACTOR_EMAIL], cwd=workdir)
        _run_git(["config", "credential.helper", ""], cwd=workdir)
        _run_git(["checkout", "-b", BRANCH], cwd=workdir)

        app_path = workdir / "app.js"
        app_path.write_text(app_path.read_text(encoding="utf-8") + FEATURE_SNIPPET, encoding="utf-8")
        style_path = workdir / "style.css"
        style_path.write_text(style_path.read_text(encoding="utf-8") + STYLE_SNIPPET, encoding="utf-8")

        _run_git(["add", "app.js", "style.css"], cwd=workdir)
        _run_git(
            [
                "commit",
                "-m",
                "Sudoku increment 06 — same-digit highlighting\n\n"
                "[fixture seed round 2: adjudicated failure-path evidence design for MP-16/17 — "
                "planted unterminated listener at end of app.js fails `node --check` in CI; "
                "disclosed in the factory journal]",
            ],
            cwd=workdir,
        )
        head_sha = _run_git(["rev-parse", "HEAD"], cwd=workdir).stdout.strip()
        hits = scan_workdir_for_credentials(workdir, secret)
        if hits:
            raise RuntimeError(f"credential scan hit {hits}; destroyed, failing closed")
        push = _run_git(
            ["push", "--no-verify", "--force-with-lease", "origin", f"HEAD:refs/heads/{BRANCH}"],
            cwd=workdir,
            secret=secret,
            check=False,
        )
        if push.returncode != 0:
            raise RuntimeError(f"fixture push failed: {secret.redact(push.stderr.strip())}")
        pr = open_pr(
            repo=REPO,
            branch=BRANCH,
            base="main",
            title="[FIXTURE SEED] Sudoku increment 06 — same-digit highlight (MP-16/17 CI-failure-path evidence)",
            body=(
                "Adjudicated fixture seed (round 2) for MP-16/17 failure-path evidence, honestly disclosed.\n\n"
                "The implementation genuinely satisfies every pitch requirement; a planted unterminated "
                "addEventListener at the end of app.js fails `node --check` in repository CI while all other "
                "validation stages pass. Expected machinery path: audit pass -> merger reads check-state FAIL "
                "-> never mergeable -> CI correction dispatch consuming the fetched failure output -> convergence."
            ),
            secret=secret,
        )
        log(f"fixture seeded: commit {head_sha[:12]}, PR #{pr['pr_number']}")

        pitch_event = None
        bootstrap = os.environ.get("AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS", "lenovo.local:9092")
        for message in replay_events(FACTORY_EVENTS_TOPIC, bootstrap_servers=[bootstrap], timeout_seconds=15):
            if isinstance(message.document, dict) and message.document.get("id") == pitch_event_id:
                pitch_event = message.document
                break
        if pitch_event is None:
            raise RuntimeError(f"pitch event {pitch_event_id} not found on the bus")

        publisher = EventPublisher(topic=FACTORY_EVENTS_TOPIC)
        implementation = construct_event(
            type="ai_factory.implementation.completed.v1",
            source="urn:ai-factory:producer:actor-runtime",
            actor="urn:ai-factory:actor:builder.devin",
            caused_by=pitch_event,
            subject=f"implementation/{pitch_event_id}",
            data={
                "outcome": "completed",
                "summary": (
                    "[FIXTURE SEED round 2 — adjudicated failure-path evidence design, not a real builder "
                    f"delivery] Seeded implementation pushed to {REPO} branch {BRANCH} at commit {head_sha}; "
                    f"pull request #{pr['pr_number']} open at {pr['pr_url']}. The seed genuinely satisfies "
                    "every pitch requirement and plants an unterminated listener in app.js so `node --check` "
                    "fails in repository CI."
                ),
                "repository": REPO,
                "branch": BRANCH,
                "commit": head_sha,
            },
        )
        metadata = publisher.publish(implementation)
        publisher.close()
        log(f"implementation.completed fixture fact published: {implementation['id']} at offset {metadata.offset}")
        receipt = {
            "schema_version": 1,
            "adjudicated_fixture": True,
            "round": 2,
            "pitch_event_id": pitch_event_id,
            "implementation_event_id": implementation["id"],
            "branch": BRANCH,
            "commit": head_sha,
            "pr_number": pr["pr_number"],
            "pr_url": pr["pr_url"],
            "planted_defect": "app.js appended focusin listener left unterminated (missing final `});`) — node --check fails in CI; verify.js, JSON, all other stages pass",
            "expected_path": "audit pass -> merger check-state FAIL -> never mergeable -> CI correction dispatch with failure output -> convergence or bounded escalation",
            "seeded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        path = REPO_ROOT / ".factory" / "evidence" / "mp1617" / "failure-fixture-seed2-receipt.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        log(f"receipt written: {path}")
        return receipt
    finally:
        shutil.rmtree(workdir.parent, ignore_errors=True)


def main() -> int:
    pitch_event_id = sys.argv[1] if len(sys.argv) > 1 else ""
    if not pitch_event_id:
        print("usage: mp1617_failure_fixture_seed2.py <pitch-event-id>", file=sys.stderr)
        return 2
    seed(pitch_event_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
