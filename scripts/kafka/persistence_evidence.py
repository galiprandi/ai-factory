#!/usr/bin/env python3

import json
import subprocess
import sys

from common import run_command, write_json_report

OPERATION = "redpanda persistence evidence"
REDPANDA_DATA_PATH = "/var/lib/redpanda/data"


def docker(args: list[str]) -> str:
    try:
        result = subprocess.run(
            ["docker", *args],
            check=False,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as error:
        raise RuntimeError("The docker CLI is not available on PATH.") from error

    if result.returncode != 0:
        stderr = result.stderr.strip() or "no stderr output"
        raise RuntimeError(f"docker {' '.join(args)} failed with exit {result.returncode}: {stderr}")

    return result.stdout


def is_redpanda_broker_image(image: str) -> bool:
    return (
        image == "redpandadata/redpanda"
        or image.startswith(("redpandadata/redpanda:", "redpandadata/redpanda@"))
    )


def main() -> int:
    running_containers = []
    for line in docker(["ps", "--format", "{{.Names}}\t{{.Image}}"]).splitlines():
        if not line.strip():
            continue
        name, separator, image = line.partition("\t")
        if separator:
            running_containers.append({"name": name.strip(), "image": image.strip()})

    broker_candidates = [
        container for container in running_containers if is_redpanda_broker_image(container["image"])
    ]

    if not broker_candidates:
        raise RuntimeError(
            "No running container using the official redpandadata/redpanda image was found."
        )

    if len(broker_candidates) > 1:
        names_found = ", ".join(container["name"] for container in broker_candidates)
        raise RuntimeError(
            f"Expected exactly one running Redpanda broker container, found {len(broker_candidates)}: {names_found}"
        )

    broker_name = broker_candidates[0]["name"]
    inspected = json.loads(docker(["inspect", broker_name]))
    broker = inspected[0]
    persistent_mounts = [
        mount
        for mount in broker.get("Mounts", [])
        if mount.get("Destination") == REDPANDA_DATA_PATH
        and mount.get("RW") is True
        and mount.get("Type") in {"volume", "bind"}
    ]

    report = {
        "status": "ok" if persistent_mounts else "fail",
        "operation": "persistence-evidence",
        "readOnlyInspection": [
            "docker ps --format {{.Names}}\t{{.Image}}",
            "docker inspect <selected redpanda broker container>",
        ],
        "container": {
            "id": broker.get("Id", "")[:12],
            "name": broker.get("Name", "").removeprefix("/"),
            "image": broker.get("Config", {}).get("Image"),
            "state": broker.get("State", {}).get("Status"),
        },
        "redpandaDataPath": REDPANDA_DATA_PATH,
        "persistentMounts": [
            {
                "type": mount.get("Type"),
                "name": mount.get("Name"),
                "source": mount.get("Source"),
                "destination": mount.get("Destination"),
                "driver": mount.get("Driver"),
                "rw": mount.get("RW"),
            }
            for mount in persistent_mounts
        ],
        "evidence": (
            "The Redpanda data directory is mounted on a Docker volume or bind mount, so persistence "
            "is configured outside the container filesystem."
            if persistent_mounts
            else "No persistent volume or bind mount was found for the Redpanda data directory."
        ),
    }
    write_json_report(report)

    if not persistent_mounts:
        print(
            "redpanda persistence evidence failed: no persistent volume or bind mount is configured for Redpanda data.",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(run_command(OPERATION, main))
