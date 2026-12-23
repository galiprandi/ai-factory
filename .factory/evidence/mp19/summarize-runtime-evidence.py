#!/usr/bin/env python3
"""Summarize MP-19 job runtime metadata and coarse docker-stats memory samples.

Run from the repository root. Reads ignored local dispatcher state and writes
.factory/evidence/mp19/runtime-job-summary.json. This is evidence extraction,
not machinery mutation.
"""
import json
import re
import time
from pathlib import Path

ROOT = Path.cwd()
STATE = ROOT / ".factory/dispatcher-state/mp19/job-logs"
SAMPLES = ROOT / ".factory/evidence/mp19/runtime/container-memory-samples.txt"
OUT = ROOT / ".factory/evidence/mp19/runtime-job-summary.json"

RECEIPT_SUFFIXES = (".delivery.json", ".audit.json", ".merger.json")


def mib(value: str) -> float:
    match = re.fullmatch(r"([0-9.]+)(MiB|GiB|KiB|B)", value)
    if not match:
        raise ValueError(value)
    number = float(match.group(1))
    unit = match.group(2)
    if unit == "GiB":
        return number * 1024.0
    if unit == "KiB":
        return number / 1024.0
    if unit == "B":
        return number / (1024.0 * 1024.0)
    return number


def memory_peaks() -> dict[str, dict[str, object]]:
    peaks: dict[str, dict[str, object]] = {}
    if not SAMPLES.exists():
        return peaks
    for line in SAMPLES.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.startswith("ai-factory-job-"):
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        name = parts[0]
        try:
            used = mib(parts[1])
        except ValueError:
            continue
        row = peaks.setdefault(name, {"peak_mib": 0.0, "sample_count": 0})
        row["sample_count"] = int(row["sample_count"]) + 1
        row["peak_mib"] = max(float(row["peak_mib"]), used)
    for row in peaks.values():
        row["peak_mib"] = round(float(row["peak_mib"]), 2)
    return peaks


def main() -> None:
    peaks = memory_peaks()
    jobs = []
    for path in sorted(STATE.glob("*.json")):
        if path.name.endswith(RECEIPT_SUFFIXES):
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        job_id = str(doc.get("job_id") or path.stem)
        sample = peaks.get(f"ai-factory-job-{job_id}", {})
        jobs.append({
            "job_id": job_id,
            "actor_catalog_identity": doc.get("actor_catalog_identity"),
            "lifecycle_stage": doc.get("lifecycle_stage"),
            "containerized_agent_job": doc.get("resource_limits") is not None,
            "outcome": doc.get("outcome"),
            "exit_code": doc.get("exit_code"),
            "duration_seconds": round(float(doc.get("duration_seconds") or 0.0), 1),
            "configured_resource_limits": doc.get("resource_limits"),
            "sampled_memory_peak_mib": sample.get("peak_mib"),
            "memory_sample_count": sample.get("sample_count", 0),
            "permission_request_count": len(doc.get("permission_requests") or []),
            "protocol_message_count": doc.get("protocol_message_count"),
        })
    output = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "jobs": sorted(jobs, key=lambda row: str(row["job_id"])),
        "sampling_limitation": "docker stats sampled at approximately 30-second intervals; short-lived peaks can be missed and no per-process breakdown exists. Configured memory limits come from the loaded dispatcher catalog at machinery startup, not from the later self-modified remote catalog.",
    }
    OUT.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"jobs": len(jobs), "output": str(OUT)}, sort_keys=True))


if __name__ == "__main__":
    main()
