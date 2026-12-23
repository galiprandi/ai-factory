#!/usr/bin/env python3
"""Scan the full locally retained ACP job-record universe for usage coverage.

The public usage extract (``extract_usage_evidence.py``) is a *selection* of job
records into committed evidence.  This scan answers a different question: across
every locally retained job record — including operator-local trees that are not
committed to the repository — how many unique ACP jobs exist, and how many of
them carry recoverable prompt usage?

Only coverage facts are emitted: job identity, source paths and content hashes,
outcome/exit metadata, and usage-presence booleans.  Agent reasoning, message
text, tool-call content, prompts, and credentials are never copied.  Missing
usage remains missing; this script never estimates it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from ai_factory_runtime.usage import extract_prompt_response_usage, usage_update_entries  # noqa: E402

MEASURED_JOB_MARKERS = ("protocol_exchanges", "session_updates")

DEFAULT_ROOTS = [
    ".factory/evidence/mp14",
    ".factory/evidence/mp15",
    ".factory/evidence/mp1617",
    ".factory/dispatcher-state/mp18",
    ".factory/dispatcher-state/mp19",
    ".factory/dispatcher-state/mp20",
]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def relative_display(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPOSITORY_ROOT.resolve()))
    except ValueError:
        return str(path)


def prompt_usage_of(job: dict[str, Any]) -> dict[str, Any] | None:
    protocol_result = job.get("protocol_result")
    if isinstance(protocol_result, dict) and isinstance(protocol_result.get("usage"), dict):
        return protocol_result["usage"]
    return extract_prompt_response_usage(job.get("protocol_exchanges") or [])


def scan_roots(roots: list[Path]) -> tuple[list[dict[str, Any]], int]:
    """Collect unique ACP job records across roots, deduplicated by job_id.

    Returns (job_entries, non_acp_record_count).  A job counts as having
    recoverable prompt usage when *any* retained copy carries it.
    """
    copies: dict[str, list[tuple[dict[str, Any], Path, str]]] = {}
    non_acp_records = 0
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.json")):
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError, UnicodeDecodeError):
                continue
            if not isinstance(job, dict) or "job_id" not in job or "triggering_event_id" not in job:
                continue
            if not any(marker in job for marker in MEASURED_JOB_MARKERS):
                non_acp_records += 1
                continue
            copies.setdefault(job["job_id"], []).append((job, path, sha256_file(path)))

    entries: list[dict[str, Any]] = []
    for job_id in sorted(copies):
        job_copies = copies[job_id]
        has_prompt_usage = any(prompt_usage_of(job) for job, _path, _digest in job_copies)
        usage_update_count = 0
        protocol_message_count = 0
        for job, _path, _digest in job_copies:
            usage_update_count = max(
                usage_update_count,
                len(usage_update_entries(job.get("session_updates") or [])),
            )
            protocol_message_count = max(
                protocol_message_count,
                len(job.get("protocol_exchanges") or []),
            )
        representative = max(job_copies, key=lambda item: len(json.dumps(item[0])))
        job, primary_path, _digest = representative
        entries.append(
            {
                "job_id": job_id,
                "actor_identity": job.get("actor_identity"),
                "triggering_event_id": job.get("triggering_event_id"),
                "attempt": job.get("attempt"),
                "outcome": job.get("outcome"),
                "exit_code": job.get("exit_code"),
                "copy_count": len(job_copies),
                "source_paths": sorted({relative_display(path) for _job, path, _d in job_copies}),
                "source_sha256": sorted({digest for _job, _path, digest in job_copies}),
                "has_recoverable_prompt_usage": has_prompt_usage,
                "protocol_exchange_count": protocol_message_count,
                "usage_update_count": usage_update_count,
            }
        )
    return entries, non_acp_records


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job-record-root", action="append", type=Path, default=None)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    roots = args.job_record_root or [Path(root) for root in DEFAULT_ROOTS]
    entries, non_acp_records = scan_roots(roots)
    missing = [entry for entry in entries if not entry["has_recoverable_prompt_usage"]]
    scan = {
        "schema_version": 1,
        "scanned_at": utc_now(),
        "measurement_rule": "ACP-reported data only; no fallback estimation",
        "job_record_roots": [relative_display(root) for root in roots],
        "custody_disclosure": (
            "some scanned roots are operator-local (gitignored) rather than committed; "
            "this artifact is the committed coverage evidence for that universe, "
            "with per-copy content hashes pinned here"
        ),
        "unique_acp_job_count": len(entries),
        "jobs_with_recoverable_prompt_usage": sum(1 for entry in entries if entry["has_recoverable_prompt_usage"]),
        "jobs_without_recoverable_prompt_usage": len(missing),
        "non_acp_lifecycle_record_count": non_acp_records,
        "jobs_without_usage_detail": [
            {
                "job_id": entry["job_id"],
                "outcome": entry["outcome"],
                "exit_code": entry["exit_code"],
                "protocol_exchange_count": entry["protocol_exchange_count"],
                "usage_update_count": entry["usage_update_count"],
                "source_paths": entry["source_paths"],
                "source_sha256": entry["source_sha256"],
            }
            for entry in missing
        ],
        "jobs": entries,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(scan, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "unique_acp_job_count": scan["unique_acp_job_count"],
                "jobs_with_recoverable_prompt_usage": scan["jobs_with_recoverable_prompt_usage"],
                "jobs_without_recoverable_prompt_usage": scan["jobs_without_recoverable_prompt_usage"],
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
