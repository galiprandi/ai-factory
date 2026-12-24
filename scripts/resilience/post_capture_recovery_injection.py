#!/usr/bin/env python3
"""MP-21 audit-correction controlled post-capture kill-injection harness.

Empirically demonstrates — with real SIGKILL violence against a real victim
process — that dispatcher death after an auditor or merger ACP session result
has been captured but before registration/publication recovers WITHOUT fresh
agent execution: the captured verdict is reused and only the mechanical
registration/publication steps resume.

Scope honesty: this is a harness-level controlled injection, not a full live
chain. The ACP session execution itself is substituted by a runtime double
that writes exactly the durable artifacts the real runtime writes (the
incremental checkpoint carrying the captured stop_reason) and then blocks —
placing the victim permanently inside the post-capture/pre-registration
window. Everything under test is the real production dispatcher/recovery
code: real checkpoint files on a real filesystem, real violent process
death, real fresh-incarnation recovery. The GitHub/Kafka adapter boundaries
are seam-faked in-process exactly as in the offline test suite; no network,
no broker, no docker mutation is involved.

Usage:

    .venv/bin/python scripts/resilience/post_capture_recovery_injection.py --output-dir <dir>
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

COMMIT = "ab" * 20


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def write_json(path: Path, document: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Victim/recovery incarnations (run inside child processes or the parent)
# ---------------------------------------------------------------------------

def make_events() -> tuple[dict, dict, dict]:
    """Deterministic chain events shared by every incarnation."""

    from ai_factory_events import construct_event

    pitch = construct_event(
        type="ai_factory.pitch.approved.v1",
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:test.operator",
        data={"title": "injection pitch", "pitch_text": "pitch-body"},
        id="11111111-1111-4111-8111-111111111111",
        time="2026-01-02T03:04:05Z",
    )
    impl = construct_event(
        type="ai_factory.implementation.completed.v1",
        source="urn:ai-factory:producer:actor-runtime",
        actor="urn:ai-factory:actor:builder.devin",
        caused_by=pitch,
        data={
            "outcome": "completed",
            "summary": "s",
            "repository": "owner/repo",
            "branch": "ai-factory/x",
            "commit": COMMIT,
        },
        id="22222222-2222-4222-8222-222222222222",
        time="2026-01-02T03:04:06Z",
    )
    audit = construct_event(
        type="ai_factory.audit.completed.v1",
        source="urn:ai-factory:producer:actor-runtime",
        actor="urn:ai-factory:actor:auditor.devin",
        caused_by=impl,
        data={"verdict": "pass", "findings": "f", "commit": COMMIT},
        id="33333333-3333-4333-8333-333333333333",
        time="2026-01-02T03:04:07Z",
    )
    return pitch, impl, audit


class FileRecordingPublisher:
    """Publisher double: appends every published event to a JSONL evidence file."""

    def __init__(self, log_path: Path) -> None:
        self.log_path = log_path
        self.events: list[dict[str, Any]] = []

    def publish(self, event: dict[str, Any]) -> Any:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.events.append(event)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"type": event["type"], "id": event["id"], "data": event.get("data", {})}, sort_keys=True) + "\n")
        return type("Delivery", (), {"topic": "injection", "partition": 0, "offset": 1})()


class CaptureThenBlockRuntime:
    """Runtime double that reproduces the real runtime's durable capture, then blocks.

    Writes the incremental checkpoint with the captured stop_reason — exactly
    the artifact shape ``AcpDockerRuntime`` persists before ACP transport
    teardown — writes the agent verdict artifact into the job workdir, and
    then blocks forever. The victim process therefore can only leave the
    post-capture/pre-registration window by dying.
    """

    def __init__(self, scenario: str, state_root: Path) -> None:
        self.scenario = scenario
        self.state_root = state_root

    def run_job(self, actor, triggering_event, *, attempt, delivery=None, mediator_url=None, job_id=None):
        from ai_factory_runtime import JobResult  # noqa: F401  (import shape proof)
        from ai_factory_runtime.runtime import write_json_atomic

        assert job_id is not None and delivery is not None
        if self.scenario == "audit":
            verdict = {"verdict": "pass", "findings": "injection verdict: requirements met", "audited_commit": COMMIT}
            (Path(delivery.workdir) / "verdict.json").write_text(json.dumps(verdict), encoding="utf-8")
        else:
            verdict = {"verdict": "auto-merge", "rationale": "injection rationale: trivial safe change", "commit": COMMIT}
            (Path(delivery.workdir) / "merge_verdict.json").write_text(json.dumps(verdict), encoding="utf-8")
        write_json_atomic(
            self.state_root / "job-logs" / f"{job_id}.checkpoint.json",
            {
                "checkpoint_schema_version": 1,
                "job_id": job_id,
                "actor_catalog_identity": actor.catalog_identity,
                "triggering_event_id": str(triggering_event["id"]),
                "attempt": attempt,
                "lifecycle_stage": "acp-session-result-retained",
                "stage_history": [],
                "checkpoint_updated_at_unix": time.time(),
                "started_at_unix": time.time() - 5,
                "exit_code": None,
                "outcome": "running",
                "protocol_result": {
                    "protocol_version": 1,
                    "session_id": f"injection-{self.scenario}",
                    "stop_reason": "end_turn",
                    "usage": {"inputTokens": 321, "outputTokens": 123, "totalTokens": 444},
                },
                "usage_accounting": {"token_measurement": {"total_tokens": 444}},
                "session_updates": [{"session_id": f"injection-{self.scenario}", "update": {"kind": "usage"}}],
            },
        )
        # The victim is now permanently inside the post-capture/
        # pre-registration window: the only way out is violent death.
        while True:
            time.sleep(0.2)


class SentinelRuntime:
    """Recovery-incarnation runtime: any invocation is proof of retry waste."""

    def __init__(self, marker_path: Path) -> None:
        self.marker_path = marker_path

    def run_job(self, actor, triggering_event, *, attempt, delivery=None, mediator_url=None, job_id=None):
        self.marker_path.parent.mkdir(parents=True, exist_ok=True)
        self.marker_path.write_text(
            json.dumps({"agent_reexecuted": True, "job_id": job_id, "attempt": attempt}) + "\n", encoding="utf-8"
        )
        raise RuntimeError("the recovery incarnation must never execute the agent; this invocation is the failure being measured")


def build_dispatcher(state_root: Path, runtime: Any, publish_log: Path, seed: list[dict], extra_published: list[dict] | None = None):
    import io

    from ai_factory_runtime import Dispatcher, DispatcherConfig
    from ai_factory_runtime.store import DispatcherStore

    store = DispatcherStore(state_root / "dedup.json")
    publisher = FileRecordingPublisher(publish_log)
    published = extra_published if extra_published is not None else []

    def scanner():
        docs = list(seed) + [e for e in publisher.events if e not in seed]
        return iter(docs)

    dispatcher = Dispatcher(
        DispatcherConfig(
            topic="ai-factory.smoke.v1",
            bootstrap_servers=("offline.invalid:9092",),
            backoff_seconds=(2.0, 4.0),
            state_path=state_root / "dedup.json",
            job_log_root=state_root / "job-logs",
            workdir_root=state_root / "workdirs",
        ),
        store=store,
        runtime=runtime,
        consumer=object(),
        publisher=publisher,
        replay_scanner=scanner,
        now=time.time,
        output=io.StringIO(),
    )
    return dispatcher, publisher


def run_victim(scenario: str, state_root: Path, evidence_root: Path) -> None:
    """Victim incarnation: real dispatcher lifecycle, capture-then-block runtime."""

    import unittest.mock

    pitch, impl, audit = make_events()
    trigger = impl if scenario == "audit" else audit
    seed = [pitch, impl]
    runtime = CaptureThenBlockRuntime(scenario, state_root)
    dispatcher, _publisher = build_dispatcher(state_root, runtime, evidence_root / f"{scenario}-victim-published.jsonl", seed)

    def fake_prepare_audit(*, triggering_event, pitch_event, implementation_count, job_id, workdir_root, secret):
        from ai_factory_runtime.audit import AuditContext

        workdir = Path(workdir_root) / job_id
        workdir.mkdir(parents=True, exist_ok=True)
        (workdir / "pitch.md").write_text("pitch-body", encoding="utf-8")
        return AuditContext(
            workdir=workdir,
            repository="owner/repo",
            branch="ai-factory/x",
            commit=COMMIT,
            base_branch="main",
            pitch_event=pitch_event,
            implementation_event=triggering_event,
            implementation_count=implementation_count,
            prepare_receipt={"credential_scan": {"token_occurrences": 0}, "injected": True},
        )

    def fake_prepare_merger(*, audit_event, pitch_event, implementation_event, implementation_count, check_report, job_id, workdir_root, secret):
        from ai_factory_runtime.merger import MergerContext

        workdir = Path(workdir_root) / job_id
        workdir.mkdir(parents=True, exist_ok=True)
        (workdir / "pitch.md").write_text("pitch-body", encoding="utf-8")
        return MergerContext(
            workdir=workdir,
            repository="owner/repo",
            branch="ai-factory/x",
            commit=COMMIT,
            base_branch="main",
            pitch_event=pitch_event,
            implementation_event=implementation_event,
            audit_event=audit_event,
            implementation_count=implementation_count,
            check_report=check_report,
            prepare_receipt={"credential_scan": {"token_occurrences": 0}, "injected": True},
        )

    green = {"repository": "owner/repo", "commit": COMMIT, "state": "pass", "signal_count": 1, "signals": []}
    patches = [
        unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
        unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_audit_input", side_effect=fake_prepare_audit),
        unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_merger_input", side_effect=fake_prepare_merger),
        unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", return_value=green),
        unittest.mock.patch("ai_factory_runtime.dispatcher.HelpRequestMediator", _FakeMediator),
    ]
    for patcher in patches:
        patcher.start()
    try:
        dispatcher.handle_event(trigger)
        dispatcher.process_one_due_job()
    finally:
        for patcher in patches:
            patcher.stop()


class _FakeMediator:
    def __init__(self, *, publisher, triggering_event, actor_urn):
        self.requests = []

    def start(self) -> int:
        return 18999

    def stop(self) -> None:
        pass


def run_recovery(scenario: str, state_root: Path, evidence_root: Path) -> dict[str, Any]:
    """Fresh incarnation after the violent death: real dispatcher recovery path."""

    import unittest.mock

    from ai_factory_events import construct_event  # noqa: F401

    pitch, impl, audit = make_events()
    trigger = impl if scenario == "audit" else audit
    seed = [pitch, impl]
    marker = evidence_root / f"{scenario}-agent-reexecution-marker.json"
    runtime = SentinelRuntime(marker)
    publish_log = evidence_root / f"{scenario}-recovery-published.jsonl"
    dispatcher, publisher = build_dispatcher(state_root, runtime, publish_log, seed)

    # Reconstruct publisher-observed events for the bus scanner: anything the
    # victim published before death would be visible to the fresh incarnation.
    victim_events: list[dict] = []
    victim_log = evidence_root / f"{scenario}-victim-published.jsonl"
    if victim_log.is_file():
        for line in victim_log.read_text(encoding="utf-8").splitlines():
            if line.strip():
                victim_events.append(json.loads(line))
    # The scanner needs full event documents; victim publications in this
    # harness are only completion facts and death is verified pre-publication,
    # so the seed is sufficient. Published recovery events are observed
    # through the store/publisher directly.

    green = {"repository": "owner/repo", "commit": COMMIT, "state": "pass", "signal_count": 1, "signals": []}
    merge_result = {
        "merged": True, "merge_commit": "ef" * 20, "pr_number": 7,
        "pr_url": "https://example.invalid/pr/7", "branch": "ai-factory/x", "merge_method": "squash",
    }
    patches = [
        unittest.mock.patch("ai_factory_runtime.dispatcher.load_pat_secret", return_value=object()),
        unittest.mock.patch("ai_factory_runtime.dispatcher.read_check_states", return_value=green),
        unittest.mock.patch("ai_factory_runtime.dispatcher.find_open_pr", return_value={"number": 7, "url": "https://example.invalid/pr/7", "head_sha": COMMIT}),
        unittest.mock.patch("ai_factory_runtime.dispatcher.merge_pr", return_value=merge_result),
        unittest.mock.patch("ai_factory_runtime.dispatcher.HelpRequestMediator", _FakeMediator),
    ]
    # input preparation must never run during recovery; if it does, fail loudly
    def forbidden_prepare(**kwargs):
        raise RuntimeError("input preparation re-ran during post-capture recovery: checkpoint-first recovery is broken")

    patches.append(unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_audit_input", side_effect=forbidden_prepare))
    patches.append(unittest.mock.patch("ai_factory_runtime.dispatcher.prepare_merger_input", side_effect=forbidden_prepare))
    for patcher in patches:
        patcher.start()
    try:
        # Production restart semantics: startup reconciliation folds the
        # interrupted running record back into the persisted attempt budget
        # before any due record is executed.
        dispatcher.reconcile_interrupted_records()
        outcome = dispatcher.process_one_due_job()
    finally:
        for patcher in patches:
            patcher.stop()
    published: list[dict] = []
    if publish_log.is_file():
        for line in publish_log.read_text(encoding="utf-8").splitlines():
            if line.strip():
                published.append(json.loads(line))
    return {
        "outcome": outcome,
        "published": published,
        "agent_reexecuted": marker.is_file(),
        "victim_events_observed": victim_events,
    }


# ---------------------------------------------------------------------------
# Parent orchestration
# ---------------------------------------------------------------------------

def run_scenario(scenario: str, evidence_root: Path) -> dict[str, Any]:
    state_root = evidence_root / f"{scenario}-state"
    state_root.mkdir(parents=True, exist_ok=True)
    record: dict[str, Any] = {"scenario": scenario, "violent": False}
    victim_log = evidence_root / f"{scenario}-victim-output.txt"
    with victim_log.open("w", encoding="utf-8") as handle:
        victim = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--child", scenario, str(state_root), str(evidence_root)],
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    # Wait for the post-capture checkpoint evidence to exist, then kill the
    # whole victim process group with honest SIGKILL violence.
    deadline = time.time() + 30
    captured: dict[str, Any] | None = None
    checkpoint_path: Path | None = None
    while time.time() < deadline:
        for candidate in sorted((state_root / "job-logs").glob("*.checkpoint.json")) if (state_root / "job-logs").is_dir() else []:
            document = read_json(candidate)
            if document and isinstance(document.get("protocol_result"), dict) and document["protocol_result"].get("stop_reason"):
                captured = document
                checkpoint_path = candidate
                break
        if captured is not None:
            break
        if victim.poll() is not None:
            break
        time.sleep(0.1)
    if captured is None:
        victim.kill()
        victim.wait()
        record["error"] = "victim never reached the post-capture window"
        record["victim_output"] = victim_log.read_text(encoding="utf-8")[-4000:]
        return record
    job_id = str(captured["job_id"])
    record["captured_job_id"] = job_id
    record["captured_stop_reason"] = captured["protocol_result"]["stop_reason"]
    kill_at = time.time()
    os.killpg(os.getpgid(victim.pid), signal.SIGKILL)
    victim.wait()
    record["violent"] = victim.returncode == -9
    record["victim_returncode"] = victim.returncode
    record["kill_unix"] = kill_at

    # Verify the kill truly landed inside the post-capture/pre-registration
    # window: no final job log, no completion publication by the victim.
    final_log = state_root / "job-logs" / f"{job_id}.json"
    victim_publish_log = evidence_root / f"{scenario}-victim-published.jsonl"
    victim_published = victim_publish_log.is_file() and victim_publish_log.read_text(encoding="utf-8").strip() != ""
    record["pre_registration_window_verified"] = (not final_log.exists()) and not victim_published
    record["final_log_absent_at_kill"] = not final_log.exists()
    record["victim_published_before_death"] = bool(victim_published)

    # Fresh incarnation: same persisted state root, same seed bus documents.
    recovery = run_recovery(scenario, state_root, evidence_root)
    record["recovery"] = {
        "outcome": recovery["outcome"],
        "agent_reexecuted": recovery["agent_reexecuted"],
        "published_types": [event["type"] for event in recovery["published"]],
    }
    expected_type = "ai_factory.audit.completed.v1" if scenario == "audit" else "ai_factory.merge.completed.v1"
    completions = [event for event in recovery["published"] if event["type"] == expected_type]
    record["recovery"]["completion_fact_count"] = len(completions)
    record["recovery"]["exactly_one_completion"] = len(completions) == 1
    if completions:
        record["recovery"]["completion_data"] = completions[0]["data"]
    # job identity continuity: the final artifacts carry the ORIGINAL job id
    record["job_identity_continuity"] = {
        "promoted_final_log": final_log.is_file(),
        "job_id": job_id,
    }
    receipt_suffix = ".audit.json" if scenario == "audit" else ".merge-window.json"
    record["job_identity_continuity"]["receipt_artifact"] = (state_root / "job-logs" / f"{job_id}{receipt_suffix}").is_file()
    record["zero_post_capture_retry_waste"] = (
        not recovery["agent_reexecuted"] and len(completions) == 1 and record["pre_registration_window_verified"]
    )
    return record


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--child", choices=["audit", "merger"], default=None)
    parser.add_argument("args", nargs="*")
    ns = parser.parse_args()

    if ns.child is not None:
        state_root = Path(ns.args[0])
        evidence_root = Path(ns.args[1])
        run_victim(ns.child, state_root, evidence_root)
        return 0

    output_dir = ns.output_dir or (REPOSITORY_ROOT / ".factory" / "evidence" / "mp21-corrections")
    output_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    scenarios = {scenario: run_scenario(scenario, output_dir) for scenario in ("audit", "merger")}
    document = {
        "schema_version": 1,
        "evidence": "mp21-audit-correction-post-capture-recovery-injection",
        "generated_at_unix": started,
        "scope": (
            "harness-level controlled injection: real SIGKILL against a real victim dispatcher process "
            "whose runtime double reproduces the exact durable capture artifacts of the production runtime; "
            "the ACP session execution itself is substituted. Everything under test — checkpoint recovery, "
            "job identity continuity, verdict reuse, publication — is the unmodified production dispatcher code. "
            "Adapter boundaries (GitHub, Kafka, mediator) are seam-faked in-process; no network, broker, or "
            "docker mutation involved."
        ),
        "scenarios": scenarios,
        "all_scenarios_zero_waste": all(item.get("zero_post_capture_retry_waste") for item in scenarios.values()),
        "all_violent": all(item.get("violent") for item in scenarios.values()),
    }
    write_json(output_dir / "post-capture-recovery-injection.json", document)
    print(json.dumps({"all_scenarios_zero_waste": document["all_scenarios_zero_waste"], "all_violent": document["all_violent"]}, indent=2))
    return 0 if document["all_scenarios_zero_waste"] and document["all_violent"] else 1


if __name__ == "__main__":
    sys.exit(main())
