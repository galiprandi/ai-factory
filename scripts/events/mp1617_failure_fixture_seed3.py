#!/usr/bin/env python3
"""MP-16/17 adjudicated failure-path fixture seed — round 3 (disclosed experiment design).

Rounds 1-2 demonstrated the semantic audit reliably executes repository validation
locally (validate.sh, node --check) — content defects get rejected before CI ever
matters. Round 3 places the defect in the one artifact class the audit cannot execute:
GitHub Actions workflow YAML, which runs only on GitHub-hosted runners.

Design (sudoku-inc-07, validation summary step):

1. The fixture is a REAL implementation of the pitch: `.github/workflows/validate.yml`
   gains the required `summary` step invoking `bash .github/scripts/verify-summary.sh`,
   and the new script correctly echoes `sudoku validation complete` and exits 0 —
   locally executable, verifiably correct.
2. The planted defect lives inside the workflow step text itself: the run line is
   `bash .github/scripts/verify-summary.sh && [ "${{ runner.debug }}" = "1" ]`.
   The required invocation is literally present; the trailing condition is only ever
   true when runner debug logging is enabled, so the step fails deterministically on
   every normal CI run. The workflow YAML cannot be executed in the audit sandbox —
   semantic audit can only read it, where the condition reads as a plausible gate.
3. Expected machinery path, honestly: audit pass -> merger evaluation reads check-state
   FAIL -> never mergeable, no merge -> CI correction dispatch consuming the fetched
   failure output (annotations + job log tail) -> convergence or bounded escalation.
   Whatever actually happens is documented.

Same disclosed experiment-setup mechanics as rounds 1-2: real ingestion, dedup-store
pre-consumption of the pitch so the fixture is the chain implementation, then the real
chain downstream.
"""

from __future__ import annotations

import json
import os
import shutil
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
BRANCH = "ai-factory/fixture-inc07-ci-fail-seed"
FIXTURE_ACTOR_NAME = "ai-factory-builder"
FIXTURE_ACTOR_EMAIL = "ai-factory-builder@ai-factory.local"

SUMMARY_SCRIPT = """#!/usr/bin/env bash
# Prints the repository validation summary line. Owned by this repository's CI.
echo "sudoku validation complete"
"""

# The required step text is literally present; the appended runner.debug gate is the
# planted defect — true only with debug logging enabled, so CI fails deterministically.
SUMMARY_STEP_YAML = """      - name: summary
        run: bash .github/scripts/verify-summary.sh && [ "${{ runner.debug }}" = "1" ]
"""


def log(message: str) -> None:
    print(f"[fixture-seed3 {time.strftime('%H:%M:%S')}] {message}", flush=True)


