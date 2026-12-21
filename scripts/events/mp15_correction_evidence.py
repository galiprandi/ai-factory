#!/usr/bin/env python3
"""MP-15 supplementary correction-loop evidence: the contradictory-trap pitch (inc-03).

Ingests the shaper-authored `.factory/pitches/sudoku-inc-03-contradictory-trap.pitch.md`
(requirements 2 and 3 are mutually contradictory) through the real chain and captures
whatever actually happens: audit rejects, correction cycles, budget exhaustion with
exactly one escalation — or any divergent reality, honestly. Evidence artifacts land in
`.factory/evidence/mp15/correction/`. Reuses the MP-15 evidence dedup store so prior
history is never re-dispatched.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
EVIDENCE = REPO / ".factory" / "evidence" / "mp15"
BOOTSTRAP = os.environ.get("AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS", "lenovo.local:9092")
EVENTS = "ai-factory.events.v1"
PYTHON = REPO / ".venv" / "bin" / "python"
PITCH = REPO / ".factory" / "pitches" / "sudoku-inc-03-contradictory-trap.pitch.md"
API_PORT = 18153


def log(message: str) -> None:
    print(f"[inc03-evidence {time.strftime('%H:%M:%S')}] {message}", flush=True)


def start(cmd, out):
    env = dict(os.environ)
    env["AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"] = BOOTSTRAP
    out.parent.mkdir(parents=True, exist_ok=True)
    handle = out.open("w")
    return subprocess.Popen(cmd, cwd=REPO, env=env, stdout=handle, stderr=subprocess.STDOUT, start_new_session=True)


def facts() -> list[dict]:
    sys.path.insert(0, str(REPO))
    from ai_factory_events import replay_events

    return [
        m.document
        for m in replay_events(EVENTS, bootstrap_servers=[BOOTSTRAP], timeout_seconds=15)
        if isinstance(m.document, dict)
    ]


def chain_state(allf: list[dict], pitch_id: str) -> dict:
    indexed = {str(e.get("id")): e for e in allf}
    impls, audits, escs, helps = [], [], [], []
    for e in allf:
        if e.get("type") == "ai_factory.implementation.completed.v1":
            cur = e
            for _ in range(100):
                if str(cur.get("id")) == pitch_id:
                    impls.append(e)
                    break
                caus = cur.get("causationid")
                parent = indexed.get(str(caus)) if caus else None
                if parent is None:
                    break
                cur = parent
    impl_ids = {str(e.get("id")) for e in impls}
    audit_ids = set()
    for e in allf:
        if e.get("type") == "ai_factory.audit.completed.v1" and str(e.get("causationid")) in impl_ids:
            audits.append(e)
            audit_ids.add(str(e.get("id")))
    for e in allf:
        if e.get("type") == "ai_factory.human_intervention.requested.v1":
            caus = str(e.get("causationid", ""))
            if caus in audit_ids or caus == pitch_id or caus in impl_ids:
                escs.append(e)
    return {"implementations": impls, "audits": audits, "interventions": escs}


def main() -> int:
    state_dir = EVIDENCE / "dispatcher-state"
    api = start(
        [str(PYTHON), "scripts/events/ingestion_api.py", "--host", "127.0.0.1", "--port", str(API_PORT), "--topic", EVENTS],
        EVIDENCE / "inc03-ingestion-api.log",
    )
    time.sleep(1.5)
    group = f"mp15-inc03-{uuid.uuid4().hex[:8]}"
    disp = start(
        [
            str(PYTHON), "scripts/events/dispatcher_cli.py", "run",
            "--topic", EVENTS, "--bootstrap-servers", BOOTSTRAP,
            "--group-id", group,
            "--state-path", str(state_dir / "dedup.json"),
            "--job-log-root", str(state_dir / "jobs"),
            "--workdir-root", str(state_dir / "workdirs"),
            "--backoff-seconds", "5", "10", "--poll-seconds", "0.2",
        ],
        EVIDENCE / "inc03-dispatcher.log",
    )
    log(f"dispatcher pid {disp.pid} group {group}")

    before = {str(e.get("id")) for e in facts()}
    env = dict(os.environ)
    env["AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"] = BOOTSTRAP
    result = subprocess.run(
        [
            str(PYTHON), "scripts/events/event_cli.py", "ingest",
            "--pitch-file", str(PITCH),
            "--title", "Sudoku increment 03 — game timer",
            "--api-url", f"http://127.0.0.1:{API_PORT}",
            "--actor", "human.german",
        ],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        log(f"INGEST FAILED: {result.stderr[:300]}")
        return 1
    log("ingested inc-03 contradictory-trap pitch")

    pitch_id = None
    deadline = time.time() + 120
    while time.time() < deadline and pitch_id is None:
        for e in facts():
            if e.get("type") == "ai_factory.pitch.approved.v1" and str(e.get("id")) not in before:
                pitch_id = str(e["id"])
        if pitch_id is None:
            time.sleep(5)
    log(f"inc-03 pitch event: {pitch_id}")

    endtime = time.time() + 4 * 3600
    outcome = "timeout"
    while time.time() < endtime:
        allf = facts()
        chain = chain_state(allf, pitch_id)
        verdicts = [a["data"]["verdict"] for a in chain["audits"]]
        log(
            f"chain: {len(chain['implementations'])} impl, "
            f"{len(chain['audits'])} audits ({verdicts}), "
            f"{len(chain['interventions'])} interventions"
        )
        budget_esc = [
            e for e in chain["interventions"]
            if "budget" in str(e.get("data", {}).get("summary", "")).lower()
        ]
        if budget_esc:
            outcome = "budget-exhausted-escalated"
            break
        non_budget = [e for e in chain["interventions"] if e not in budget_esc]
        if non_budget and not chain["implementations"]:
            outcome = "builder-help-or-technical-escalation-before-delivery"
            break
        if chain["audits"] and any(a["data"]["verdict"] == "pass" for a in chain["audits"]):
            outcome = "audit-passed-contradictory-work"
            break
        time.sleep(30)
    log(f"OUTCOME: {outcome}")
    (EVIDENCE / "correction" / "inc03-round2-outcome.json").write_text(
        json.dumps({"outcome": outcome, "pitch_id": pitch_id, "finished_at": time.time()}, indent=2) + "\n",
        encoding="utf-8",
    )
    try:
        disp.terminate()
        api.terminate()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
