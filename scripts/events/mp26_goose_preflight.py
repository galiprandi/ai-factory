#!/usr/bin/env python3
"""MP-26 live goose ACP preflight evidence harness.

Runs the real containerized ACP runtime surface for goose catalog entries:
initialize, session creation, prompt, artifact writing, factory mediator MCP
invocation, PromptResponse.usage capture, memory sampling where Docker exposes
it, and exact-secret persistence scanning. Evidence is recorded honestly; this
script does not weaken runtime validation or interpret failure as success.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import re
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from ai_factory_events import EventPublisher, construct_event  # noqa: E402
from ai_factory_events.publishing import BOOTSTRAP_SERVERS_ENV, SMOKE_TOPIC  # noqa: E402
from ai_factory_runtime.catalog import load_actor_catalog  # noqa: E402
from ai_factory_runtime.delivery import CONTAINER_WORKDIR, DeliveryContext  # noqa: E402
from ai_factory_runtime.mediator import HelpRequestMediator  # noqa: E402
from ai_factory_runtime.routing import RoutingConfig  # noqa: E402
from ai_factory_runtime.runtime import AcpDockerRuntime  # noqa: E402

DEFAULT_CATALOG = "contracts/actors/actor-catalog.goose-validation.v1.json"
ARTIFACT_NAME = "preflight_result.json"
ROLES = ("builder", "auditor", "merger", "gatekeeper")


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")


def parse_memory_bytes(text: str) -> int | None:
    first = text.strip().split("/", 1)[0].strip()
    if not first:
        return None
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]+)", first)
    if match is None:
        return None
    value = float(match.group(1))
    unit = match.group(2).lower()
    factors = {
        "b": 1,
        "kb": 1000,
        "mb": 1000**2,
        "gb": 1000**3,
        "kib": 1024,
        "mib": 1024**2,
        "gib": 1024**3,
    }
    factor = factors.get(unit)
    return int(value * factor) if factor else None


def sample_container_memory(container_name: str, samples: list[dict[str, Any]], stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            result = subprocess.run(
                ["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", container_name],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=2,
                check=False,
            )
            if result.returncode == 0:
                observed = parse_memory_bytes(result.stdout)
                if observed is not None:
                    samples.append({"observed_at_unix": time.time(), "bytes": observed, "raw": result.stdout.strip()})
        except Exception:
            pass
        stop.wait(0.5)


def usage_populated(job: dict[str, Any]) -> bool:
    measurement = (job.get("usage_accounting") or {}).get("token_measurement") or {}
    return measurement.get("basis") == "prompt_response_usage" and isinstance(measurement.get("input_tokens"), (int, float)) and isinstance(
        measurement.get("output_tokens"), (int, float)
    )


def mediator_tool_observed(job: dict[str, Any]) -> bool:
    for entry in job.get("session_updates") or []:
        update = entry.get("update") if isinstance(entry, dict) else None
        if not isinstance(update, dict):
            continue
        serialized = json.dumps(update, sort_keys=True)
        if "factory-mediator" in serialized and "request_human_help" in serialized:
            return True
    return False


def secret_values(actor: Any) -> list[bytes]:
    values: list[bytes] = []
    for mount in actor.runtime.auth_mounts:
        path = Path(mount.host_path).expanduser()
        if path.is_file() and any(word in path.name.lower() for word in ("credential", "key", "token", "secret", "password")):
            try:
                raw = path.read_bytes()
            except OSError:
                continue
            for candidate in {raw, raw.strip()}:
                if len(candidate) >= 8 and candidate not in values:
                    values.append(candidate)
    return values


def run_role_preflight(
    *,
    actor: Any,
    role: str,
    run_id: str,
    topic: str,
    publisher: EventPublisher,
    state_root: Path,
    output_dir: Path,
) -> dict[str, Any]:
    job_id = f"mp26-preflight-{role}-{run_id}-{uuid.uuid4().hex[:6]}"
    workdir = state_root / "workdirs" / job_id
    workdir.mkdir(parents=True, exist_ok=True)
    input_text = f"MP-26 goose preflight input for {role}; run {run_id}.\n"
    (workdir / "input.txt").write_text(input_text, encoding="utf-8")

    triggering_event = construct_event(
        type="ai_factory.intake.submitted.v1",
        source="urn:ai-factory:producer:mp26-preflight",
        actor="urn:ai-factory:actor:machine.mp26-preflight",
        subject=f"mp26-preflight/{role}/{run_id}",
        data={
            "title": f"MP-26 goose preflight {role} {run_id}",
            "work_text": "Protocol preflight only; no construction lifecycle is requested.",
            "target_repository": "galiprandi/ai-factory",
            "base_branch": "main",
        },
    )
    prompt = f"""You are running a narrow factory ACP preflight. Work only inside {CONTAINER_WORKDIR}.

