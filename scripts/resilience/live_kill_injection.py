#!/usr/bin/env python3
"""MP-21 live violent kill-injection harness.

Runs ONE real factory chain on the operational bus while injecting SIGKILL at
the lifecycle moments required by the pitch. The harness is intentionally
narrow and evidence-oriented:

- process injection is SIGKILL to the dispatcher process group only;
- container injection is ``docker kill --signal=KILL`` against only the exact
  uniquely named ``ai-factory-job-*`` container being observed;
- Redpanda is never mutated and no unrelated Docker object is touched;
- every injection record states the intended moment and the observed artifact
  state, because timing precision is imperfect and actuals matter.

The harness writes its evidence JSON after every transition so pre-failure
evidence survives death of the harness itself.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from ai_factory_events import EventPublisher, construct_event  # noqa: E402
from ai_factory_events.consumption import replay_events  # noqa: E402
from ai_factory_github import find_pr_for_branch, load_pat_secret  # noqa: E402

PITCH_TYPE = "ai_factory.pitch.approved.v1"
IMPLEMENTATION = "ai_factory.implementation.completed.v1"
AUDIT = "ai_factory.audit.completed.v1"
MERGE = "ai_factory.merge.completed.v1"
INTERVENTION = "ai_factory.human_intervention.requested.v1"


def utc_unix() -> float:
    return time.time()


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def token_total(document: dict[str, Any]) -> int | None:
    accounting = document.get("usage_accounting") if isinstance(document, dict) else None
    measurement = accounting.get("token_measurement") if isinstance(accounting, dict) else None
    total = measurement.get("total_tokens") if isinstance(measurement, dict) else None
    if isinstance(total, int):
        return total
    # ACP usage sometimes omits totalTokens; sum only populated measured
    # fields. This is not estimation: absent fields contribute nothing and the
    # row remains marked partial in the detailed evidence.
    parts = [
        measurement.get(key) if isinstance(measurement, dict) else None
        for key in ("input_tokens", "output_tokens", "thought_tokens", "cached_read_tokens", "cached_write_tokens")
    ]
    populated = [value for value in parts if isinstance(value, int)]
    return sum(populated) if populated else None


class Harness:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.run_id = uuid.uuid4().hex[:10]
        self.output_dir = args.output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.state_root = args.state_root / f"run-{self.run_id}"
        self.job_log_root = self.state_root / "job-logs"
        self.workdir_root = self.state_root / "workdirs"
        self.state_root.mkdir(parents=True, exist_ok=True)
        self.job_log_root.mkdir(parents=True, exist_ok=True)
        self.workdir_root.mkdir(parents=True, exist_ok=True)
        self.dispatcher: subprocess.Popen[bytes] | None = None
        self.dispatcher_log_handle: Any = None
        self.session_first_seen: dict[str, float] = {}
        self.evidence: dict[str, Any] = {
            "schema_version": 1,
            "run_id": self.run_id,
            "started_at_unix": utc_unix(),
            "constraints": {
                "process_injection": "SIGKILL dispatcher process group only",
                "container_injection": "docker kill --signal=KILL exact ai-factory-job-* name only",
                "redpanda_mutation": "none",
                "unrelated_workload_targeting": "none",
            },
            "transitions": [],
            "injections": {},
            "warnings": [],
        }
        self.write_evidence("harness-initialized")

    @property
    def evidence_path(self) -> Path:
        return self.output_dir / "live-kill-injection-evidence.json"

    def write_evidence(self, transition: str, **fields: Any) -> None:
        self.evidence["updated_at_unix"] = utc_unix()
        self.evidence["transitions"].append({"time_unix": utc_unix(), "transition": transition, **fields})
        temporary = self.evidence_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.evidence, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, self.evidence_path)

    def start_dispatcher(self, reason: str) -> None:
        if self.dispatcher is not None and self.dispatcher.poll() is None:
            return
        log_path = self.output_dir / "dispatcher.log"
        self.dispatcher_log_handle = log_path.open("ab")
        command = [
            str(REPOSITORY_ROOT / ".venv/bin/python"),
            "scripts/events/dispatcher_cli.py",
            "run",
            "--topic", "ai-factory.events.v1",
            "--bootstrap-servers", self.args.bootstrap_servers,
            "--group-id", f"ai-factory-actor-dispatcher-mp21-{self.run_id}",
            "--state-path", str(self.state_root / "dedup-store.json"),
            "--job-log-root", str(self.job_log_root),
            "--workdir-root", str(self.workdir_root),
            "--backoff-seconds", str(self.args.first_backoff), str(self.args.second_backoff),
            "--poll-seconds", "0.1",
        ]
        if reason == "initial":
            # End-positioning is only safe for the very first onboarding of the
            # experiment group. On crash recovery it would skip causal facts
            # published while the dispatcher was dead; recovery must resume
            # from the committed group position instead.
            command.append("--start-at-end")
        env = dict(os.environ)
        env["AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"] = self.args.bootstrap_servers
        self.dispatcher = subprocess.Popen(
            command,
            cwd=REPOSITORY_ROOT,
            stdout=self.dispatcher_log_handle,
            stderr=subprocess.STDOUT,
            env=env,
            start_new_session=True,
        )
        self.write_evidence("dispatcher-started", reason=reason, pid=self.dispatcher.pid, command=command)

    def kill_dispatcher_tree(self, moment: str, artifact: dict[str, Any]) -> None:
        if self.dispatcher is None or self.dispatcher.poll() is not None:
            self.evidence["warnings"].append(f"{moment}: dispatcher already absent when injection was attempted")
            self.write_evidence("injection-missed-dispatcher-absent", moment=moment)
            return
        pid = self.dispatcher.pid
        pgid = os.getpgid(pid)
        os.killpg(pgid, signal.SIGKILL)
        for _ in range(30):
            if self.dispatcher.poll() is not None:
                break
            time.sleep(0.05)
        record = {
            "intended_moment": moment,
            "method": "SIGKILL dispatcher process group",
            "pid": pid,
            "pgid": pgid,
            "injected_at_unix": utc_unix(),
            "observed_artifact": artifact,
            "dispatcher_returncode": self.dispatcher.poll(),
            "violent": True,
        }
        self.evidence["injections"][moment] = record
        self.write_evidence("violent-process-injection", moment=moment, pid=pid, artifact=artifact)

    def kill_job_container(self, moment: str, job_id: str, artifact: dict[str, Any]) -> None:
        name = f"ai-factory-job-{job_id}"
        result = subprocess.run(
            ["docker", "kill", "--signal=KILL", name],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        record = {
            "intended_moment": moment,
            "method": "docker kill --signal=KILL exact job container",
            "container_name": name,
            "job_id": job_id,
            "injected_at_unix": utc_unix(),
            "observed_artifact": artifact,
            "docker_returncode": result.returncode,
            "docker_stdout": result.stdout.strip(),
            "docker_stderr": result.stderr.strip(),
            "violent": True,
        }
        self.evidence["injections"][moment] = record
        self.write_evidence("violent-container-injection", moment=moment, container=name, docker_returncode=result.returncode)

    def publish_pitch(self) -> dict[str, Any]:
        pitch_text = self.args.pitch_file.read_text(encoding="utf-8")
        data = {"title": self.args.title, "pitch_text": pitch_text}
        event = construct_event(
            type=PITCH_TYPE,
            source="urn:ai-factory:producer:mp21-kill-injection-harness",
            actor="urn:ai-factory:actor:human.mp21-builder-operator",
            data=data,
        )
        publisher = EventPublisher(topic="ai-factory.events.v1")
        try:
            metadata = publisher.publish(event)
        finally:
            publisher.close()
        self.evidence["pitch_event"] = event
        self.evidence["pitch_publication"] = {
            "topic": metadata.topic,
            "partition": metadata.partition,
            "offset": metadata.offset,
        }
        self.write_evidence("pitch-published", event_id=event["id"], offset=metadata.offset)
        return event

    def scan_bus(self, root_id: str) -> list[dict[str, Any]]:
        documents: list[dict[str, Any]] = []
        try:
            for item in replay_events("ai-factory.events.v1", timeout_seconds=5):
                document = item.document
                if isinstance(document, dict) and document.get("correlationid") == root_id:
                    documents.append(document)
        except Exception as error:
            self.evidence["warnings"].append(f"bus scan failed at {utc_unix()}: {type(error).__name__}: {error}")
        return documents

    def runtime_checkpoints(self) -> list[tuple[Path, dict[str, Any]]]:
        rows = []
        for path in sorted(self.job_log_root.glob("*.checkpoint.json")):
            document = read_json(path)
            if document:
                rows.append((path, document))
        return rows

    def lifecycle_checkpoints(self) -> list[tuple[Path, dict[str, Any]]]:
        rows = []
        for path in sorted(self.job_log_root.glob("*.lifecycle.json")):
            document = read_json(path)
            if document:
                rows.append((path, document))
        return rows

    @staticmethod
    def artifact_summary(path: Path, document: dict[str, Any]) -> dict[str, Any]:
        return {
            "path": str(path),
            "job_id": document.get("job_id"),
            "actor_identity": document.get("actor_identity"),
            "lifecycle_stage": document.get("lifecycle_stage"),
            "attempt": document.get("attempt"),
            "has_stop_reason": bool((document.get("protocol_result") or {}).get("stop_reason")),
            "usage_accounting": document.get("usage_accounting"),
        }

    def run(self) -> int:
        os.environ["AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"] = self.args.bootstrap_servers
        self.start_dispatcher("initial")
        # ``--start-at-end`` is deliberately used so historical pitches do not
        # redispatch. Publication must therefore wait until the consumer
        # assignment has actually been positioned at the end, otherwise the
        # new pitch could itself be skipped.
        deadline = utc_unix() + 15
        while utc_unix() < deadline:
            try:
                if "start-at-end-initialized" in (self.output_dir / "dispatcher.log").read_text(encoding="utf-8", errors="replace"):
                    break
            except OSError:
                pass
            time.sleep(0.1)
        else:
            self.write_evidence("harness-error", error="dispatcher did not initialize at end before pitch publication")
            return 2
        pitch = self.publish_pitch()
        root_id = pitch["id"]
        deadline = utc_unix() + self.args.timeout_seconds
        terminal = None
        last_bus_scan = 0.0
        chain_events: list[dict[str, Any]] = []

        while utc_unix() < deadline and terminal is None:
            now = utc_unix()
            # Restart only after an intended process injection. Unexpected death
            # is also restarted, but explicitly labeled rather than hidden.
            if self.dispatcher is not None and self.dispatcher.poll() is not None:
                injected = any(record.get("method", "").startswith("SIGKILL dispatcher") for record in self.evidence["injections"].values())
                self.start_dispatcher("restart-after-injected-death" if injected else "restart-after-unexpected-death")

            # (a) Mid-session builder container death. Wait until a real ACP
            # session is progressing, then SIGKILL only the exact job container.
            if "mid-session" not in self.evidence["injections"]:
                for path, document in self.runtime_checkpoints():
                    actor = str(document.get("actor_identity", ""))
                    stage = str(document.get("lifecycle_stage", ""))
                    if "builder.devin" not in actor or stage not in {"acp-session-progress", "acp-spawn-prepared"}:
                        continue
                    job_id = str(document["job_id"])
                    first_seen = self.session_first_seen.setdefault(job_id, now)
                    age = now - first_seen
                    if age >= self.args.mid_session_delay:
                        self.kill_job_container("mid-session", job_id, self.artifact_summary(path, document))
                        break

            # (b) Post-session pre-registration dispatcher death. The runtime
            # checkpoint proves the prompt response exists; absence of the final
            # job record proves registration has not completed locally.
            if "post-session-pre-registration" not in self.evidence["injections"]:
                for path, document in self.runtime_checkpoints():
                    actor = str(document.get("actor_identity", ""))
                    stage = str(document.get("lifecycle_stage", ""))
                    if "builder.devin" not in actor or stage not in {"acp-session-captured", "acp-session-result-retained"}:
                        continue
                    final_path = self.job_log_root / f"{document['job_id']}.json"
                    if not final_path.exists():
                        self.kill_dispatcher_tree("post-session-pre-registration", self.artifact_summary(path, document))
                        break

            # (c) Mid-push/delivery-window dispatcher death. Actual landing is
            # recorded from the lifecycle checkpoint rather than asserted.
            if "mid-push" not in self.evidence["injections"]:
                for path, document in self.lifecycle_checkpoints():
                    if document.get("lifecycle_stage") == "delivery-push-started":
                        artifact = {
                            "path": str(path),
                            "job_id": document.get("job_id"),
                            "lifecycle_stage": document.get("lifecycle_stage"),
                            "branch": (document.get("delivery_context") or {}).get("branch"),
                        }
                        self.kill_dispatcher_tree("mid-push", artifact)
                        break

            # (d) Mid-merge arbitration container death. This targets the
            # merger's real ACP container while arbitration is in progress.
            if "mid-merge-arbitration" not in self.evidence["injections"]:
                for path, document in self.runtime_checkpoints():
                    actor = str(document.get("actor_identity", ""))
                    stage = str(document.get("lifecycle_stage", ""))
                    if "merger.devin" not in actor or stage not in {"acp-session-progress", "acp-spawn-prepared"}:
                        continue
                    job_id = str(document["job_id"])
                    first_seen = self.session_first_seen.setdefault(job_id, now)
                    age = now - first_seen
                    if age >= self.args.mid_session_delay:
                        self.kill_job_container("mid-merge-arbitration", job_id, self.artifact_summary(path, document))
                        break

            if now - last_bus_scan >= self.args.bus_scan_interval:
                chain_events = self.scan_bus(root_id)
                last_bus_scan = now
                types = [event.get("type") for event in chain_events]
                if MERGE in types:
                    terminal = "merged"
                elif INTERVENTION in types:
                    terminal = "escalated"
                if terminal:
                    self.write_evidence("chain-terminal-detected", terminal=terminal, event_types=types)
                    break
            time.sleep(self.args.poll_interval)

        if terminal is None:
            self.write_evidence("harness-timeout", timeout_seconds=self.args.timeout_seconds)
        else:
            self.write_evidence("chain-terminal", terminal=terminal)

        # Stop the machinery after the chain is terminal. This is post-evidence
        # operator cleanup, not one of the violent injections.
        if self.dispatcher is not None and self.dispatcher.poll() is None:
            self.dispatcher.terminate()
            try:
                self.dispatcher.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(self.dispatcher.pid), signal.SIGKILL)
        self.finalize_evidence(root_id, terminal, chain_events)
        return 0 if terminal == "merged" else 2

    def finalize_evidence(self, root_id: str, terminal: str | None, chain_events: list[dict[str, Any]]) -> None:
        if not chain_events:
            chain_events = self.scan_bus(root_id)
        type_counts: dict[str, int] = {}
        duplicate_facts: list[dict[str, Any]] = []
        for event in chain_events:
            event_type = str(event.get("type"))
            type_counts[event_type] = type_counts.get(event_type, 0) + 1
        for event_type in (IMPLEMENTATION, AUDIT, MERGE):
            ids = [event.get("id") for event in chain_events if event.get("type") == event_type]
            if len(ids) != len(set(ids)) or len(ids) > 1:
                duplicate_facts.append({"type": event_type, "ids": ids, "count": len(ids)})

        jobs = []
        for path in sorted(self.job_log_root.glob("*.json")):
            if path.name.endswith((".lifecycle.json", ".delivery.json", ".audit.json", ".merger.json", ".merge-window.json")):
                continue
            document = read_json(path)
            if not document or not document.get("job_id"):
                continue
            jobs.append({
                "path": str(path),
                "job_id": document.get("job_id"),
                "actor_identity": document.get("actor_identity"),
                "attempt": document.get("attempt"),
                "outcome": document.get("outcome"),
                "exit_code": document.get("exit_code"),
                "lifecycle_stage": document.get("lifecycle_stage"),
                "token_total_observed": token_total(document),
                "usage_update_count": (document.get("usage_accounting") or {}).get("usage_update_count"),
                "measurement_basis": ((document.get("usage_accounting") or {}).get("token_measurement") or {}).get("basis"),
                "checkpoint_artifact": path.name.endswith(".checkpoint.json"),
            })

        github = {"checked": False}
        merge_events = [event for event in chain_events if event.get("type") == MERGE]
        implementation_events = [event for event in chain_events if event.get("type") == IMPLEMENTATION]
        if implementation_events:
            data = implementation_events[-1].get("data", {})
            try:
                secret = load_pat_secret()
                pr = find_pr_for_branch(repo=str(data.get("repository")), branch=str(data.get("branch")), secret=secret)
                github = {
                    "checked": True,
                    "repository": data.get("repository"),
                    "branch": data.get("branch"),
                    "implementation_commit": data.get("commit"),
                    "pr": pr,
                    "merge_event_count": len(merge_events),
                    "merge_commit_matches_bus": bool(
                        pr and merge_events and pr.get("merge_commit_sha") == merge_events[-1].get("data", {}).get("merge_commit")
                    ),
                    "pinned_head_matches_implementation": bool(pr and pr.get("head_sha") == data.get("commit")),
                }
            except Exception as error:
                github = {"checked": True, "error": f"{type(error).__name__}: {error}"}

        self.evidence["terminal"] = terminal
        self.evidence["chain_event_type_counts"] = type_counts
        self.evidence["duplicate_fact_scan"] = {
            "duplicate_facts": duplicate_facts,
            "zero_duplicate_completion_facts": not duplicate_facts,
        }
        self.evidence["github_live_verification"] = github
        self.evidence["job_usage_evidence"] = jobs
        self.evidence["recovery_semantics_portable_primitives"] = [
            "bus replay as domain-fact system of record",
            "atomic JSON execution checkpoints",
            "persisted dispatcher retry records",
            "idempotent remote/GitHub terminality reconciliation",
        ]
        self.write_evidence("evidence-finalized", terminal=terminal)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pitch-file", type=Path, required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--state-root", type=Path, default=Path(".factory/dispatcher-state/mp21"))
    parser.add_argument("--bootstrap-servers", default=os.environ.get("AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS", "lenovo.local:9092"))
    parser.add_argument("--timeout-seconds", type=float, default=3600)
    parser.add_argument("--poll-interval", type=float, default=0.05)
    parser.add_argument("--bus-scan-interval", type=float, default=3.0)
    parser.add_argument("--mid-session-delay", type=float, default=20.0)
    parser.add_argument("--first-backoff", type=float, default=2.0)
    parser.add_argument("--second-backoff", type=float, default=4.0)
    args = parser.parse_args()
    return Harness(args).run()


if __name__ == "__main__":
    raise SystemExit(main())
