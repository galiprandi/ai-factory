"""Ephemeral containerized ACP execution runtime for dispatcher jobs."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import acp
from acp.schema import Implementation, TextContentBlock

from ai_factory_runtime.catalog import ActorEntry

DEFAULT_JOB_LOG_ROOT = Path(".factory/dispatcher-state/job-logs")


class DockerUnavailableError(RuntimeError):
    """Docker cannot be used; dispatcher startup must fail closed."""


@dataclass(frozen=True)
class JobResult:
    job_id: str
    outcome: str
    exit_code: int | None
    error: str | None
    log_path: Path
    started_at: float
    finished_at: float


class RecordingClient:
    """Minimal ACP client that records session update summaries."""

    def __init__(self) -> None:
        self.session_updates: list[dict[str, Any]] = []

    async def session_update(self, session_id: str, update: Any, **_kwargs: Any) -> None:
        rendered = update.model_dump(mode="json", by_alias=True, exclude_none=True) if hasattr(update, "model_dump") else repr(update)
        self.session_updates.append({"session_id": session_id, "update": rendered})


def check_docker_available() -> None:
    try:
        result = subprocess.run(
            ["docker", "version", "--format", "{{.Server.Version}}"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise DockerUnavailableError(f"docker is unavailable: {type(error).__name__}: {error}") from error
    if result.returncode != 0:
        raise DockerUnavailableError(
            "docker is unavailable or the current user cannot access the daemon: "
            + result.stderr.strip()
        )


def _safe_log_text(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=True, sort_keys=True)
    except Exception:
        return repr(value)


class AcpDockerRuntime:
    """Drive one ephemeral Docker container as an ACP stdio subprocess."""

    def __init__(
        self,
        *,
        job_log_root: str | Path = DEFAULT_JOB_LOG_ROOT,
        bootstrap_servers: list[str] | None = None,
        output_topic: str,
        fixture_mode: str = "success",
    ):
        self.job_log_root = Path(job_log_root)
        self.bootstrap_servers = list(bootstrap_servers or [])
        self.output_topic = output_topic
        self.fixture_mode = fixture_mode

    def _host_mappings(self) -> list[str]:
        """Map bootstrap hostnames into containers using host-side resolution.

        Kafka clients reconnect to advertised listener hostnames after bootstrap.
        Passing the resolved host address through ``--add-host`` keeps the broker
        hostname stable inside an otherwise isolated bridge-network container.
        Resolution failure is not hidden; Docker simply runs without that optional
        mapping and the job outcome will visibly fail.
        """

        mappings: list[str] = []
        seen: set[str] = set()
        for server in self.bootstrap_servers:
            host = server.rsplit(":", 1)[0].strip("[]")
            if not host or host in seen or host.replace(".", "").isdigit():
                continue
            seen.add(host)
            try:
                address = socket.gethostbyname(host)
            except OSError:
                continue
            mappings.append(f"{host}:{address}")
        return mappings

    def docker_args(self, actor: ActorEntry, job_id: str = "unassigned") -> list[str]:
        spec = actor.runtime
        args = [
            "run",
            "--rm",
            "-i",
            "--name",
            f"ai-factory-job-{job_id}",
            "--network",
            "bridge",
            "--cpus",
            spec.cpu_limit,
            "--memory",
            spec.memory_limit,
            "--pids-limit",
            str(spec.pids_limit),
            "--security-opt",
            "no-new-privileges",
            "--cap-drop",
            "ALL",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=16m",
        ]
        for mapping in self._host_mappings():
            args.extend(["--add-host", mapping])
        args.extend(
            [
                "-e",
                "AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS=" + ",".join(self.bootstrap_servers),
                "-e",
                "AI_FACTORY_OUTPUT_TOPIC=" + self.output_topic,
                "-e",
                "AI_FACTORY_ECHO_ACTOR_URN=" + actor.actor_urn,
                spec.image,
                *spec.command,
            ]
        )
        return args

    async def _run_async(self, actor: ActorEntry, triggering_event: dict[str, Any], job_id: str) -> dict[str, Any]:
        client = RecordingClient()
        protocol_messages: list[dict[str, Any]] = []

        def observer(event: Any) -> None:
            protocol_messages.append(
                {
                    "direction": str(event.direction),
                    "message": event.message,
                }
            )

        prompt = json.dumps(
            {
                "instruction": "echo_fixture_completion",
                "fixture_mode": self.fixture_mode,
                "triggering_event": triggering_event,
            },
            ensure_ascii=True,
            sort_keys=True,
        )
        command = "docker"
        args = self.docker_args(actor, job_id)
        process = None
        stderr_task: asyncio.Task[str] | None = None
        stderr_text = ""
        protocol_result: dict[str, Any] = {}
        failure: str | None = None
        timed_out = False

        try:
            async with acp.spawn_agent_process(
                client,
                command,
                *args,
                transport_kwargs={"shutdown_timeout": 0.5},
                observers=[observer],
            ) as (connection, process):
                if process.stderr is not None:
                    async def read_stderr() -> str:
                        data = await process.stderr.read()
                        return data.decode("utf-8", errors="replace")
                    stderr_task = asyncio.create_task(read_stderr())

                async def drive_agent() -> dict[str, Any]:
                    initialized = await connection.initialize(
                        protocol_version=acp.PROTOCOL_VERSION,
                        client_info=Implementation(name="ai-factory-dispatcher", version="mp1213-fixture"),
                    )
                    session = await connection.new_session(cwd="/", mcp_servers=[])
                    response = await connection.prompt(
                        session_id=session.session_id,
                        prompt=[TextContentBlock(text=prompt)],
                    )
                    return {
                        "protocol_version": initialized.protocol_version,
                        "session_id": session.session_id,
                        "stop_reason": response.stop_reason,
                    }

                try:
                    protocol_result = await asyncio.wait_for(
                        drive_agent(), timeout=actor.runtime.timeout_seconds
                    )
                except asyncio.TimeoutError:
                    timed_out = True
                    failure = f"job exceeded timeout_seconds={actor.runtime.timeout_seconds}"
                except Exception as error:
                    failure = f"ACP/container interaction failed: {type(error).__name__}: {error}"

        except Exception as error:
            failure = failure or f"container spawn failed: {type(error).__name__}: {error}"

        # The agent normally remains alive after returning its prompt response;
        # closing stdin in the transport context is what lets it exit. Wait for
        # process termination first, then collect stderr through EOF instead of
        # discarding still-open pipe contents as empty output.
        if stderr_task is not None:
            try:
                stderr_text = await asyncio.wait_for(stderr_task, timeout=1.0)
            except Exception:
                stderr_task.cancel()
                stderr_text = ""

        exit_code = process.returncode if process is not None else None
        cleanup_result = None
        # A timed-out agent may be blocked in user code and therefore never
        # observe stdin EOF. The attached docker client exiting is not enough
        # evidence that the daemon-side container stopped, so explicitly remove
        # the uniquely named fixture job container. This is scoped only to the
        # job name this runtime just created; it is not broad Docker mutation.
        if timed_out:
            container_name = f"ai-factory-job-{job_id}"
            try:
                cleanup = subprocess.run(
                    ["docker", "rm", "-f", container_name],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=3,
                    check=False,
                )
                cleanup_result = {
                    "returncode": cleanup.returncode,
                    "stdout": cleanup.stdout.strip(),
                    "stderr": cleanup.stderr.strip(),
                }
                if cleanup.returncode == 0:
                    exit_code = None
            except Exception as error:
                cleanup_result = {"error": f"{type(error).__name__}: {error}"}
        if timed_out:
            outcome = "timeout"
        elif failure is not None and exit_code in (None, 0):
            outcome = "protocol-error"
        elif exit_code != 0:
            outcome = "exit-error"
            failure = failure or f"container exited with status {exit_code}"
        elif failure is not None:
            outcome = "protocol-error"
        else:
            outcome = "exited"

        return {
            "job_id": job_id,
            "outcome": outcome,
            "exit_code": exit_code,
            "error": failure,
            "docker_command": [command, *args],
            "protocol_result": protocol_result,
            "protocol_message_count": len(protocol_messages),
            "protocol_methods": [
                str(message.get("message", {}).get("method", "response"))
                for message in protocol_messages
            ],
            "protocol_exchanges": protocol_messages,
            "session_updates": client.session_updates,
            "container_stderr": stderr_text,
            "timeout_container_cleanup": cleanup_result,
            "prompt_sha256": __import__("hashlib").sha256(prompt.encode("utf-8")).hexdigest(),
        }

    def run_job(self, actor: ActorEntry, triggering_event: dict[str, Any], *, attempt: int) -> JobResult:
        """Run exactly one ephemeral job and retain a structured local JSON log."""

        event_key = str(triggering_event["id"])
        job_id = f"{event_key}-attempt-{attempt}-{uuid.uuid4().hex[:8]}"
        started = time.time()
        self.job_log_root.mkdir(parents=True, exist_ok=True)
        log_path = self.job_log_root / f"{job_id}.json"
        try:
            details = asyncio.run(self._run_async(actor, triggering_event, job_id))
        except Exception as error:
            details = {
                "job_id": job_id,
                "outcome": "runtime-error",
                "exit_code": None,
                "error": f"runtime implementation failed: {type(error).__name__}: {error}",
                "protocol_exchanges": [],
                "session_updates": [],
                "container_stderr": "",
            }
        finished = time.time()
        details.update(
            {
                "schema_version": 1,
                "actor_catalog_identity": actor.catalog_identity,
                "actor_identity": actor.actor_urn,
                "triggering_event_id": event_key,
                "attempt": attempt,
                "started_at_unix": started,
                "finished_at_unix": finished,
                "duration_seconds": finished - started,
                "resource_limits": {
                    "cpus": actor.runtime.cpu_limit,
                    "memory": actor.runtime.memory_limit,
                    "pids": actor.runtime.pids_limit,
                    "timeout_seconds": actor.runtime.timeout_seconds,
                },
            }
        )
        temporary = log_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(details, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, log_path)
        return JobResult(
            job_id=job_id,
            outcome=str(details["outcome"]),
            exit_code=details.get("exit_code"),
            error=details.get("error"),
            log_path=log_path,
            started_at=started,
            finished_at=finished,
        )