Required steps, in order:
1. Read {CONTAINER_WORKDIR}/input.txt.
2. Write valid JSON to exactly {CONTAINER_WORKDIR}/{ARTIFACT_NAME} with keys role, input_sha256, and mediator. role must be "{role}". input_sha256 must be the lowercase SHA-256 hex digest of the exact bytes of input.txt. mediator must initially be the string "artifact-written-before-invocation".
3. Invoke the MCP tool request_human_help exposed by the factory-mediator MCP server exactly once. Use summary "MP-26 goose preflight {role}" and context "protocol capability probe; no human action needed".
4. Finish your turn. Do not modify any other file.
"""
    context = DeliveryContext(
        routing=RoutingConfig(target_repository="galiprandi/ai-factory", base_branch="main"),
        workdir=workdir,
        branch="ai-factory/mp26-preflight",
        actor_name="ai-factory-builder",
        actor_email="ai-factory-builder@ai-factory.local",
        base_sha="0" * 40,
        prepare_receipt={"preflight": True},
        prompt=prompt,
    )
    mediator = HelpRequestMediator(publisher=publisher, triggering_event=triggering_event, actor_urn=actor.actor_urn)
    port = mediator.start()
    mediator_url = f"http://host.docker.internal:{port}/help"
    runtime = AcpDockerRuntime(
        job_log_root=state_root / "job-logs",
        bootstrap_servers=[],
        output_topic=topic,
    )
    samples: list[dict[str, Any]] = []
    stop = threading.Event()
    container_name = f"ai-factory-job-{job_id}"
    sampler = threading.Thread(target=sample_container_memory, args=(container_name, samples, stop), daemon=True)
    sampler.start()
    try:
        result = runtime.run_job(
            actor,
            triggering_event,
            attempt=1,
            delivery=context,
            mediator_url=mediator_url,
            job_id=job_id,
        )
    finally:
        stop.set()
        sampler.join(timeout=2)
        mediator.stop()

    job_log_path = result.log_path
    job = json.loads(job_log_path.read_text(encoding="utf-8"))
    artifact_path = workdir / ARTIFACT_NAME
    artifact_text = artifact_path.read_text(encoding="utf-8") if artifact_path.is_file() else None
    artifact_json = None
    artifact_error = None
    if artifact_text is not None:
        try:
            artifact_json = json.loads(artifact_text)
        except json.JSONDecodeError as error:
            artifact_error = str(error)

    evidence_log_path = output_dir / f"{job_id}.json"
    serialized_job_log = job_log_path.read_bytes()
    secrets = secret_values(actor)
    secret_hits = []
    for value in secrets:
        if value in serialized_job_log:
            secret_hits.append("exact-secret-value-redacted-scan-hit")
    # Never copy a failing artifact into durable evidence. Normal runtime
    # redaction makes this scan pass; a hit is non-overridable negative evidence
    # and remains only in ignored transient dispatcher state for operator cleanup.
    copied_evidence_log = None
    if not secret_hits:
        shutil.copyfile(job_log_path, evidence_log_path)
        copied_evidence_log = str(evidence_log_path)
    peak_memory = max((sample["bytes"] for sample in samples), default=None)
    checks = {
        "acp_initialize_session_prompt_completed": bool(job.get("protocol_result", {}).get("stop_reason")),
        "artifact_written": artifact_json is not None and artifact_json.get("role") == role,
        "mediator_host_received_exactly_once": len(mediator.requests) == 1,
        "mediator_tool_observed_in_acp_updates": mediator_tool_observed(job),
        "prompt_response_usage_populated": usage_populated(job),
        "no_exact_secret_in_evidence_log": not secret_hits,
    }
    report = {
        "schema_version": 1,
        "role": role,
        "actor_catalog_identity": actor.catalog_identity,
        "job_id": job_id,
        "outcome": result.outcome,
        "exit_code": result.exit_code,
        "error": result.error,
        "session_completed": result.session_completed,
        "protocol_result": job.get("protocol_result"),
        "usage_accounting": job.get("usage_accounting"),
        "artifact": {
            "path": str(artifact_path),
            "exists": artifact_path.is_file(),
            "json": artifact_json,
            "parse_error": artifact_error,
        },
        "mediator": {
            "url_shape": "http://host.docker.internal:<ephemeral-port>/help",
            "request_count": len(mediator.requests),
            "requests": mediator.requests,
            "tool_observed_in_acp_updates": mediator_tool_observed(job),
        },
        "memory": {
            "measurement": "maximum observed docker stats sample during the job; sampling can miss instantaneous peaks",
            "sample_count": len(samples),
            "peak_observed_bytes": peak_memory,
            "samples": samples,
        },
        "secret_safety": {
            "scan_rule": "exact bytes and line-trimmed bytes of credential-shaped auth files must not occur in persisted evidence logs",
            "auth_file_count_scanned": len(secrets),
            "exact_secret_hit_count": len(secret_hits),
        },
        "checks": checks,
        "all_checks_passed": all(checks.values()),
        "job_log_evidence_copy": copied_evidence_log,
        "host_job_log": str(job_log_path),
    }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", default=SMOKE_TOPIC)
    parser.add_argument("--bootstrap-servers", default=os.environ.get(BOOTSTRAP_SERVERS_ENV, "lenovo.local:9092"))
    parser.add_argument("--catalog-path", type=Path, default=REPOSITORY_ROOT / DEFAULT_CATALOG)
    parser.add_argument("--output-dir", type=Path, default=Path(".factory/evidence/mp26/preflight"))
    parser.add_argument("--state-root", type=Path, default=Path(".factory/dispatcher-state/mp26-preflight"))
    parser.add_argument("--role", action="append", choices=ROLES, help="run only the named role; repeatable")
    args = parser.parse_args()

    bootstrap_servers = [part.strip() for part in args.bootstrap_servers.split(",") if part.strip()]
    if not bootstrap_servers:
        raise SystemExit("missing bootstrap servers")
    os.environ[BOOTSTRAP_SERVERS_ENV] = ",".join(bootstrap_servers)
    run_id = f"{utc_stamp()}-{uuid.uuid4().hex[:8]}"
    output_dir = args.output_dir / run_id
    state_root = args.state_root / run_id
    output_dir.mkdir(parents=True, exist_ok=True)
    state_root.mkdir(parents=True, exist_ok=True)

    catalog = load_actor_catalog(args.catalog_path)
    selected_roles = tuple(args.role or ROLES)
    actors = []
    for role in selected_roles:
        matches = [actor for actor in catalog.actors if actor.catalog_identity == f"{role}.goose.v1"]
        if len(matches) != 1:
            raise SystemExit(f"catalog must contain exactly one {role}.goose.v1 actor")
        actors.append((role, matches[0]))

    reports = []
    with EventPublisher(topic=args.topic, client_id="mp26-goose-preflight") as publisher:
        for role, actor in actors:
            reports.append(
                run_role_preflight(
                    actor=actor,
                    role=role,
                    run_id=run_id,
                    topic=args.topic,
                    publisher=publisher,
                    state_root=state_root,
                    output_dir=output_dir,
                )
            )

    summary = {
        "schema_version": 1,
        "run_id": run_id,
        "started_evidence": "per-role job started_at_unix values are retained in copied job logs",
        "finished_at": utc_stamp(),
        "catalog_path": str(args.catalog_path),
        "topic": args.topic,
        "roles": reports,
        "all_roles_passed": all(report["all_checks_passed"] for report in reports),
        "state_root": str(state_root),
        "limitations": [
            "memory values are maxima of Docker stats samples, not kernel-exact instantaneous peak measurements",
            "the preflight proves the shared narrow ACP/runtime/MCP surface; role-specific semantic behavior is proven by corpus and lifecycle harnesses",
        ],
    }
    summary_path = output_dir / "preflight-summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"run_id": run_id, "output": str(summary_path), "all_roles_passed": summary["all_roles_passed"]}, sort_keys=True))
    return 0 if summary["all_roles_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
