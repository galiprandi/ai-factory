#!/usr/bin/env python3
"""MP-12/13 smoke-only mechanical evidence harness.

This harness writes exclusively to ``ai-factory.smoke.v1``. It never writes to
``ai-factory.events.v1`` or ``ai-factory.deadletter.v1``. Resolution facts are
published by invoking the existing generic event CLI as a subprocess.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

from confluent_kafka import Consumer, TopicPartition

REPO = Path(__file__).resolve().parent.parent.parent
EVIDENCE_ROOT = REPO / ".factory" / "evidence" / "mp1213"
BOOTSTRAP = os.environ.get("AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS", "lenovo.local:9092")
SMOKE = "ai-factory.smoke.v1"
EVENTS = "ai-factory.events.v1"
DEADLETTER = "ai-factory.deadletter.v1"
PYTHON = REPO / ".venv" / "bin" / "python"
TRIGGER_TYPE = "ai_factory.contract_fixture.recorded.v1"
REQUESTED = "ai_factory.human_intervention.requested.v1"
RESOLVED = "ai_factory.human_intervention.resolved.v1"


def run_json(command: list[str], *, env: dict[str, str] | None = None, timeout: float = 15) -> tuple[int, str, str]:
    result = subprocess.run(command, cwd=REPO, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    return result.returncode, result.stdout, result.stderr


def watermarks() -> dict[str, int]:
    consumer = Consumer({
        "bootstrap.servers": BOOTSTRAP,
        "group.id": f"mp1213-watermark-probe-{uuid.uuid4().hex}",
        "enable.auto.commit": False,
        "socket.timeout.ms": 5000,
    })
    try:
        result = {}
        metadata = consumer.list_topics(timeout=8)
        for topic in (EVENTS, DEADLETTER, SMOKE):
            total = 0
            for partition in metadata.topics[topic].partitions:
                low, high = consumer.get_watermark_offsets(TopicPartition(topic, partition), timeout=8)
                total += high - low
            result[topic] = total
        return result
    finally:
        consumer.close()


def scan_smoke() -> list[dict]:
    sys.path.insert(0, str(REPO))
    from ai_factory_events import replay_events

    return [message.document for message in replay_events(SMOKE, bootstrap_servers=[BOOTSTRAP], timeout_seconds=12) if isinstance(message.document, dict)]


def wait_for(predicate, description: str, timeout: float = 30, interval: float = 0.1):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError(f"timed out waiting for {description}")


def read_state(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class DispatcherProcess:
    def __init__(self, name: str, mode: str, state_dir: Path, *, start_at_end: bool = True, catalog_path: Path | None = None, group_id: str | None = None):
        self.name = name
        self.state_dir = state_dir
        state_dir.mkdir(parents=True, exist_ok=True)
        self.stdout_path = state_dir / f"dispatcher-{name}.stdout.log"
        self.stderr_path = state_dir / f"dispatcher-{name}.stderr.log"
        self.stdout_file = self.stdout_path.open("w", encoding="utf-8")
        self.stderr_file = self.stderr_path.open("w", encoding="utf-8")
        command = [
            str(PYTHON),
            "scripts/events/dispatcher_cli.py",
            "run",
            "--topic", SMOKE,
            "--bootstrap-servers", BOOTSTRAP,
            "--group-id", group_id or f"mp1213-evidence-{name}-{uuid.uuid4().hex[:8]}",
            "--state-path", str(state_dir / "dedup.json"),
            "--job-log-root", str(state_dir / "jobs"),
            "--backoff-seconds", "0.2", "0.4",
            "--poll-seconds", "0.05",
            "--fixture-mode", mode,
        ]
        if start_at_end:
            command.append("--start-at-end")
        if catalog_path is not None:
            command.extend(["--catalog-path", str(catalog_path)])
        env = dict(os.environ)
        env["AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"] = BOOTSTRAP
        self.process = subprocess.Popen(command, cwd=REPO, env=env, stdout=self.stdout_file, stderr=self.stderr_file, start_new_session=True)
        self.command = command

    def stop(self) -> int | None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=2)
        self.stdout_file.close()
        self.stderr_file.close()
        return self.process.returncode

    def stdout(self) -> str:
        return self.stdout_path.read_text(encoding="utf-8") if self.stdout_path.exists() else ""

    def stderr(self) -> str:
        return self.stderr_path.read_text(encoding="utf-8") if self.stderr_path.exists() else ""


def publish_trigger(label: str, sequence: int, subject: str) -> tuple[str, int]:
    event_id = str(uuid.uuid4())
    payload_path = EVIDENCE_ROOT / f"payload-{label}.json"
    payload_path.write_text(json.dumps({"fixture_label": f"fixture-{label}", "sequence_number": sequence}) + "\n", encoding="utf-8")
    env = dict(os.environ)
    env["AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"] = BOOTSTRAP
    env["AI_FACTORY_ACTOR"] = "evidence.operator"
    rc, stdout, stderr = run_json([
        str(PYTHON), "scripts/events/event_cli.py", "publish",
        "--type", TRIGGER_TYPE,
        "--data-file", str(payload_path),
        "--topic", SMOKE,
        "--subject", subject,
        "--id", event_id,
    ], env=env)
    if rc != 0:
        raise AssertionError(f"trigger publish failed rc={rc}: {stderr}\n{stdout}")
    offset = json.loads(stdout)["delivery"]["offset"]
    return event_id, offset



def republish_complete_event(document: dict, label: str) -> tuple[str, int]:
    path = EVIDENCE_ROOT / f"republish-{label}.json"
    path.write_text(json.dumps(document, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
    env = dict(os.environ)
    env["AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"] = BOOTSTRAP
    rc, stdout, stderr = run_json([
        str(PYTHON), "scripts/events/event_cli.py", "publish-file", str(path),
        "--topic", SMOKE,
    ], env=env)
    if rc != 0:
        raise AssertionError(f"complete event republish failed rc={rc}: {stderr}\n{stdout}")
    return document["id"], json.loads(stdout)["delivery"]["offset"]

def publish_resolution(request: dict, trigger_id: str) -> tuple[str, int]:
    resolution_id = str(uuid.uuid4())
    payload_path = EVIDENCE_ROOT / "resolution-payload.json"
    payload_path.write_text(json.dumps({
        "resolution": "Evidence operator corrected the fixture condition and approved re-dispatch.",
        "chosen_option": "approve re-dispatch of the original triggering event",
    }) + "\n", encoding="utf-8")
    env = dict(os.environ)
    env["AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS"] = BOOTSTRAP
    env["AI_FACTORY_ACTOR"] = "evidence.operator"
    rc, stdout, stderr = run_json([
        str(PYTHON), "scripts/events/event_cli.py", "publish",
        "--type", RESOLVED,
        "--data-file", str(payload_path),
        "--topic", SMOKE,
        "--subject", f"intervention-resolution/{request['id']}",
        "--id", resolution_id,
        "--correlation-id", trigger_id,
        "--causation-id", request["id"],
    ], env=env)
    if rc != 0:
        raise AssertionError(f"CLI resolution publish failed rc={rc}: {stderr}\n{stdout}")
    return resolution_id, json.loads(stdout)["delivery"]["offset"]


def fixture_containers() -> list[str]:
    rc, stdout, _stderr = run_json(["docker", "ps", "-a", "--filter", "ancestor=ai-factory-echo-fixture-actor:local", "--format", "{{.ID}} {{.Status}} {{.Names}}"])
    return [line for line in stdout.splitlines() if line.strip()] if rc == 0 else ["docker ps failed"]


def cleanup_fixture_containers() -> None:
    rc, stdout, _ = run_json(["docker", "ps", "-q", "--filter", "ancestor=ai-factory-echo-fixture-actor:local"])
    if rc == 0:
        for container in stdout.split():
            subprocess.run(["docker", "kill", container], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def event_caused_by(docs: list[dict], trigger_id: str, event_type: str) -> dict | None:
    for document in docs:
        if document.get("type") == event_type and document.get("causationid", "").lower() == trigger_id.lower():
            return document
    return None


def state_record(state_dir: Path, trigger_id: str) -> dict:
    return read_state(state_dir / "dedup.json")["records"][trigger_id]


def assert_success_scenario(run_id: str) -> dict:
    name = f"success-{run_id}"
    state_dir = EVIDENCE_ROOT / name
    process = DispatcherProcess(name, "success", state_dir)
    try:
        wait_for(lambda: "startup-validated" in process.stdout(), "success dispatcher startup")
        trigger, trigger_offset = publish_trigger(f"e2e{run_id}", 1, "contract-fixture/mp1213-e2e")
        wait_for(lambda: (state_dir / "dedup.json").exists() and state_record(state_dir, trigger).get("status") == "succeeded", "success completion", 25)
        docs = scan_smoke()
        completion = event_caused_by(docs, trigger, TRIGGER_TYPE)
        assert completion is not None, "expected completion fact absent"
        logs = list((state_dir / "jobs").glob("*.json"))
        assert len(logs) == 1, f"expected one success job log, got {len(logs)}"
        job_log = json.loads(logs[0].read_text(encoding="utf-8"))
        assert job_log["outcome"] == "exited" and job_log["exit_code"] == 0
        assert job_log["protocol_message_count"] >= 6 and job_log["protocol_exchanges"]
        assert "received fixture prompt" in job_log["container_stderr"]
        command_text = " ".join(job_log["docker_command"])
        assert "--rm" in command_text and "--privileged" not in command_text and "no-new-privileges" in command_text
        assert not fixture_containers(), f"ephemeral containers remain: {fixture_containers()}"
        return {"trigger": trigger, "trigger_offset": trigger_offset, "completion": completion["id"], "job_log": str(logs[0])}
    finally:
        process.stop()


def assert_concurrency_scenario(run_id: str) -> dict:
    name = f"concurrency-{run_id}"
    state_dir = EVIDENCE_ROOT / name
    process = DispatcherProcess(name, "success", state_dir)
    try:
        wait_for(lambda: "startup-validated" in process.stdout(), "concurrency dispatcher startup")
        first, _ = publish_trigger(f"conca{run_id}", 1, "contract-fixture/mp1213-concurrency-a")
        second, _ = publish_trigger(f"concb{run_id}", 1, "contract-fixture/mp1213-concurrency-b")
        wait_for(lambda: (state_dir / "dedup.json").exists()
               and state_record(state_dir, first).get("status") == "succeeded"
               and state_record(state_dir, second).get("status") == "succeeded", "two concurrent triggers success", 45)
        intervals = []
        for path in (state_dir / "jobs").glob("*.json"):
            document = json.loads(path.read_text(encoding="utf-8"))
            intervals.append((document["started_at_unix"], document["finished_at_unix"], document["triggering_event_id"]))
        assert len(intervals) == 2, f"expected exactly two job logs, got {len(intervals)}"
        intervals.sort()
        overlap = intervals[0][1] > intervals[1][0]
        assert not overlap, f"job intervals overlap: {intervals}"
        return {"triggers": [first, second], "intervals": intervals, "strictly_serial": True}
    finally:
        process.stop()


def failure_scenario(mode: str, run_id: str, catalog_path: Path) -> dict:
    name = f"failure-{mode}-{run_id}"
    state_dir = EVIDENCE_ROOT / name
    group_id = f"mp1213-evidence-{name}"
    process = DispatcherProcess(name, mode, state_dir, catalog_path=catalog_path, group_id=group_id)
    try:
        wait_for(lambda: "startup-validated" in process.stdout(), f"{mode} dispatcher startup")
        trigger, _ = publish_trigger(f"{mode}{run_id}", 1, f"contract-fixture/mp1213-{mode}")
        wait_for(lambda: (state_dir / "dedup.json").exists() and state_record(state_dir, trigger).get("status") == "escalated", f"{mode} escalation", 35)
        docs = scan_smoke()
        request = event_caused_by(docs, trigger, REQUESTED)
        assert request is not None, f"{mode}: intervention request absent"
        job_logs = sorted((state_dir / "jobs").glob("*.json"))
        assert len(job_logs) == 3, f"{mode}: expected 3 retained job logs, got {len(job_logs)}"
        outcomes = [json.loads(path.read_text(encoding="utf-8"))["outcome"] for path in job_logs]
        stdout = process.stdout()
        assert stdout.count("retry-scheduled") == 2, f"{mode}: retry schedule missing first/second backoff evidence"
        assert '"next_attempt_in_seconds": 0.2' in stdout and '"next_attempt_in_seconds": 0.4' in stdout
        if mode == "crash":
            assert outcomes == ["exit-error"] * 3, outcomes
        elif mode == "hang":
            assert outcomes == ["timeout"] * 3, outcomes
        elif mode == "no-fact":
            assert outcomes == ["exited"] * 3, outcomes
            assert "missing-expected-fact" in state_record(state_dir, trigger)["last_failure"]
        assert not fixture_containers(), f"{mode}: ephemeral containers remain: {fixture_containers()}"
        return {
            "trigger": trigger,
            "request": request,
            "job_log_count": len(job_logs),
            "outcomes": outcomes,
            "stdout": str(process.stdout_path),
            "group_id": group_id,
        }
    finally:
        process.stop()


def assert_resolution_loop(run_id: str, failure_result: dict) -> dict:
    trigger = failure_result["trigger"]
    request = failure_result["request"]
    name = f"resolution-{run_id}"
    original_state = EVIDENCE_ROOT / f"failure-no-fact-{run_id}"
    # Reuse the persistent dedup store. Start at the current end so the
    # resolution is the next live fact consumed; this avoids replaying
    # unrelated historical smoke fixtures into the isolated scenario store.
    state_dir = original_state
    stdout_original = ""
    process = DispatcherProcess(name, "success", state_dir, start_at_end=True)
    try:
        wait_for(lambda: "start-at-end-initialized" in process.stdout(), "resolution dispatcher initialized")
        resolution, resolution_offset = publish_resolution(request, trigger)
        wait_for(lambda: state_record(state_dir, trigger).get("status") == "succeeded", "resolution-triggered redispatch success", 35)
        record = state_record(state_dir, trigger)
        assert record["redispatch_count"] == 1
        docs = scan_smoke()
        completion = event_caused_by(docs, trigger, TRIGGER_TYPE)
        assert completion is not None
        return {
            "resolution": resolution,
            "resolution_offset": resolution_offset,
            "completion_after_resolution": completion["id"],
            "redispatch_count": record["redispatch_count"],
            "resolution_published_by": "scripts/events/event_cli.py publish",
        }
    finally:
        process.stop()
        (state_dir / "dispatcher-before-resolution.stdout.log").write_text(stdout_original, encoding="utf-8")


def assert_idempotency(run_id: str, catalog_path: Path) -> dict:
    name = f"idempotency-{run_id}"
    state_dir = EVIDENCE_ROOT / name
    group_id = f"mp1213-evidence-{name}"
    process = DispatcherProcess(name, "hang", state_dir, catalog_path=catalog_path)
    try:
        wait_for(lambda: "startup-validated" in process.stdout(), "idempotency dispatcher startup")
        trigger, _ = publish_trigger(f"idem{run_id}", 1, "contract-fixture/mp1213-idempotency")
        wait_for(lambda: "job-launching" in process.stdout(), "first hang job launch record", 15)
        first_log_count = len(list((state_dir / "jobs").glob("*.json"))) if (state_dir / "jobs").exists() else 0
        first_stdout = process.stdout()
        process.stop()
        cleanup_fixture_containers()
        restarted = DispatcherProcess(name + "-restart", "hang", state_dir, start_at_end=True, catalog_path=catalog_path)
        try:
            wait_for(lambda: "start-at-end-initialized" in restarted.stdout(), "idempotency restart initialized", 15)
            original_event = state_record(state_dir, trigger)["triggering_event"]
            republish_complete_event(original_event, trigger)
            time.sleep(3)
            second_log_count = len(list((state_dir / "jobs").glob("*.json"))) if (state_dir / "jobs").exists() else 0
            assert second_log_count == first_log_count, (
                f"duplicate completion/log mutation suspected: before={first_log_count}, after={second_log_count}"
            )
            assert first_stdout.count("job-launching") == 1
            assert "trigger-deduplicated" in restarted.stdout(), "restart did not prove persistent dedup for the redelivered trigger"
            assert "job-launching" not in restarted.stdout(), "restart launched a duplicate job"
            record = state_record(state_dir, trigger)
            assert record["status"] == "running", f"crashed dispatch state unexpectedly mutated: {record['status']}"
            return {
                "trigger": trigger,
                "job_logs_before_restart": first_log_count,
                "job_logs_after_restart": second_log_count,
                "launch_records_before_restart": first_stdout.count("job-launching"),
                "launch_records_after_restart": restarted.stdout().count("job-launching"),
            }
        finally:
            restarted.stop()
            cleanup_fixture_containers()
    finally:
        if process.process.poll() is None:
            process.stop()


def assert_failure_closed(run_id: str) -> dict:
    result = {}
    corrupt = EVIDENCE_ROOT / "corrupt-catalog.json"
    corrupt.write_text("{not-json", encoding="utf-8")
    rc, stdout, stderr = run_json([str(PYTHON), "scripts/events/dispatcher_cli.py", "check", "--catalog-path", str(corrupt)])
    result["corrupt_catalog"] = {"rc": rc, "stderr_tail": stderr[-500:], "fails_closed": rc == 70 and "malformed JSON" in stderr}
    assert result["corrupt_catalog"]["fails_closed"]

    env = dict(os.environ)
    env["PATH"] = "/nonexistent"
    rc, stdout, stderr = run_json([str(PYTHON), "scripts/events/dispatcher_cli.py", "check"], env=env)
    result["docker_unavailable"] = {"rc": rc, "stderr_tail": stderr[-500:], "fails_closed": rc == 70 and "docker is unavailable" in stderr}
    assert result["docker_unavailable"]["fails_closed"]

    broker_dir = EVIDENCE_ROOT / f"broker-down-{run_id}"
    broker_dir.mkdir(exist_ok=True)
    rc, stdout, stderr = run_json([
        str(PYTHON), "scripts/events/dispatcher_cli.py", "run",
        "--topic", SMOKE,
        "--bootstrap-servers", "127.0.0.1:1",
        "--group-id", f"mp1213-brokerdown-{run_id}",
        "--state-path", str(broker_dir / "dedup.json"),
        "--job-log-root", str(broker_dir / "jobs"),
    ], timeout=10)
    result["broker_down"] = {"rc": rc, "stderr_tail": stderr[-700:], "fails_closed": rc == 70 and "broker metadata startup check failed closed" in stderr}
    assert result["broker_down"]["fails_closed"]
    return result


def main() -> int:
    run_id = uuid.uuid4().hex[:8]
    if EVIDENCE_ROOT.exists():
        shutil.rmtree(EVIDENCE_ROOT)
    EVIDENCE_ROOT.mkdir(parents=True)
    before = watermarks()
    summary = {"run_id": run_id, "bootstrap": BOOTSTRAP, "watermarks_before": before, "scenarios": {}}
    processes = []
    try:
        # Evidence catalog copy keeps the canonical entry but shortens only the
        # job timeout so hang evidence stays time-boxed.
        catalog = json.loads((REPO / "contracts/actors/actor-catalog.v1.json").read_text(encoding="utf-8"))
        catalog["actors"][0]["runtime"]["timeout_seconds"] = 8
        evidence_catalog = EVIDENCE_ROOT / "actor-catalog-timeout-8s.json"
        evidence_catalog.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")

        summary["scenarios"]["end_to_end"] = assert_success_scenario(run_id)
        summary["scenarios"]["concurrency"] = assert_concurrency_scenario(run_id)
        failures = {}
        for mode in ("crash", "hang", "no-fact"):
            failures[mode] = failure_scenario(mode, run_id, evidence_catalog)
        summary["scenarios"]["failure_matrix"] = failures
        summary["scenarios"]["resolution_loop"] = assert_resolution_loop(run_id, failures["no-fact"])
        summary["scenarios"]["idempotency"] = assert_idempotency(run_id, evidence_catalog)
        summary["scenarios"]["failure_closed"] = assert_failure_closed(run_id)

        after = watermarks()
        summary["watermarks_after"] = after
        delta = {topic: after[topic] - before[topic] for topic in before}
        summary["watermark_delta"] = delta
        expected_smoke_delta = 16
        summary["smoke_delta_accounting"] = {
            "expected": expected_smoke_delta,
            "actual": delta[SMOKE],
            "breakdown": {
                "end_to_end_trigger_plus_completion": 2,
                "concurrency_two_triggers_plus_two_completions": 4,
                "crash_trigger_plus_intervention": 2,
                "hang_trigger_plus_intervention": 2,
                "no_fact_trigger_intervention_resolution_completion": 4,
                "idempotency_trigger_plus_exact_redelivery": 2,
            },
        }
        assert delta[EVENTS] == 0, f"events watermark changed: {delta[EVENTS]}"
        assert delta[DEADLETTER] == 0, f"deadletter watermark changed: {delta[DEADLETTER]}"
        assert after[EVENTS] == 4, f"events count is not exactly 4: {after[EVENTS]}"
        assert after[DEADLETTER] == 0, f"deadletter count is not exactly 0: {after[DEADLETTER]}"
        assert delta[SMOKE] == expected_smoke_delta, f"smoke delta mismatch: {delta[SMOKE]} != {expected_smoke_delta}"
        summary["result"] = "PASS"
    except Exception as error:
        summary["result"] = "FAIL"
        summary["error"] = f"{type(error).__name__}: {error}"
        try:
            summary["watermarks_after_partial"] = watermarks()
        except Exception as watermark_error:
            summary["watermark_error"] = str(watermark_error)
    finally:
        cleanup_fixture_containers()
    (EVIDENCE_ROOT / "summary.json").write_text(json.dumps(summary, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=True, indent=2, sort_keys=True))
    return 0 if summary["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
