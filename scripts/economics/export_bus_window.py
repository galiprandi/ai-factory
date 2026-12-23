#!/usr/bin/env python3
"""Export a finite raw factory-bus window through the repository event CLI.

The export is read-only: the underlying CLI uses manual partition assignment,
never subscribes, and never commits consumer offsets.  The JSONL bytes are
preserved exactly as emitted so downstream analysis can be reproduced from the
committed artifact rather than from operator memory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
EVENT_CLI = REPOSITORY_ROOT / "scripts" / "events" / "event_cli.py"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", default="ai-factory.events.v1")
    parser.add_argument("--count", type=int, default=500, help="maximum newest messages exported")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--timeout-seconds", type=float, default=20.0)
    args = parser.parse_args()

    bootstrap = os.environ.get("AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS")
    if not bootstrap:
        print("AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS is required", file=sys.stderr)
        return 3

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "bus-window.jsonl"
    stderr_path = output_dir / "bus-export.stderr.txt"
    manifest_path = output_dir / "bus-window-manifest.json"

    command = [
        sys.executable,
        str(EVENT_CLI),
        "tail",
        args.topic,
        "-n",
        str(args.count),
        "--timeout-seconds",
        str(args.timeout_seconds),
    ]
    completed = subprocess.run(
        command,
        cwd=REPOSITORY_ROOT,
        env={**os.environ, "AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS": bootstrap},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    stderr_path.write_bytes(completed.stderr)
    if completed.returncode != 0:
        print(f"event CLI tail failed with exit {completed.returncode}; stderr retained at {stderr_path}", file=sys.stderr)
        return completed.returncode

    output_path.write_bytes(completed.stdout)
    rows = []
    for line in completed.stdout.splitlines():
        if line.strip():
            rows.append(json.loads(line))
    offsets = [row.get("offset") for row in rows if isinstance(row.get("offset"), int)]
    manifest = {
        "schema_version": 1,
        "exported_at": utc_now(),
        "topic": args.topic,
        "bootstrap_servers": bootstrap,
        "requested_count": args.count,
        "row_count": len(rows),
        "first_offset": min(offsets) if offsets else None,
        "last_offset": max(offsets) if offsets else None,
        "sha256": hashlib.sha256(completed.stdout).hexdigest(),
        "output_file": output_path.name,
        "stderr_file": stderr_path.name,
        "export_command": [
            "scripts/events/event_cli.py",
            "tail",
            args.topic,
            "-n",
            str(args.count),
            "--timeout-seconds",
            str(args.timeout_seconds),
        ],
        "read_semantics": "finite manually assigned tail; no subscription and no offset commits",
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(manifest, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
