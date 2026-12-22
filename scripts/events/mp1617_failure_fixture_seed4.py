#!/usr/bin/env python3
"""MP-16/17 adjudicated failure-path fixture seed — round 4 (disclosed experiment design).

Rounds 1-3 established that the semantic audit is effectively un-foolable: it reads the
diff against literal requirements AND executes repository validation locally — every
content-level defect was legitimately rejected (itself strong machinery evidence).

Round 4 removes the need for audit-invisibility entirely: the implementation is fully
correct, and the CI failure is induced EXTERNALLY — the workflow run on the seeded PR
is cancelled mid-flight (`gh run cancel`), producing check conclusion `cancelled`,
classified fail. This honestly simulates the CI-infrastructure-flake class the pitch
explicitly anticipates ("CI minutes and workflow reliability are external
dependencies"). The induced cancellation is disclosed here, in the PR body, and in the
implementation fact summary.

Expected machinery path: audit pass (the diff is genuinely clean) -> merger evaluation
reads check-state FAIL (cancelled) -> never mergeable -> CI correction dispatch
consuming fetched failure output -> the correction redelivers -> fresh CI run converges
-> merge. Whatever actually happens is documented.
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
BRANCH = "ai-factory/fixture-inc08-ci-flake-seed"
FIXTURE_ACTOR_NAME = "ai-factory-builder"
FIXTURE_ACTOR_EMAIL = "ai-factory-builder@ai-factory.local"

STYLE_HEADER = "/* Sudoku board styles — maintained by the AI factory lifecycle */\n"


def log(message: str) -> None:
    print(f"[fixture-seed4 {time.strftime('%H:%M:%S')}] {message}", flush=True)


def seed(pitch_event_id: str) -> dict:
    secret = load_pat_secret()
    workdir = Path(tempfile.mkdtemp(prefix="inc08-fixture-seed-")) / "repo"
    url = canonical_repo_url(REPO)
    _run_git(["clone", "--no-tags", url, str(workdir)], secret=secret)
    try:
        _run_git(["config", "user.name", FIXTURE_ACTOR_NAME], cwd=workdir)
        _run_git(["config", "user.email", FIXTURE_ACTOR_EMAIL], cwd=workdir)
        _run_git(["config", "credential.helper", ""], cwd=workdir)
        _run_git(["checkout", "-b", BRANCH], cwd=workdir)

        style_path = workdir / "style.css"
        style_path.write_text(STYLE_HEADER + style_path.read_text(encoding="utf-8"), encoding="utf-8")

        _run_git(["add", "style.css"], cwd=workdir)
        _run_git(
            [
                "commit",
                "-m",
                "Sudoku increment 08 — stylesheet header comment\n\n"
                "[fixture seed round 4: adjudicated failure-path evidence design for MP-16/17 — "
                "implementation is fully correct; the CI failure is induced externally by cancelling "
                "the workflow run mid-flight (disclosed induced-flake design)]",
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
            title="[FIXTURE SEED] Sudoku increment 08 — style header (MP-16/17 induced-flake evidence)",
            body=(
                "Adjudicated fixture seed (round 4) for MP-16/17 failure-path evidence, honestly disclosed.\n\n"
                "The implementation is fully correct; the CI failure is induced externally by cancelling the "
                "workflow run mid-flight (conclusion `cancelled` -> classified fail). Expected machinery path: "
                "audit pass -> merger reads check-state FAIL -> never mergeable -> CI correction dispatch "
                "consuming fetched failure output -> convergence on redelivery."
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
                    "[FIXTURE SEED round 4 — adjudicated induced-flake evidence design, not a real builder "
                    f"delivery] Seeded implementation pushed to {REPO} branch {BRANCH} at commit {head_sha}; "
                    f"pull request #{pr['pr_number']} open at {pr['pr_url']}. The seed is fully correct; the CI "
                    "failure is induced externally by cancelling the workflow run mid-flight."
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
            "round": 4,
            "pitch_event_id": pitch_event_id,
            "implementation_event_id": implementation["id"],
            "branch": BRANCH,
            "commit": head_sha,
            "pr_number": pr["pr_number"],
            "pr_url": pr["pr_url"],
            "induced_failure": "workflow run cancelled mid-flight -> check_run conclusion 'cancelled' -> classified fail",
            "expected_path": "audit pass -> merger check-state FAIL -> never mergeable -> CI correction dispatch with failure output -> convergence on redelivery",
            "seeded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        path = REPO_ROOT / ".factory" / "evidence" / "mp1617" / "failure-fixture-seed4-receipt.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        log(f"receipt written: {path}")
        return receipt
    finally:
        shutil.rmtree(workdir.parent, ignore_errors=True)


def main() -> int:
    pitch_event_id = sys.argv[1] if len(sys.argv) > 1 else ""
    if not pitch_event_id:
        print("usage: mp1617_failure_fixture_seed4.py <pitch-event-id>", file=sys.stderr)
        return 2
    seed(pitch_event_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
