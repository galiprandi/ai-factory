"""Deterministic offline behavioral distillation of ACP session streams.

Transforms raw recorded ACP session updates (operator-local job records) into
structured, evidence-safe behavioral facts per job.  The schema is designed
backwards from factory decision questions, documented in
``DECISION_QUESTIONS``.  No raw reasoning text, message text, prompts, or
full tool content is copied into the facts: only counts, character-length
measurements, kinds, bounded target metadata, and hashes for reproducibility
linkage.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

# Version 2: `coverage.tool_target_detail_observed` tightened to require substantive
# target keys (command/path family), not mere rawInput non-emptiness — hollow rawInput
# dialects (opencode emits `{}` or cwd-only) no longer count as target detail.  The
# looser presence signal survives as the companion `tool_rawinput_presence_observed`.
BEHAVIOR_SCHEMA_VERSION = 2

# Schema traceability: each decision question lists the fact fields it drives.
DECISION_QUESTIONS = {
    "DQ1_looping_and_stuck_detection": {
        "question": "Did the actor loop, stall, or repeat itself instead of progressing?",
        "consumer": "anomaly detection of looping/stuck agents",
        "fields": [
            "iteration.tool_call_count",
            "iteration.repeated_tool_signature_max_run",
            "iteration.distinct_tool_signatures",
            "errors.failed_tool_call_count",
            "duration_seconds",
            "thinking.acting_ratio",
            "thinking.plan_entry_count",
        ],
    },
    "DQ2_builder_process_risk": {
        "question": "Did the builder struggle, go off-scope, or use unexpected tools?",
        "consumer": "arbiter risk judgment informed by builder process",
        "fields": [
            "tool_inventory.by_kind",
            "tool_inventory.exec_verbs",
            "tool_inventory.edit_targets",
            "errors.error_rate",
            "permissions.denied_count",
        ],
    },
    "DQ3_audit_rigor": {
        "question": "Did the auditor behaviorally verify (read the diff, run validation) or rubber-stamp?",
        "consumer": "audit rigor assessment from auditor behavior",
        "fields": [
            "verification.diff_read_observed",
            "verification.validation_exec_observed",
            "verification.read_target_count",
            "tool_inventory.by_kind",
            "duration_seconds",
        ],
    },
    "DQ4_behavioral_cost_shape": {
        "question": "How is consumption distributed across thinking vs acting within a job?",
        "consumer": "economics refinement beyond token totals",
        "fields": [
            "usage.per_usage_update",
            "thinking.thought_chunk_chars",
            "thinking.message_chunk_chars",
        ],
    },
    "DQ5_harness_dialect_coverage": {
        "question": "Which behavioral dimensions are observable per harness dialect?",
        "consumer": "coverage honesty / harness agnosticism evidence",
        "fields": [
            "coverage",
            "vendor_enrichment",
        ],
    },
}

# Secret-shaped substrings must never survive into copied target metadata.
# Distilled facts copy almost no raw text at all, but bounded target excerpts
# (paths, exec verb tokens) are scanned defensively.
_SECRET_PATTERNS = [
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"(?i)(api[_-]?key|token|secret|password|passwd|authorization)\s*[:=]\s*\S+"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]

MAX_TITLE_EXCERPT = 120
MAX_TARGET_EXCERPT = 160


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _scan_secret(text: str) -> bool:
    return any(pattern.search(text) for pattern in _SECRET_PATTERNS)


def _bounded(text: Any, limit: int) -> str | None:
    """Return a bounded excerpt of text, or the redaction marker if secret-shaped."""

    if not isinstance(text, str) or not text:
        return None
    excerpt = text[:limit]
    if _scan_secret(excerpt):
        return "[redacted: secret-shaped content]"
    return excerpt


def _update_type(update: dict[str, Any]) -> str | None:
    return update.get("sessionUpdate", update.get("session_update"))


def _entry_text(update: dict[str, Any]) -> str:
    content = update.get("content")
    if isinstance(content, dict):
        text = content.get("text")
        if isinstance(text, str):
            return text
    return ""


def _exec_verb(command: str) -> str | None:
    """First meaningful token of a shell command, never the full command."""

    if not isinstance(command, str):
        return None
    stripped = command.strip()
    if not stripped:
        return None
    first = stripped.split()[0]
    # strip path prefixes and shell env assignments
    if "=" in first and not first.startswith("/"):
        parts = stripped.split()
        for part in parts:
            if "=" not in part:
                first = part
                break
        else:
            return None
    verb = first.rsplit("/", 1)[-1]
    verb = re.sub(r"[^A-Za-z0-9_.+-]", "", verb)
    return verb[:32] or None


def _tool_target(update: dict[str, Any]) -> dict[str, Any]:
    """Extract bounded, evidence-safe target metadata from a tool call.

    Copies at most: kind, a bounded title excerpt, the exec verb, target file
    paths, and a sha256 linkage hash of the raw input.  Never the raw input.
    """

    raw_input = update.get("rawInput") if isinstance(update.get("rawInput"), dict) else {}
    target: dict[str, Any] = {
        "title_excerpt": _bounded(update.get("title"), MAX_TITLE_EXCERPT),
        "raw_input_sha256": None,
    }
    if raw_input:
        canonical = json.dumps(raw_input, sort_keys=True, ensure_ascii=True)
        target["raw_input_sha256"] = _sha256_text(canonical)
    command = raw_input.get("command") or raw_input.get("cmd")
    if isinstance(command, str):
        target["exec_verb"] = _exec_verb(command)
        target["command_sha256"] = _sha256_text(command)
    for key in ("path", "file_path", "filePath", "uri"):
        value = raw_input.get(key)
        if isinstance(value, str):
            target["path_excerpt"] = _bounded(value, MAX_TARGET_EXCERPT)
            break
    else:
        # agy-style: target often only in the title; keep the excerpt only.
        pass
    return target


def distill_session_updates(session_updates: list[dict[str, Any]]) -> dict[str, Any]:
    """Distill the recorded session-update stream into behavioral measurements."""

    counts: dict[str, int] = {}
    thought_chars = 0
    thought_chunks = 0
    message_chars = 0
    message_chunks = 0
    tool_calls: list[dict[str, Any]] = []
    statuses: dict[str, int] = {}
    usage_updates: list[dict[str, Any]] = []
    vendor_meta_keys: set[str] = set()
    inference_tool_names: dict[str, int] = {}
    plan_entries = 0

    for entry in session_updates:
        update = entry.get("update") if isinstance(entry, dict) else None
        if not isinstance(update, dict):
            continue
        utype = _update_type(update) or "unknown"
        counts[utype] = counts.get(utype, 0) + 1
        meta = update.get("_meta")
        if isinstance(meta, dict):
            for key in meta:
                vendor_meta_keys.add(key)
            inference = meta.get("cognition.ai/inferenceToolName")
            if isinstance(inference, str):
                inference_tool_names[inference] = inference_tool_names.get(inference, 0) + 1

        if utype == "agent_thought_chunk":
            thought_chunks += 1
            thought_chars += len(_entry_text(update))
        elif utype == "agent_message_chunk":
            message_chunks += 1
            message_chars += len(_entry_text(update))
        elif utype == "plan":
            plan_entries += 1
        elif utype == "tool_call":
            tool_calls.append(
                {
                    "kind": update.get("kind"),
                    "tool_call_id": update.get("toolCallId"),
                    "target": _tool_target(update),
                }
            )
        elif utype == "tool_call_update":
            status = update.get("status")
            if isinstance(status, str):
                statuses[status] = statuses.get(status, 0) + 1
        elif utype == "usage_update":
            usage_updates.append(
                {
                    "used": update.get("used"),
                    "size": update.get("size"),
                    "cost_amount": (update.get("cost") or {}).get("amount")
                    if isinstance(update.get("cost"), dict)
                    else None,
                }
            )

    # Tool inventory
    by_kind: dict[str, int] = {}
    exec_verbs: dict[str, int] = {}
    edit_targets: list[str] = []
    read_target_count = 0
    signatures: list[str] = []
    for call in tool_calls:
        kind = call.get("kind") or "unspecified"
        by_kind[kind] = by_kind.get(kind, 0) + 1
        target = call.get("target") or {}
        verb = target.get("exec_verb")
        if verb:
            exec_verbs[verb] = exec_verbs.get(verb, 0) + 1
        if kind == "edit" and target.get("path_excerpt"):
            edit_targets.append(target["path_excerpt"])
        if kind == "read":
            read_target_count += 1
        signature = json.dumps(
            [kind, target.get("exec_verb"), target.get("command_sha256"), target.get("path_excerpt")],
            sort_keys=True,
        )
        signatures.append(signature)

    # Repetition measurement: longest run of identical consecutive call signatures,
    # and total repeated (non-consecutive) signature occurrences.
    max_run = 0
    run = 0
    previous = None
    for signature in signatures:
        if signature == previous:
            run += 1
        else:
            run = 1
            previous = signature
        max_run = max(max_run, run)
    distinct = len(set(signatures))
    repeated_occurrences = len(signatures) - distinct

    # Verification signals: deterministic observations over the raw stream,
    # emitted as booleans only — the scanned text itself is never copied.
    diff_read_observed = False
    validation_exec_observed = False
    validation_pattern = re.compile(r"validate|pytest|unittest|\btests?\b|lint|\bcheck\b")
    for entry in session_updates:
        update = entry.get("update") if isinstance(entry, dict) else None
        if not isinstance(update, dict) or _update_type(update) != "tool_call":
            continue
        raw_input = update.get("rawInput") if isinstance(update.get("rawInput"), dict) else {}
        haystack = " ".join(
            str(part)
            for part in (
                update.get("title") or "",
                raw_input.get("command") or "",
                raw_input.get("path") or "",
                raw_input.get("file_path") or "",
            )
        ).lower()
        kind = update.get("kind")
        if "diff" in haystack and kind in ("read", "execute", "unspecified", None):
            diff_read_observed = True
        if kind == "execute" or raw_input.get("command"):
            if validation_pattern.search(haystack):
                validation_exec_observed = True

    return {
        "update_type_counts": dict(sorted(counts.items())),
        "thinking": {
            "thought_chunk_count": thought_chunks,
            "thought_chunk_chars": thought_chars,
            "message_chunk_count": message_chunks,
            "message_chunk_chars": message_chars,
            "plan_entry_count": plan_entries,
            "acting_ratio": round(thought_chunks / len(tool_calls), 4) if tool_calls else None,
        },
        "iteration": {
            "tool_call_count": len(tool_calls),
            "tool_call_status_counts": dict(sorted(statuses.items())),
            "distinct_tool_signatures": distinct,
            "repeated_tool_signature_occurrences": repeated_occurrences,
            "repeated_tool_signature_max_run": max_run,
        },
        "tool_inventory": {
            "by_kind": dict(sorted(by_kind.items())),
            "exec_verbs": dict(sorted(exec_verbs.items())),
            "edit_targets": sorted(set(edit_targets)),
            "read_target_count": read_target_count,
        },
        "verification": {
            "diff_read_observed": diff_read_observed,
            "validation_exec_observed": validation_exec_observed,
        },
        "usage": {
            "usage_update_count": len(usage_updates),
            "per_usage_update": usage_updates,
        },
        "vendor_observations": {
            "meta_key_namespaces": sorted({key.split("/")[0] for key in vendor_meta_keys}),
            "inference_tool_names": dict(sorted(inference_tool_names.items())),
        },
    }


def distill_job(record: dict[str, Any], source_sha256: str | None = None) -> dict[str, Any]:
    """Distill one operator-local job record into evidence-safe behavioral facts."""

    session_updates = record.get("session_updates")
    if not isinstance(session_updates, list):
        session_updates = []
    distilled = distill_session_updates(session_updates)

    permission_requests = record.get("permission_requests")
    if not isinstance(permission_requests, list):
        permission_requests = []
    permission_outcomes: dict[str, int] = {}
    for request in permission_requests:
        option = request.get("option_id") if isinstance(request, dict) else None
        key = option or "unknown"
        permission_outcomes[key] = permission_outcomes.get(key, 0) + 1
    denied_count = sum(count for option, count in permission_outcomes.items() if "deny" in option or "reject" in option)

    failed = distilled["iteration"]["tool_call_status_counts"].get("failed", 0)
    total_calls = distilled["iteration"]["tool_call_count"]

    # Coverage: honestly report which dimensions the harness populated.
    # Target-detail keys are the ones repetition signatures and target metadata
    # are built from; rawInput carrying none of them (empty dicts, cwd-only) is
    # hollow — present, but no usable target detail.
    # Includes the agy dialect's capitalized variants (CommandLine/Path/Target):
    # the coverage question is whether the harness emits substantive target detail,
    # which agy does.  Extraction of those keys into target metadata is a separate
    # pipeline limitation, documented in SCHEMA.md.
    target_detail_keys = (
        "command",
        "cmd",
        "path",
        "file_path",
        "filePath",
        "uri",
        "CommandLine",
        "Path",
        "Target",
    )

    def _raw_inputs() -> list[dict[str, Any]]:
        inputs = []
        for e in session_updates:
            if not (isinstance(e, dict) and isinstance(e.get("update"), dict)):
                continue
            if _update_type(e["update"]) != "tool_call":
                continue
            raw_input = e["update"].get("rawInput")
            if isinstance(raw_input, dict):
                inputs.append(raw_input)
        return inputs

    raw_inputs = _raw_inputs()
    coverage = {
        "session_updates_present": bool(session_updates),
        "thought_chunks_observed": distilled["thinking"]["thought_chunk_count"] > 0,
        "tool_kinds_observed": bool(distilled["tool_inventory"]["by_kind"])
        and "unspecified" not in distilled["tool_inventory"]["by_kind"],
        "usage_updates_observed": distilled["usage"]["usage_update_count"] > 0,
        "permission_requests_observed": bool(permission_requests),
        "prompt_response_usage_present": isinstance(record.get("protocol_result"), dict)
        and isinstance((record.get("protocol_result") or {}).get("usage"), dict),
        "tool_rawinput_presence_observed": any(bool(raw_input) for raw_input in raw_inputs),
        "tool_target_detail_observed": any(
            any(isinstance(raw_input.get(key), str) and raw_input.get(key).strip() for key in target_detail_keys)
            for raw_input in raw_inputs
        ),
    }
    actor_identity = record.get("actor_identity") or ""
    harness = actor_identity.rsplit(".", 1)[-1] if actor_identity else "unknown"

    return {
        "schema_version": BEHAVIOR_SCHEMA_VERSION,
        "decision_questions": {key: value["question"] for key, value in DECISION_QUESTIONS.items()},
        "job_id": record.get("job_id"),
        "actor_identity": actor_identity or None,
        "harness": harness,
        "attempt": record.get("attempt"),
        "triggering_event_id": record.get("triggering_event_id"),
        "outcome": record.get("outcome"),
        "exit_code": record.get("exit_code"),
        "error_present": bool(record.get("error")),
        "duration_seconds": record.get("duration_seconds"),
        "started_at_unix": record.get("started_at_unix"),
        "finished_at_unix": record.get("finished_at_unix"),
        "protocol_message_count": record.get("protocol_message_count"),
        "source_sha256": source_sha256,
        "thinking": distilled["thinking"],
        "iteration": distilled["iteration"],
        "tool_inventory": distilled["tool_inventory"],
        "verification": distilled["verification"],
        "errors": {
            "failed_tool_call_count": failed,
            "error_rate": round(failed / total_calls, 4) if total_calls else None,
        },
        "permissions": {
            "request_count": len(permission_requests),
            "outcome_counts": dict(sorted(permission_outcomes.items())),
            "denied_count": denied_count,
        },
        "usage": distilled["usage"],
        "coverage": coverage,
        "vendor_enrichment": {
            "note": "vendor-specific observations isolated here; core schema above is harness-agnostic",
            **distilled["vendor_observations"],
        },
    }


def canonical_json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
