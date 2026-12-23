#!/usr/bin/env python3
"""Extract ACP usage evidence from retained runtime job logs.

Only usage-bearing protocol facts are copied into the public evidence extract:
PromptResponse.usage, UsageUpdate notifications, and native cost fields.  Agent
reasoning, message text, tool-call content, prompts, and credentials are not
copied.  Missing usage remains missing; this script never estimates it.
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

from ai_factory_runtime.usage import (  # noqa: E402
    build_usage_accounting,
    extract_prompt_response_usage,
)

MEASURED_JOB_MARKERS = ("protocol_exchanges", "session_updates")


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


def load_usage_accounting(job: dict[str, Any]) -> dict[str, Any]:
    existing = job.get("usage_accounting")
    if isinstance(existing, dict):
        return existing
    protocol_result = job.get("protocol_result")
    prompt_usage = None
    if isinstance(protocol_result, dict) and isinstance(protocol_result.get("usage"), dict):
        prompt_usage = protocol_result["usage"]
    if prompt_usage is None:
        prompt_usage = extract_prompt_response_usage(job.get("protocol_exchanges") or [])
    return build_usage_accounting(prompt_usage, job.get("session_updates") or [])


def actor_role(actor_identity: str | None) -> str:
    if not actor_identity:
        return "unknown"
    for role in ("builder", "auditor", "merger"):
        if f"actor:{role}." in actor_identity or f".{role}." in actor_identity:
            return role
    return actor_identity.rsplit(":", 1)[-1]


def scan_roots(roots: list[Path]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    measured_rows: list[dict[str, Any]] = []
    raw_rows: list[dict[str, Any]] = []
    skipped_rows: list[dict[str, Any]] = []
    seen_paths: set[Path] = set()
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.json")):
            # MP-21: a runtime checkpoint is the partial evidence artifact of
            # last resort. Once the final job record exists for the same job,
            # count the final record only; otherwise killed mid-session work
            # would either be invisible or double-counted.
            if path.name.endswith(".checkpoint.json") and path.with_name(path.name[: -len(".checkpoint.json")] + ".json").exists():
                continue
            resolved = path.resolve()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError, UnicodeDecodeError) as error:
                skipped_rows.append(
                    {
                        "source_path": relative_display(path),
                        "skip_reason": f"unreadable or non-JSON job artifact: {type(error).__name__}",
                    }
                )
                continue
            if not isinstance(job, dict) or "job_id" not in job or "triggering_event_id" not in job:
                continue
            source = relative_display(path)
            digest = sha256_file(path)
            if not any(marker in job for marker in MEASURED_JOB_MARKERS):
                skipped_rows.append(
                    {
                        "source_path": source,
                        "source_sha256": digest,
                        "job_id": job.get("job_id"),
                        "triggering_event_id": job.get("triggering_event_id"),
                        "actor_identity": job.get("actor_identity"),
                        "skip_reason": "deterministic lifecycle record without an ACP agent session",
                    }
                )
                continue
            accounting = load_usage_accounting(job)
            token_measurement = accounting.get("token_measurement") or {}
            row = {
                "job_id": job.get("job_id"),
                "actor_identity": job.get("actor_identity"),
                "actor_role": actor_role(job.get("actor_identity")),
                "actor_catalog_identity": job.get("actor_catalog_identity"),
                "triggering_event_id": job.get("triggering_event_id"),
                "attempt": job.get("attempt"),
                "outcome": job.get("outcome"),
                "exit_code": job.get("exit_code"),
                "started_at_unix": job.get("started_at_unix"),
                "finished_at_unix": job.get("finished_at_unix"),
                "duration_seconds": job.get("duration_seconds"),
                "source_path": source,
                "source_sha256": digest,
                "measurement_basis": token_measurement.get("basis"),
                "total_tokens": token_measurement.get("total_tokens"),
                "input_tokens": token_measurement.get("input_tokens"),
                "output_tokens": token_measurement.get("output_tokens"),
                "thought_tokens": token_measurement.get("thought_tokens"),
                "cached_read_tokens": token_measurement.get("cached_read_tokens"),
                "cached_write_tokens": token_measurement.get("cached_write_tokens"),
                "usage_update_count": accounting.get("usage_update_count"),
                "native_cost_report_count": accounting.get("native_cost_report_count"),
                "final_native_cost_report": accounting.get("final_native_cost_report"),
                "coverage_limitation": token_measurement.get("coverage_limitation"),
            }
            if path.name.endswith(".checkpoint.json"):
                # Extra diagnostic fields exist only for MP-21 partial
                # artifacts; historical final-record rows remain byte-identical.
                row["artifact_kind"] = "incremental-checkpoint"
                row["checkpoint_stage"] = job.get("lifecycle_stage")
            measured_rows.append(row)
            raw_rows.append(
                {
                    "job_id": row["job_id"],
                    "actor_identity": row["actor_identity"],
                    "triggering_event_id": row["triggering_event_id"],
                    "attempt": row["attempt"],
                    "source_path": source,
                    "source_sha256": digest,
                    "prompt_response_usage": accounting.get("prompt_response_usage"),
                    "usage_updates": accounting.get("usage_updates") or [],
                    "native_cost_reports": accounting.get("native_cost_reports") or [],
                }
            )
    return measured_rows, raw_rows, skipped_rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job-log-root", action="append", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    measured, raw, skipped = scan_roots(args.job_log_root)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    raw_path = args.output_dir / "acp-usage-raw.jsonl"
    summary_path = args.output_dir / "acp-usage-job-summary.json"
    manifest_path = args.output_dir / "acp-usage-extract-manifest.json"

    raw_bytes = b"".join(
        (json.dumps(row, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        for row in raw
    )
    raw_path.write_bytes(raw_bytes)
    summary = {
        "schema_version": 1,
        "measurement_rule": "ACP-reported data only; no fallback estimation",
        "job_count": len(measured),
        "measured_prompt_usage_job_count": sum(1 for row in measured if row["measurement_basis"] == "prompt_response_usage"),
        "unmeasured_prompt_usage_job_count": sum(1 for row in measured if row["measurement_basis"] != "prompt_response_usage"),
        "native_cost_job_count": sum(1 for row in measured if row["native_cost_report_count"]),
        "jobs": measured,
        "skipped_non_acp_records": skipped,
    }
    summary_bytes = (json.dumps(summary, ensure_ascii=True, indent=2, sort_keys=True) + "\n").encode("utf-8")
    summary_path.write_bytes(summary_bytes)
    manifest = {
        "schema_version": 1,
        "extracted_at": utc_now(),
        "job_log_roots": [relative_display(path) for path in args.job_log_root],
        "raw_file": raw_path.name,
        "raw_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "summary_file": summary_path.name,
        "summary_sha256": hashlib.sha256(summary_bytes).hexdigest(),
        "job_count": len(measured),
        "copied_fields": [
            "PromptResponse.usage",
            "UsageUpdate notifications",
            "native cost fields",
            "job/actor/trigger linkage and source hashes",
        ],
        "excluded_fields": "agent reasoning, message text, tool-call content, prompts, credentials, and other behavioral stream data",
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(manifest, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