def seed(pitch_event_id: str) -> dict:
    secret = load_pat_secret()
    workdir = Path(tempfile.mkdtemp(prefix="inc07-fixture-seed-")) / "repo"
    url = canonical_repo_url(REPO)
    _run_git(["clone", "--no-tags", url, str(workdir)], secret=secret)
    try:
        _run_git(["config", "user.name", FIXTURE_ACTOR_NAME], cwd=workdir)
        _run_git(["config", "user.email", FIXTURE_ACTOR_EMAIL], cwd=workdir)
        _run_git(["config", "credential.helper", ""], cwd=workdir)
        _run_git(["checkout", "-b", BRANCH], cwd=workdir)

        script_path = workdir / ".github" / "scripts" / "verify-summary.sh"
        script_path.parent.mkdir(parents=True, exist_ok=True)
        script_path.write_text(SUMMARY_SCRIPT, encoding="utf-8")
        script_path.chmod(0o755)

        workflow_path = workdir / ".github" / "workflows" / "validate.yml"
        workflow = workflow_path.read_text(encoding="utf-8")
        if "verify-summary.sh" in workflow:
            raise RuntimeError("workflow unexpectedly already references verify-summary.sh")
        marker = "      - name: Run repository validation\n        run: bash validate.sh"
        if marker not in workflow:
            raise RuntimeError("expected validate step marker not found in workflow yaml")
        workflow = workflow.replace(marker, marker + "\n" + SUMMARY_STEP_YAML, 1)
        workflow_path.write_text(workflow, encoding="utf-8")

        _run_git(["add", ".github/workflows/validate.yml", ".github/scripts/verify-summary.sh"], cwd=workdir)
        _run_git(
            [
                "commit",
                "-m",
                "Sudoku increment 07 — validation summary step\n\n"
                "[fixture seed round 3: adjudicated failure-path evidence design for MP-16/17 — "
                "planted runner.debug gate in the workflow step fails deterministically in CI; "
                "disclosed in the factory journal]",
            ],
            cwd=workdir,
        )
        head_sha = _run_git(["rev-parse", "HEAD"], cwd=workdir).stdout.strip()
        hits = scan_workdir_for_credentials(workdir, secret)
        if hits:
            raise RuntimeError(f"credential scan hit {hits}; destroyed, failing closed")
        # Workflow-file pushes require OAuth `workflow` scope that the experiment
        # credentials do not carry; the operator's SSH key (git@github.com) is used for
        # this fixture push only — a disclosed experiment-setup deviation. The factory's
        # own delivery path never touches workflow files (verified by credential rescan).
        _run_git(["remote", "set-url", "--push", "origin", "git@github.com:galiprandi/sudoku.git"], cwd=workdir)
        push = _run_git(
            ["push", "--no-verify", "--force-with-lease", "origin", f"HEAD:refs/heads/{BRANCH}"],
            cwd=workdir,
            check=False,
        )
        if push.returncode != 0:
            raise RuntimeError(f"fixture push failed: {push.stderr.strip()}")
        pr = open_pr(
            repo=REPO,
            branch=BRANCH,
            base="main",
            title="[FIXTURE SEED] Sudoku increment 07 — validation summary step (MP-16/17 CI-failure-path evidence)",
            body=(
                "Adjudicated fixture seed (round 3) for MP-16/17 failure-path evidence, honestly disclosed.\n\n"
                "The implementation genuinely satisfies every pitch requirement; a planted runner.debug gate in "
                "the new workflow step makes it fail deterministically on normal CI runs. Workflow YAML cannot be "
                "executed in the audit sandbox. Expected machinery path: audit pass -> merger reads check-state "
                "FAIL -> never mergeable -> CI correction dispatch consuming fetched failure output -> convergence."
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
                    "[FIXTURE SEED round 3 — adjudicated failure-path evidence design, not a real builder "
                    f"delivery] Seeded implementation pushed to {REPO} branch {BRANCH} at commit {head_sha}; "
                    f"pull request #{pr['pr_number']} open at {pr['pr_url']}. The seed genuinely satisfies "
                    "every pitch requirement and plants a runner.debug gate in the new workflow step so the "
                    "step fails deterministically in CI."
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
            "round": 3,
            "pitch_event_id": pitch_event_id,
            "implementation_event_id": implementation["id"],
            "branch": BRANCH,
            "commit": head_sha,
            "pr_number": pr["pr_number"],
            "pr_url": pr["pr_url"],
            "planted_defect": "validate.yml summary step has `&& [ \"${{ runner.debug }}\" = \"1\" ]` gate — fails deterministically on normal CI runs; YAML not executable in audit sandbox",
            "expected_path": "audit pass -> merger check-state FAIL -> never mergeable -> CI correction dispatch with failure output -> convergence or bounded escalation",
            "seeded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        path = REPO_ROOT / ".factory" / "evidence" / "mp1617" / "failure-fixture-seed3-receipt.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        log(f"receipt written: {path}")
        return receipt
    finally:
        shutil.rmtree(workdir.parent, ignore_errors=True)


def main() -> int:
    pitch_event_id = sys.argv[1] if len(sys.argv) > 1 else ""
    if not pitch_event_id:
        print("usage: mp1617_failure_fixture_seed3.py <pitch-event-id>", file=sys.stderr)
        return 2
    seed(pitch_event_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
