#!/usr/bin/env python3
"""MP-15 correction-loop watcher: runs the dispatcher against the live bus and follows
the fixture chain forward — audit of the deficient seed, correction dispatch, correction
implementation, re-audit — recording whatever actually happens."""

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
OUTDIR = EVIDENCE / "correction-loop"
BOOTSTRAP = os.environ.get("AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS", "lenovo.local:9092")
EVENTS = "ai-factory.events.v1"
PYTHON = REPO / ".venv" / "bin" / "python"
FIXTURE_IMPL = "d2307d10-2755-4ed3-a576-b2fcb6b51b15"


def log(message: str) -> None:
    print(f"[loop-watch {time.strftime('%H:%M:%S')}] {message}", flush=True)


def facts() -> list[dict]:
    sys.path.insert(0, str(REPO))
    from ai_factory_events import replay_events

    return [
        m.document
        for m in replay_events(EVENTS, bootstrap_servers=[BOOTSTRAP], timeout_seconds=15)
        if isinstance(m.document, dict)
    ]


def chain_forward(allf: list[dict]) -> dict:
    """Walk the fixture chain forward: audits caused by any chain implementation,
    correction implementations caused by rejecting audits, interventions."""
    impl_ids = {FIXTURE_IMPL}
    audits, interventions = [], []
    changed = True
    while changed:
        changed = False
        for e in allf:
            caus = str(e.get("causationid", ""))
            if e.get("type") == "ai_factory.implementation.completed.v1" and caus in {
                str(a["id"]) for a in audits
            }:
                if str(e["id"]) not in impl_ids:
                    impl_ids.add(str(e["id"]))
                    changed = True
    audits = [e for e in allf if e.get("type") == "ai_factory.audit.completed.v1" and str(e.get("causationid")) in impl_ids]
    audit_ids = {str(a["id"]) for a in audits}
    impls = [e for e in allf if str(e.get("id")) in impl_ids]
    interventions = [
        e
        for e in allf
        if e.get("type") == "ai_factory.human_intervention.requested.v1" and str(e.get("causationid")) in audit_ids | impl_ids
    ]
    return {"implementations": impls, "audits": audits, "interventions": interventions}


def main() -> int:
    state_dir = EVIDENCE / "dispatcher-state"
    group = f"mp15-loop-{uuid.uuid4().hex[:8]}"
    outdir = OUTDIR
    outdir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"] = BOOTSTRAP
    handle = (outdir / "loop-dispatcher.log").open("w")
    disp = subprocess.Popen(
        [
            str(PYTHON), "scripts/events/dispatcher_cli.py", "run",
            "--topic", EVENTS, "--bootstrap-servers", BOOTSTRAP,
            "--group-id", group,
            "--state-path", str(state_dir / "dedup.json"),
            "--job-log-root", str(state_dir / "jobs"),
            "--workdir-root", str(state_dir / "workdirs"),
            "--backoff-seconds", "5", "10", "--poll-seconds", "0.2",
        ],
        cwd=REPO, env=env, stdout=handle, stderr=subprocess.STDOUT, start_new_session=True,
    )
    log(f"dispatcher pid {disp.pid} group {group}")

    endtime = time.time() + 3 * 3600
    outcome = "timeout"
    while time.time() < endtime:
        chain = chain_forward(facts())
        verdicts = [a["data"]["verdict"] for a in chain["audits"]]
        log(
            f"chain: {len(chain['implementations'])} impl, audits {verdicts}, "
            f"{len(chain['interventions'])} interventions"
        )
        if chain["interventions"]:
            kinds = [str(e["data"].get("summary", ""))[:60] for e in chain["interventions"]]
            outcome = f"escalation: {kinds}"
            break
        if len(chain["audits"]) >= 2 and chain["audits"][-1]["data"]["verdict"] == "pass":
            outcome = f"converged-pass-after-{len(chain['implementations'])}-implementations"
            break
        if chain["audits"] and chain["audits"][0]["data"]["verdict"] == "pass":
            outcome = "auditor-passed-deficient-fixture"
            break
        time.sleep(30)
    log(f"OUTCOME: {outcome}")
    (outdir / "loop-outcome.json").write_text(
        json.dumps({"outcome": outcome, "finished_at": time.time()}, indent=2) + "\n"
    )
    try:
        disp.terminate()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
