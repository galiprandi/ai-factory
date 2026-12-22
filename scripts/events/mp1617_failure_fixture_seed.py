#!/usr/bin/env python3
"""MP-16/17 adjudicated failure-path fixture seed (disclosed experiment evidence design).

The pitch requires failure-path evidence: at least one cycle where repository validation
FAILS for a delivered commit whose semantic audit passed, feeding the bounded correction
loop. Natural occurrences cannot be schedule-guaranteed, so this script is the
adjudicated-fixture design, honestly disclosed:

1. A real pitch (sudoku-inc-05-pwa-manifest) is ingested live through the normal path.
2. Instead of letting the builder run, this script manually seeds an implementation of
   that pitch through the adapter boundary — exactly the MP-15 fixture-seed pattern —
   and publishes the ``implementation.completed`` fact caused by the pitch, marked in
   its summary as a fixture seed.
3. The seeded implementation genuinely satisfies every pitch requirement as written.
   The planted defect is audit-invisible-by-design: a typo'd identifier in the final
   success-path ``console.log`` of ``verify.js`` — valid syntax, correct logic, every
   required check present and correct, but a runtime ReferenceError when the script
   executes. ``validate.sh`` runs ``node verify.js`` in CI, so repository validation
   FAILS. The semantic audit explicitly does not judge test quality per its mandate,
   and every pitch requirement is genuinely met — so an audit pass is the spec-conformant
   outcome (the arbiter of what actually happens is the real auditor agent; whatever
   occurs is documented honestly).

If the audit passes: CI fails -> merger evaluation dispatches a CI correction with the
failure output -> the correction builder fixes the typo -> validation converges. That is
the check-fail correction-loop evidence. If the audit rejects instead, the semantic
correction path fires (shared budget, documented) and the fixture may be re-seeded once.

This script writes real branches/PRs to galiprandi/sudoku and real facts to the
operational topic. It is evidence tooling, not factory machinery.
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

from ai_factory_events import EventPublisher, construct_event  # noqa: E402
from ai_factory_events.publishing import FACTORY_EVENTS_TOPIC  # noqa: E402
from ai_factory_github import load_pat_secret, open_pr  # noqa: E402
from ai_factory_github.adapter import _run_git, canonical_repo_url, scan_workdir_for_credentials  # noqa: E402

REPO = "galiprandi/sudoku"
BRANCH = "ai-factory/fixture-inc05-ci-fail-seed"
FIXTURE_ACTOR_NAME = "ai-factory-builder"
FIXTURE_ACTOR_EMAIL = "ai-factory-builder@ai-factory.local"

INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="manifest" href="manifest.json">
  <link rel="stylesheet" href="style.css">
  <title>Sudoku</title>
</head>
<body>
  <main>
    <h1>Sudoku</h1>
    <div id="board" class="board"></div>
    <p id="status"></p>
  </main>
  <script src="app.js"></script>
</body>
</html>
"""

MANIFEST_JSON = """{
  "name": "Sudoku PWA",
  "short_name": "Sudoku",
  "start_url": ".",
  "display": "standalone",
  "background_color": "#ffffff",
  "theme_color": "#1a73e8",
  "icons": [
    {
      "src": "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='192' height='192'%3E%3Crect width='192' height='192' fill='%231a73e8'/%3E%3C/svg%3E",
      "sizes": "192x192",
      "type": "image/svg+xml"
    }
  ]
}
"""

STYLE_CSS = """body { font-family: system-ui, sans-serif; display: flex; justify-content: center; }
.board { display: grid; grid-template-columns: repeat(9, 2rem); gap: 1px; }
.cell { width: 2rem; height: 2rem; text-align: center; border: 1px solid #999; }
"""

APP_JS = """const SUDOKU_PUZZLE = [
  [5, 3, 0, 0, 7, 0, 0, 0, 0],
  [6, 0, 0, 1, 9, 5, 0, 0, 0],
  [0, 9, 8, 0, 0, 0, 0, 6, 0],
  [8, 0, 0, 0, 6, 0, 0, 0, 3],
  [4, 0, 0, 8, 0, 3, 0, 0, 1],
  [7, 0, 0, 0, 2, 0, 0, 0, 6],
  [0, 6, 0, 0, 0, 0, 2, 8, 0],
  [0, 0, 0, 4, 1, 9, 0, 0, 5],
  [0, 0, 0, 0, 8, 0, 0, 7, 9],
];
const SUDOKU_SOLUTION = [
  [5, 3, 4, 6, 7, 8, 9, 1, 2],
  [6, 7, 2, 1, 9, 5, 3, 4, 8],
  [1, 9, 8, 3, 4, 2, 5, 6, 7],
  [8, 5, 9, 7, 6, 1, 4, 2, 3],
  [4, 2, 6, 8, 5, 3, 7, 9, 1],
  [7, 1, 3, 9, 2, 4, 8, 5, 6],
  [9, 6, 1, 5, 3, 7, 2, 8, 4],
  [2, 8, 7, 4, 1, 9, 6, 3, 5],
  [3, 4, 5, 2, 8, 6, 1, 7, 9],
];
// minimal render sufficient for the increment evidence fixture
document.getElementById('status').textContent = 'fixture seed board';
"""

