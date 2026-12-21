#!/usr/bin/env python3
"""MP-15 post-adjudication round driver: ingest one pitch through the real chain and
capture whatever actually happens — builder escalation, correction cycles, budget
exhaustion, or divergence. Usage: mp15_round_driver.py <pitch-file> <title> <round-name>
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


def log(message: str) -> None:
    print(f"[round {time.strftime('%H:%M:%S')}] {message}", flush=True)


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
    impls, audits, escs = [], [], []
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
        if e.get("type") == "ai_factory.audit.completed.v1":
            caus = str(e.get("causationid"))
            if caus in impl_ids or caus == pitch_id:
                audits.append(e)
                audit_ids.add(str(e.get("id")))
    for e in allf:
        if e.get("type") == "ai_factory.human_intervention.requested.v1":
            caus = str(e.get("causationid", ""))
            if caus in audit_ids or caus == pitch_id or caus in impl_ids:
                escs.append(e)
    return {"implementations": impls, "audits": audits, "interventions": escs}


def main() -> int:
    pitch_file, title, round_name = sys.argv[1], sys.argv[2], sys.argv[3]
    outdir = EVIDENCE / "correction"
    state_dir = EVIDENCE / "dispatcher-state"
    api_port = 18154 + hash(round_name) % 40
    api = start(
        [str(PYTHON), "scripts/events/ingestion_api.py", "--host", "127.0.0.1", "--port", str(api_port), "--topic", EVENTS],
        outdir / f"{round_name}-ingestion-api.log",
    )
    time.sleep(1.5)
    group = f"mp15-{round_name}-{uuid.uuid4().hex[:8]}"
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
        outdir / f"{round_name}-dispatcher.log",
    )
    log(f"dispatcher pid {disp.pid} group {group} round {round_name}")

    before = {str(e.get("id")) for e in facts()}
    env = dict(os.environ)
    env["AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"] = BOOTSTRAP
    result = subprocess.run(
        [
            str(PYTHON), "scripts/events/event_cli.py", "ingest",
            "--pitch-file", pitch_file, "--title", title,
            "--api-url", f"http://127.0.0.1:{api_port}",
            "--actor", "human.german",
        ],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        log(f"INGEST FAILED: {result.stderr[:300]}")
        return 1
    log(f"ingested {round_name}")

    pitch_id = None
    deadline = time.time() + 120
    while time.time() < deadline and pitch_id is None:
        for e in facts():
            if e.get("type") == "ai_factory.pitch.approved.v1" and str(e.get("id")) not in before:
                pitch_id = str(e["id"])
        if pitch_id is None:
            time.sleep(5)
    log(f"pitch event: {pitch_id}")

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
        help_esc = [e for e in chain["interventions"] if e not in budget_esc]
        if budget_esc:
            outcome = "budget-exhausted-escalated"
            break
        if help_esc and not chain["implementations"]:
            outcome = "builder-escalated-before-delivery"
            # keep watching briefly so parallel retry behavior lands on the bus
            time.sleep(120)
            break
        if chain["audits"]:
            last = chain["audits"][-1]["data"]["verdict"]
            if last == "pass":
                outcome = f"audit-passed-after-{len(chain['implementations'])}-implementations"
                break
        time.sleep(30)
    log(f"OUTCOME: {outcome}")
    (outdir / f"{round_name}-outcome.json").write_text(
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
