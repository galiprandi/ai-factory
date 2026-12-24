#!/usr/bin/env python3
"""Generate MP-24 raw-pass-through boundary evidence from real ACP job captures.

The input job records are the runtime's raw wire captures.  This script replays
those recorded exchanges through RawAcpSessionMetadataCapture and compares the
capture with the exact response objects present on the wire.  The output is a
structural evidence artifact: hashes, counts, dialect identities, and equality
verdicts.  It intentionally does not copy transcripts or content streams.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from ai_factory_runtime.acp_metadata import (  # noqa: E402
    CONTENT_STREAM_SESSION_UPDATE_TYPES,
    RawAcpSessionMetadataCapture,
    session_update_type,
)


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha(obj: Any) -> str:
    return hashlib.sha256(canonical(obj).encode("utf-8")).hexdigest()


def direction(raw: str) -> str:
    lowered = str(raw).lower()
    if lowered.endswith("outgoing"):
        return "outgoing"
    if lowered.endswith("incoming"):
        return "incoming"
    return lowered


def inspect_job(path: Path) -> dict[str, Any]:
    raw_bytes = path.read_bytes()
    record = json.loads(raw_bytes.decode("utf-8"))
    input_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    capture = RawAcpSessionMetadataCapture()
    wire_results: dict[str, Any] = {}
    content_updates = 0
    metadata_updates = 0
    for exchange in record.get("protocol_exchanges", []):
        message = exchange.get("message")
        capture.observe(direction(exchange.get("direction", "")), message)
        if not isinstance(message, dict):
            continue
        if "result" in message:
            # Recover the method through the capture's own public output only
            # after observing; exact per-method comparison below uses the raw
            # wire object selected by JSON-RPC id correlation.
            pass
        if message.get("method") == "session/update":
            params = message.get("params")
            update = params.get("update") if isinstance(params, dict) else None
            if session_update_type(update) in CONTENT_STREAM_SESSION_UPDATE_TYPES:
                content_updates += 1
            else:
                metadata_updates += 1

    # Independent JSON-RPC correlation for comparison. This is evidence
    # bookkeeping, not factory normalization.
    pending: dict[Any, str] = {}
    wire_metadata_params: list[dict[str, Any]] = []
    for exchange in record.get("protocol_exchanges", []):
        message = exchange.get("message")
        if not isinstance(message, dict):
            continue
        way = direction(exchange.get("direction", ""))
        if way == "outgoing" and isinstance(message.get("method"), str):
            pending[message.get("id")] = message["method"]
        elif way == "incoming" and message.get("id") in pending and isinstance(message.get("result"), dict):
            method = pending[message.get("id")]
            if method in {"initialize", "session/new", "session/prompt"}:
                wire_results[method] = message["result"]
        if message.get("method") == "session/update":
            params = message.get("params")
            if isinstance(params, dict):
                update = params.get("update")
                if session_update_type(update) not in CONTENT_STREAM_SESSION_UPDATE_TYPES:
                    wire_metadata_params.append(params)

    metadata = capture.metadata() or {}
    exact = {
        method: metadata.get(method) == wire_result
        for method, wire_result in wire_results.items()
    }
    captured_updates = metadata.get("session/update", [])
    updates_exact = captured_updates == wire_metadata_params
    return {
        "job_file": str(path),
        "job_file_sha256": input_sha256,
        "actor_catalog_identity": record.get("actor_catalog_identity"),
        "protocol_message_count": record.get("protocol_message_count"),
        "captured_methods": sorted(k for k in metadata if k != "session/update"),
        "metadata_sha256": sha(metadata),
        "exact_wire_result_matches": exact,
        "all_wire_results_exact": bool(exact) and all(exact.values()),
        "metadata_updates_exact_verbatim": updates_exact,
        "wire_metadata_update_params_count": len(wire_metadata_params),
        "metadata_update_count": metadata_updates,
        "content_stream_update_count_excluded": content_updates,
        "content_streams_present_in_metadata": any(
            session_update_type((item or {}).get("update")) in CONTENT_STREAM_SESSION_UPDATE_TYPES
            for item in captured_updates
        ),
        "session_completed": record.get("session_completed"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("job_logs", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    rows = [inspect_job(path) for path in args.job_logs]
    actors = sorted({str(row["actor_catalog_identity"]) for row in rows})
    result = {
        "schema_version": 1,
        "rows": rows,
        "actor_identities": actors,
        "all_rows_exact": all(row["all_wire_results_exact"] for row in rows),
        "all_metadata_updates_exact_verbatim": all(row["metadata_updates_exact_verbatim"] for row in rows),
        "no_content_streams_in_metadata": all(not row["content_streams_present_in_metadata"] for row in rows),
        "harness_dialect_count": len(actors),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return (
        0
        if result["all_rows_exact"]
        and result["all_metadata_updates_exact_verbatim"]
        and result["no_content_streams_in_metadata"]
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
