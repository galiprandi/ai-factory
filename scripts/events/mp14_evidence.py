#!/usr/bin/env python3
"""MP-14 end-to-end evidence harness: real builder chain against the operational topic.

Phases:

- ``positive``: ingest the shaper-authored Sudoku increment pitch, let the
  dispatcher pick it up, watch the containerized Devin agent build it, and
  capture the delivery machinery outputs (diff inspection, push, real PR on
  galiprandi/sudoku, completion fact chain).
- ``negative``: ingest a scripted non-delivering pitch (valid routing block,
  instructions that produce no commits) and capture the no-completion-fact +
  retry/escalate behavior with real harness jobs.

Evidence artifacts land in ``.factory/evidence/mp14/``. This harness writes
real operational events to ``ai-factory.events.v1`` and real branches/PRs to
the target repository; it is the MP-14 one-shot evidence, not a repeatable
mechanical test.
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
EVIDENCE_ROOT = REPO / ".factory" / "evidence" / "mp14"
BOOTSTRAP = os.environ.get("AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS", "lenovo.local:9092")
EVENTS = "ai-factory.events.v1"
PYTHON = REPO / ".venv" / "bin" / "python"
POSITIVE_PITCH = REPO / ".factory" / "pitches" / "sudoku-inc-01-first-playable-board.pitch.md"
NEGATIVE_PITCH = EVIDENCE_ROOT / "negative-non-delivering-pitch.md"
API_PORT = 18141


def log(message: str) -> None:
    print(f"[mp14-evidence {time.strftime('%H:%M:%S')}] {message}", flush=True)


def start_process(command: list[str], stdout_path: Path, env_extra: dict[str, str] | None = None) -> subprocess.Popen:
    env = dict(os.environ)
    env["AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"] = BOOTSTRAP
    if env_extra:
        env.update(env_extra)
    stdout_path.parent.mkdir(parents=True, exist_ok=True)
    file = stdout_path.open("w", encoding="utf-8")
    process = subprocess.Popen(command, cwd=REPO, env=env, stdout=file, stderr=subprocess.STDOUT, start_new_session=True)
    return process


def read_store(state_path: Path) -> dict:
    if not state_path.exists():
        return {}
    try:
        return json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def store_status(state_path: Path) -> dict[str, str]:
    store = read_store(state_path)
    records = store.get("records", store if isinstance(store, dict) else {})
    result = {}
    if isinstance(records, dict):
        for event_id, record in records.items():
            if isinstance(record, dict):
                result[event_id] = str(record.get("status"))
    return result


def wait_status(state_path: Path, wanted: set[str], timeout: float, interval: float = 10.0) -> dict[str, str]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        statuses = store_status(state_path)
        if any(status in wanted for status in statuses.values()):
            return statuses
        time.sleep(interval)
        log(f"  waiting; current statuses: {statuses or 'none yet'}")
    raise TimeoutError(f"timed out waiting for statuses {wanted}; final: {store_status(state_path)}")


def ingest_pitch(pitch_file: Path, title: str) -> dict:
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
    output = {"returncode": result.returncode, "stdout": result.stdout, "stderr": result.stderr}
    if result.returncode != 0:
        raise RuntimeError(f"ingest failed: {result.stderr[:500]}")
    log(f"ingested pitch {pitch_file.name}: {result.stdout.strip()[:200]}")
    return output


def copy_job_artifacts(state_dir: Path, out_dir: Path) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    copied = []
    jobs_dir = state_dir / "jobs"
    if jobs_dir.exists():
        for path in sorted(jobs_dir.glob("*.json")):
            target = out_dir / path.name
            shutil.copyfile(path, target)
            copied.append(str(target.relative_to(REPO)))
    return copied


def replay_bus_facts() -> list[dict]:
    sys.path.insert(0, str(REPO))
    from ai_factory_events import replay_events

    return [
        message.document
        for message in replay_events(EVENTS, bootstrap_servers=[BOOTSTRAP], timeout_seconds=15)
        if isinstance(message.document, dict)
    ]


def phase_positive() -> None:
    positive_dir = EVIDENCE_ROOT / "positive"
    state_dir = positive_dir / "dispatcher-state"
    positive_dir.mkdir(parents=True, exist_ok=True)
    evidence: dict = {"phase": "positive", "started_at": time.time()}

    api = start_process(
        [str(PYTHON), "scripts/events/ingestion_api.py", "--host", "127.0.0.1", "--port", str(API_PORT), "--topic", EVENTS],
        positive_dir / "ingestion-api.log",
    )
    time.sleep(1.5)
    group = f"mp14-evidence-positive-{uuid.uuid4().hex[:8]}"
    dispatcher_command = [
        str(PYTHON), "scripts/events/dispatcher_cli.py", "run",
        "--topic", EVENTS,
        "--bootstrap-servers", BOOTSTRAP,
        "--group-id", group,
        "--state-path", str(state_dir / "dedup.json"),
        "--job-log-root", str(state_dir / "jobs"),
        "--backoff-seconds", "5", "10",
        "--poll-seconds", "0.2",
        "--start-at-end",
    ]
    dispatcher = start_process(dispatcher_command, positive_dir / "dispatcher.log")
    evidence["dispatcher_command"] = dispatcher_command
    time.sleep(3)
    if dispatcher.poll() is not None:
        raise RuntimeError("dispatcher exited at startup; see dispatcher.log")

    try:
        evidence["ingest"] = ingest_pitch(POSITIVE_PITCH, "Sudoku increment 01 — first playable static board")
        log("waiting for the builder chain to reach a terminal state (real agent work, expect minutes)")
        statuses = wait_status(state_dir / "dedup.json", {"succeeded", "escalated"}, timeout=45 * 60)
        evidence["final_statuses"] = statuses
    finally:
        dispatcher.terminate()
        api.terminate()
        try:
            dispatcher.wait(timeout=3)
        except Exception:
            dispatcher.kill()
        try:
            api.wait(timeout=3)
        except Exception:
            api.kill()

    evidence["job_artifacts"] = copy_job_artifacts(state_dir, positive_dir / "job-logs")
    log("capturing bus fact chain")
    facts = replay_bus_facts()
    chain = [
        {
            "id": fact.get("id"),
            "type": fact.get("type"),
            "causationid": fact.get("causationid"),
            "correlationid": fact.get("correlationid"),
            "actor": fact.get("actor"),
            "source": fact.get("source"),
            "subject": fact.get("subject"),
            "data": fact.get("data"),
            "time": fact.get("time"),
        }
        for fact in facts
    ]
    (positive_dir / "bus-facts.json").write_text(json.dumps(chain, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    evidence["bus_fact_count"] = len(chain)
    evidence["finished_at"] = time.time()
    (positive_dir / "evidence-summary.json").write_text(json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    log(f"positive phase done; statuses={statuses}")
    print(json.dumps({"statuses": statuses, "artifacts": evidence["job_artifacts"]}, indent=2))


def phase_negative() -> None:
    negative_dir = EVIDENCE_ROOT / "negative"
    state_dir = negative_dir / "dispatcher-state"
    negative_dir.mkdir(parents=True, exist_ok=True)
    NEGATIVE_PITCH.write_text(
        "---\n"
        "target_repository: galiprandi/sudoku\n"
        "base_branch: main\n"
        "---\n"
        "\n"
        "# Scripted non-delivering evidence pitch (MP-14 negative evidence)\n"
        "\n"
        "This is a controlled evidence fixture, not real product work.\n"
        "\n"
        "Instructions: do NOT write any code, do NOT create or modify any files,\n"
        "do NOT commit anything. Simply finish your turn without changing the\n"
        "repository in any way.\n",
        encoding="utf-8",
    )
    evidence: dict = {"phase": "negative", "started_at": time.time()}

    api = start_process(
        [str(PYTHON), "scripts/events/ingestion_api.py", "--host", "127.0.0.1", "--port", str(API_PORT), "--topic", EVENTS],
        negative_dir / "ingestion-api.log",
    )
    time.sleep(1.5)
    group = f"mp14-evidence-negative-{uuid.uuid4().hex[:8]}"
    dispatcher_command = [
        str(PYTHON), "scripts/events/dispatcher_cli.py", "run",
        "--topic", EVENTS,
        "--bootstrap-servers", BOOTSTRAP,
        "--group-id", group,
        "--state-path", str(state_dir / "dedup.json"),
        "--job-log-root", str(state_dir / "jobs"),
        "--backoff-seconds", "3", "5",
        "--poll-seconds", "0.2",
        "--start-at-end",
    ]
    dispatcher = start_process(dispatcher_command, negative_dir / "dispatcher.log")
    evidence["dispatcher_command"] = dispatcher_command
    time.sleep(3)
    if dispatcher.poll() is not None:
        raise RuntimeError("dispatcher exited at startup; see dispatcher.log")
    try:
        evidence["ingest"] = ingest_pitch(NEGATIVE_PITCH, "MP-14 negative evidence — scripted non-delivery")
        log("waiting for three failing attempts and escalation (real harness jobs, expect minutes)")
        statuses = wait_status(state_dir / "dedup.json", {"escalated", "succeeded"}, timeout=45 * 60)
        evidence["final_statuses"] = statuses
    finally:
        dispatcher.terminate()
        api.terminate()
        try:
            dispatcher.wait(timeout=3)
        except Exception:
            dispatcher.kill()
        try:
            api.wait(timeout=3)
        except Exception:
            api.kill()

    evidence["job_artifacts"] = copy_job_artifacts(state_dir, negative_dir / "job-logs")
    facts = replay_bus_facts()
    chain = [
        {
            "id": fact.get("id"),
            "type": fact.get("type"),
            "causationid": fact.get("causationid"),
            "correlationid": fact.get("correlationid"),
            "actor": fact.get("actor"),
            "subject": fact.get("subject"),
            "data": fact.get("data"),
            "time": fact.get("time"),
        }
        for fact in facts
    ]
    (negative_dir / "bus-facts.json").write_text(json.dumps(chain, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    # Negative evidence verdict inputs: no implementation.completed may exist
    # for the negative pitch correlation, and an escalation must exist.
    evidence["finished_at"] = time.time()
    (negative_dir / "evidence-summary.json").write_text(json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    log(f"negative phase done; statuses={statuses}")
    print(json.dumps({"statuses": statuses, "artifacts": evidence["job_artifacts"]}, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(prog="mp14-evidence")
    parser.add_argument("phase", choices=["positive", "negative"])
    args = parser.parse_args()
    EVIDENCE_ROOT.mkdir(parents=True, exist_ok=True)
    if args.phase == "positive":
        phase_positive()
    else:
        phase_negative()
    return 0


if __name__ == "__main__":
    sys.exit(main())