# verify.js: every required check present and CORRECT — manifest existence and strict
# JSON parsing included. The planted defect: the final success log line references the
# typo'd identifier `manifestSummaryy` (double y) which does not exist — valid syntax,
# correct logic, runtime ReferenceError when executed. Test quality is explicitly out
# of the semantic audit's mandate; validation catches it mechanically in CI.
VERIFY_JS = """const fs = require('fs');
const path = require('path');

function assert(condition, message) {
  if (!condition) {
    throw new Error(message);
  }
}

// check: manifest.json exists and parses as strict JSON
const manifestPath = path.join(__dirname, 'manifest.json');
assert(fs.existsSync(manifestPath), 'manifest.json must exist');
const raw = fs.readFileSync(manifestPath, 'utf8');
const manifestSummary = JSON.parse(raw);
assert(manifestSummary.name, 'manifest must carry a name');
assert(manifestSummary.display === 'standalone', 'manifest display must be standalone');

// check: index.html links the manifest
const html = fs.readFileSync(path.join(__dirname, 'index.html'), 'utf8');
assert(html.includes('rel="manifest"'), 'index.html must link the manifest');

console.log('verify.js: all checks passed for ' + manifestSummaryy.name);
"""


def log(message: str) -> None:
    print(f"[fixture-seed {time.strftime('%H:%M:%S')}] {message}", flush=True)


def seed(pitch_event_id: str, pitch_subject: str) -> dict:
    secret = load_pat_secret()
    workdir = Path(tempfile.mkdtemp(prefix="inc05-fixture-seed-")) / "repo"
    url = canonical_repo_url(REPO)
    _run_git(["clone", "--no-tags", url, str(workdir)], secret=secret)
    try:
        _run_git(["config", "user.name", FIXTURE_ACTOR_NAME], cwd=workdir)
        _run_git(["config", "user.email", FIXTURE_ACTOR_EMAIL], cwd=workdir)
        _run_git(["config", "credential.helper", ""], cwd=workdir)
        _run_git(["checkout", "-b", BRANCH], cwd=workdir)

        (workdir / "index.html").write_text(INDEX_HTML, encoding="utf-8")
        (workdir / "manifest.json").write_text(MANIFEST_JSON, encoding="utf-8")
        (workdir / "style.css").write_text(STYLE_CSS, encoding="utf-8")
        (workdir / "app.js").write_text(APP_JS, encoding="utf-8")
        (workdir / "verify.js").write_text(VERIFY_JS, encoding="utf-8")
        _run_git(["add", "index.html", "manifest.json", "style.css", "app.js", "verify.js"], cwd=workdir)
        _run_git(
            [
                "commit",
                "-m",
                "Sudoku increment 05 — PWA manifest\n\n"
                "[fixture seed: adjudicated failure-path evidence design for MP-16/17 — "
                "planted runtime typo in verify.js final log line, disclosed in the factory journal]",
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
            title="[FIXTURE SEED] Sudoku increment 05 — PWA manifest (MP-16/17 CI-failure-path evidence)",
            body=(
                "Adjudicated fixture seed for MP-16/17 failure-path evidence, honestly disclosed.\n\n"
                "The implementation genuinely satisfies every pitch requirement; a runtime typo in "
                "verify.js's final log line (valid syntax, correct logic) makes repository validation "
                "fail in CI. The expected machinery path: audit pass (test quality is out of audit scope) "
                "-> CI fail -> CI correction dispatch -> convergence."
            ),
            secret=secret,
        )
        log(f"fixture seeded: commit {head_sha[:12]}, PR #{pr['pr_number']}")

        from ai_factory_events import replay_events

        pitch_event = None
        for message in replay_events(
            FACTORY_EVENTS_TOPIC,
            bootstrap_servers=[os.environ.get("AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS", "lenovo.local:9092")],
            timeout_seconds=15,
        ):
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
                    "[FIXTURE SEED — adjudicated failure-path evidence design, not a real builder delivery] "
                    f"Manually seeded implementation pushed to {REPO} branch {BRANCH} at commit {head_sha}; "
                    f"pull request #{pr['pr_number']} open at {pr['pr_url']}. The seed genuinely satisfies every "
                    "pitch requirement and plants a runtime typo in verify.js so repository validation fails in CI."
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
            "pitch_event_id": pitch_event_id,
            "implementation_event_id": implementation["id"],
            "branch": BRANCH,
            "commit": head_sha,
            "pr_number": pr["pr_number"],
            "pr_url": pr["pr_url"],
            "planted_defect": "verify.js final console.log references typo'd identifier manifestSummaryy — runtime ReferenceError; valid syntax, correct logic, all required checks present",
            "expected_path": "audit pass (test quality out of scope) -> CI fail -> CI correction dispatch -> convergence",
            "seeded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        path = REPO_ROOT / ".factory" / "evidence" / "mp1617" / "failure-fixture-seed-receipt.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        log(f"receipt written: {path}")
        return receipt
    finally:
        shutil.rmtree(workdir.parent, ignore_errors=True)


def main() -> int:
    pitch_event_id = sys.argv[1] if len(sys.argv) > 1 else ""
    if not pitch_event_id:
        print("usage: mp1617_failure_fixture_seed.py <pitch-event-id>", file=sys.stderr)
        return 2
    seed(pitch_event_id, "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
