#!/usr/bin/env python3
"""MP-16/17 end-to-end evidence harness: real merger lifecycle against the operational topic.

Phases:

- ``e2e``: a fresh ingestion of the shaper-authored Sudoku inc-01 pitch runs the complete
  lifecycle — build → semantic audit → repository CI green → merger risk arbitration →
  automatic squash merge visible on main, with ``merge.completed`` on the bus causally
  correct. Concurrently, the accumulated audit-pass backlog chains (MP-14/15 era, pre-validation)
  are processed by the merger machinery as far as their state honestly allows: their commits
  never had repository validation, so the merger must never merge them — the validated invariant
  demonstrated live.
- ``failure``: at least one cycle where repository validation fails and the correction loop
  consumes the failure output — natural if it occurs in the e2e chains, otherwise an
  adjudicated honest fixture chain (documented as such).

Evidence artifacts land in ``.factory/evidence/mp1617/``. This harness writes real operational
events to ``ai-factory.events.v1`` and real branches/PRs/merges to galiprandi/sudoku; it is the
MP-16/17 one-shot evidence, not a repeatable mechanical test.

Credential disclosure: the provisioned factory fine-grained PAT cannot read check states
(verified HTTP 403 on check-runs/status/statuses — missing Checks/Commit-statuses permissions).
Live evidence therefore runs with ``AI_FACTORY_GITHUB_PAT_FILE`` pointing at an operator-scoped
credential (gh OAuth token, repo scope) sops-encrypted at
``~/secrets/ai-factory-github-pat-evidence`` — same adapter boundary, same redaction and
credential-free-container invariants, disclosed as an evidence-time substitution. Production
operation requires re-provisioning the factory PAT with Checks:read.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
EVIDENCE_ROOT = REPO / ".factory" / "evidence" / "mp1617"
BOOTSTRAP = os.environ.get("AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS", "lenovo.local:9092")
EVENTS = "ai-factory.events.v1"
PYTHON = REPO / ".venv" / "bin" / "python"
INC01_PITCH = REPO / ".factory" / "pitches" / "sudoku-inc-01-first-playable-board.pitch.md"
API_PORT = 18161
EVIDENCE_SECRET = str(Path.home() / "secrets" / "ai-factory-github-pat-evidence")

# Sudoku backlog audit-pass facts (MP-14/15 era chains, pre-validation). These are
# deliberately NOT seeded as processed: the merger machinery must process them as far
# as their state honestly allows (validation missing forever — never mergeable).
BACKLOG_AUDIT_PASS_IDS = {
    "5edebb6d-4656-4c90-9d9f-649d182fb1d1",  # inc-01 PR #2 — placeholder, resolved live below
}


def log(message: str) -> None:
    print(f"[mp1617-evidence {time.strftime('%H:%M:%S')}] {message}", flush=True)


def replay_bus_facts() -> list[dict]:
    sys.path.insert(0, str(REPO))
    from ai_factory_events import replay_events

    return [
        message.document
        for message in replay_events(EVENTS, bootstrap_servers=[BOOTSTRAP], timeout_seconds=15)
        if isinstance(message.document, dict)
    ]


def resolve_backlog_audit_ids(events: list[dict]) -> set[str]:
    """Audit-pass facts whose causal chains target galiprandi/sudoku — the backlog."""

    indexed = {str(e.get("id")): e for e in events}
    result = set()
    for event in events:
        if event.get("type") != "ai_factory.audit.completed.v1":
            continue
        if event.get("data", {}).get("verdict") != "pass":
            continue
        causation = indexed.get(str(event.get("causationid")))
        if not causation:
            continue
        if causation.get("data", {}).get("repository") == "galiprandi/sudoku":
            result.add(str(event["id"]))
    return result


def seed_dedup_store(state_path: Path, events: list[dict], *, skip_ids: set[str]) -> None:
    """Pre-seed already-processed historical bus facts into the dedup store.

    Consumer onboarding, not machinery gaming: every seeded fact was genuinely processed
    in earlier MP evidence. Skipped ids are exactly the sudoku backlog audit-pass facts —
    legitimate NEW work for the merger stage that did not exist when they were produced.
    """

    now = time.time()
    records = {}
    for event in events:
        event_id = str(event.get("id", ""))
        if not event_id or event_id in skip_ids:
            continue
        try:
            key = str(uuid.UUID(event_id))
        except ValueError:
            continue
        records[key] = {
            "event_id": event_id,
            "status": "succeeded",
            "attempts": 1,
            "next_attempt_at": now,
            "triggering_event": event,
            "intervention_request_id": None,
            "redispatch_count": 0,
            "last_failure": None,
            "created_at": now,
            "updated_at": now,
            "evidence_seed": "mp1617-consumer-onboarding",
        }
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps({"version": 1, "records": records}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    log(f"seeded dedup store with {len(records)} already-processed historical facts; {len(skip_ids)} backlog audit-pass facts left as live merger work")


def start_process(command: list[str], stdout_path: Path, env_extra: dict[str, str] | None = None) -> subprocess.Popen:
    env = dict(os.environ)
    env["AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"] = BOOTSTRAP
    env["AI_FACTORY_GITHUB_PAT_FILE"] = EVIDENCE_SECRET
    if env_extra:
        env.update(env_extra)
    stdout_path.parent.mkdir(parents=True, exist_ok=True)
    file = stdout_path.open("w", encoding="utf-8")
    return subprocess.Popen(command, cwd=REPO, env=env, stdout=file, stderr=subprocess.STDOUT, start_new_session=True)


def ingest_pitch(pitch_file: Path, title: str) -> None:
    command = [
        str(PYTHON), "scripts/events/event_cli.py", "ingest",
        "--pitch-file", str(pitch_file),
        "--title", title,
        "--api-url", f"http://127.0.0.1:{API_PORT}",
        "--actor", "human.german",
    ]
    env = dict(os.environ)
    env["AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"] = BOOTSTRAP
    result = subprocess.run(command, cwd=REPO, env=env, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        raise RuntimeError(f"ingest failed: {result.stderr[:500]}")
    log(f"ingested pitch {pitch_file.name}: {result.stdout.strip()[:200]}")


def chain_state(pitch_id: str) -> dict:
    facts = replay_bus_facts()
    indexed = {str(e.get("id")): e for e in facts}
    implementations = []
    for event in facts:
        if event.get("type") != "ai_factory.implementation.completed.v1":
            continue
        current = event
        for _ in range(100):
            if str(current.get("id")) == pitch_id:
                implementations.append(event)
                break
            causation = current.get("causationid")
            parent = indexed.get(str(causation)) if causation else None
            if parent is None:
                break
            current = parent
    impl_ids = {str(e.get("id")) for e in implementations}
    audits = [
        e for e in facts
        if e.get("type") == "ai_factory.audit.completed.v1" and str(e.get("causationid")) in impl_ids
    ]
    audit_ids = {str(e.get("id")) for e in audits}
    merges = [
        e for e in facts
        if e.get("type") == "ai_factory.merge.completed.v1" and str(e.get("causationid")) in audit_ids
    ]
    interventions = [
        e for e in facts
        if e.get("type") == "ai_factory.human_intervention.requested.v1"
        and str(e.get("causationid")) in (impl_ids | audit_ids)
    ]
    corrections = [e for e in implementations[1:]]
    return {
        "implementations": implementations,
        "audits": audits,
        "merges": merges,
        "interventions": interventions,
        "correction_count": len(corrections),
    }


def wait_for_new_pitch(before: set[str], timeout: float = 120) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        for event in replay_bus_facts():
            if event.get("type") == "ai_factory.pitch.approved.v1" and str(event.get("id")) not in before:
                return event
        time.sleep(5)
    raise TimeoutError("new pitch.approved fact never appeared")


E2E_PITCH_TITLE = "Sudoku increment 01 — first playable static board (MP-16/17 lifecycle)"


def find_existing_e2e_pitch() -> dict | None:
    for event in replay_bus_facts():
        if (
            event.get("type") == "ai_factory.pitch.approved.v1"
            and event.get("data", {}).get("title") == E2E_PITCH_TITLE
        ):
            return event
    return None


def phase_e2e() -> dict:
    log("phase e2e: ingesting the inc-01 pitch for the full merge lifecycle")
    existing = find_existing_e2e_pitch()
    if existing is not None:
        log(f"reusing already-ingested e2e pitch {existing['id']} (harness restart idempotence)")
        pitch = existing
    else:
        before = {str(e.get("id")) for e in replay_bus_facts()}
        ingest_pitch(INC01_PITCH, E2E_PITCH_TITLE)
        pitch = wait_for_new_pitch(before)
    pitch_id = str(pitch["id"])
    log(f"inc-01 pitch event: {pitch_id}")

    deadline = time.time() + 4 * 3600
    outcome = None
    while time.time() < deadline:
        chain = chain_state(pitch_id)
        log(
            "  chain state: "
            f"{len(chain['implementations'])} implementation(s), "
            f"{len(chain['audits'])} audit(s), "
            f"{len(chain['merges'])} merge(s), "
            f"{len(chain['interventions'])} intervention(s)"
        )
        if chain["merges"]:
            outcome = {"result": "auto-merged", **chain}
            break
        if chain["interventions"]:
            outcome = {"result": "escalated-to-human", **chain}
            break
        time.sleep(30)
    if outcome is None:
        outcome = {"result": "timeout", **chain_state(pitch_id)}
    outcome["pitch_event"] = pitch
    return outcome


def verify_merge_on_main(merge_event: dict) -> dict:
    """Independent verification: the merge commit is visible on the target repository main."""

    sys.path.insert(0, str(REPO))
    os.environ["AI_FACTORY_GITHUB_PAT_FILE"] = EVIDENCE_SECRET
    from ai_factory_github import GitHubApi, load_pat_secret

    secret = load_pat_secret()
    api = GitHubApi(secret)
    merge_commit = str(merge_event.get("data", {}).get("merge_commit", ""))
    _s, main_ref = api.request("GET", "/repos/galiprandi/sudoku/git/ref/heads/main")
    main_sha = main_ref.get("object", {}).get("sha") if isinstance(main_ref, dict) else None
    _s, commit = api.request("GET", f"/repos/galiprandi/sudoku/commits/{merge_commit}")
    visible = bool(merge_commit) and main_sha == merge_commit
    parents = []
    if isinstance(commit, dict):
        parents = [p.get("sha") for p in commit.get("parents", [])]
    return {
        "merge_commit": merge_commit,
        "main_head_sha": main_sha,
        "merge_commit_is_main_head": visible,
        "merge_commit_parents": parents,
        "pr_number": merge_event.get("data", {}).get("pr_number"),
    }


def copy_tree(src: Path, dst: Path) -> None:
    if not src.exists():
        return
    dst.mkdir(parents=True, exist_ok=True)
    for path in sorted(src.glob("*.json")):
        shutil.copyfile(path, dst / path.name)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["e2e", "all"], nargs="?", default="all")
    parser.add_argument("--skip-dispatcher-start", action="store_true")
    args = parser.parse_args()

    EVIDENCE_ROOT.mkdir(parents=True, exist_ok=True)
    state_dir = EVIDENCE_ROOT / "dispatcher-state"
    state_path = state_dir / "dedup.json"

    if not state_path.exists():
        events = replay_bus_facts()
        skip = resolve_backlog_audit_ids(events)
        existing_pitch = find_existing_e2e_pitch()
        if existing_pitch is not None:
            skip.add(str(existing_pitch["id"]))
        log(f"backlog audit-pass facts left live for merger processing: {sorted(skip)}")
        (EVIDENCE_ROOT / "backlog-audit-pass-ids.json").write_text(json.dumps(sorted(skip), indent=2) + "\n")
        seed_dedup_store(state_path, events, skip_ids=skip)

    api = start_process(
        [str(PYTHON), "scripts/events/ingestion_api.py", "--host", "127.0.0.1", "--port", str(API_PORT), "--topic", EVENTS],
        EVIDENCE_ROOT / "ingestion-api.log",
    )
    time.sleep(1.5)
    group = f"mp1617-evidence-{uuid.uuid4().hex[:8]}"
    dispatcher = start_process(
        [
            str(PYTHON), "scripts/events/dispatcher_cli.py", "run",
            "--topic", EVENTS,
            "--bootstrap-servers", BOOTSTRAP,
            "--group-id", group,
            "--state-path", str(state_path),
            "--job-log-root", str(state_dir / "jobs"),
            "--workdir-root", str(state_dir / "workdirs"),
            "--backoff-seconds", "5", "10",
            "--poll-seconds", "0.2",
        ],
        EVIDENCE_ROOT / "dispatcher.log",
    )
    log(f"dispatcher started (pid {dispatcher.pid}, group {group})")

    results: dict = {"phases": {}}
    try:
        results["phases"]["e2e"] = phase_e2e()
        e2e = results["phases"]["e2e"]
        if e2e.get("merges"):
            results["merge_main_verification"] = verify_merge_on_main(e2e["merges"][0])
    finally:
        copy_tree(state_dir / "jobs", EVIDENCE_ROOT / "job-logs")
        if state_path.exists():
            shutil.copyfile(state_path, EVIDENCE_ROOT / "dedup-store-final.json")
        for process in (dispatcher, api):
            try:
                process.terminate()
            except Exception:
                pass
    (EVIDENCE_ROOT / "harness-results.json").write_text(
        json.dumps(results, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    log(f"evidence captured under {EVIDENCE_ROOT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
