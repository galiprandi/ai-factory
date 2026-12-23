#!/usr/bin/env python3
"""Controlled MP-21 reproduction of ACP stdio transport teardown escalation.

This is deliberately small and violent-truthful: the controlled child remains
alive after stdin closes, the real installed ``acp`` transport is entered, and
its terminate/kill behavior is measured directly. Docker mode targets only the
uniquely named disposable reproduction container and force-removes that same
container as cleanup; it never touches any other workload.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from acp.transports import spawn_stdio_transport


async def measure_transport(command: list[str], *, shutdown_timeout: float) -> dict[str, Any]:
    started = time.monotonic()
    async with spawn_stdio_transport(
        command[0],
        *command[1:],
        shutdown_timeout=shutdown_timeout,
    ) as (_reader, _writer, process):
        pid = process.pid
        # The transport context is exited immediately, exactly as it is after
        # an ACP prompt response has already been received. The child is then
        # observed while it is slow to exit.
        pass
    finished = time.monotonic()
    return {
        "pid": pid,
        "returncode": process.returncode,
        "elapsed_seconds": finished - started,
        "signalled": isinstance(process.returncode, int) and process.returncode < 0,
    }


def docker_cleanup(name: str) -> dict[str, Any]:
    if shutil.which("docker") is None:
        return {"available": False}
    inspect = subprocess.run(
        ["docker", "inspect", "--format", "{{.State.Status}} {{.State.Running}}", name],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    before = {
        "returncode": inspect.returncode,
        "stdout": inspect.stdout.strip(),
        "stderr": inspect.stderr.strip(),
    }
    removal = subprocess.run(
        ["docker", "rm", "-f", name],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    return {
        "available": True,
        "inspect_after_transport": before,
        "cleanup": {
            "command": ["docker", "rm", "-f", name],
            "returncode": removal.returncode,
            "stdout": removal.stdout.strip(),
            "stderr": removal.stderr.strip(),
        },
    }


async def run_reproduction(*, shutdown_timeout: float, include_docker: bool) -> dict[str, Any]:
    slow_python = [
        "python3",
        "-c",
        "import signal,sys,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); sys.stdin.buffer.read(); time.sleep(3)",
    ]
    result: dict[str, Any] = {
        "schema_version": 1,
        "measured_at_unix": time.time(),
        "shutdown_timeout_seconds": shutdown_timeout,
        "mechanism": "real installed acp.transports.spawn_stdio_transport",
        "direct_slow_exit": await measure_transport(slow_python, shutdown_timeout=shutdown_timeout),
    }
    if include_docker and shutil.which("docker") is not None:
        name = f"ai-factory-mp21-teardown-repro-{uuid.uuid4().hex[:10]}"
        image = "ai-factory-builder-devin:local"
        command = [
            "docker", "run", "--rm", "-i", "--name", name, image,
            "sh", "-c", "trap '' TERM; cat >/dev/null; sleep 4",
        ]
        try:
            result["docker_slow_exit"] = await measure_transport(command, shutdown_timeout=shutdown_timeout)
        except Exception as error:
            result["docker_slow_exit"] = {"error": f"{type(error).__name__}: {error}"}
        result["docker_container_name"] = name
        result["docker_cleanup"] = docker_cleanup(name)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--shutdown-timeout", type=float, default=0.5)
    parser.add_argument("--no-docker", action="store_true")
    args = parser.parse_args()
    document = asyncio.run(
        run_reproduction(shutdown_timeout=args.shutdown_timeout, include_docker=not args.no_docker)
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(document, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(document, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
