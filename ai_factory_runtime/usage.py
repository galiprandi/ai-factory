"""ACP usage accounting extraction for runtime job evidence.

The runtime does not estimate consumption.  This module only preserves and
indexes what the Agent Client Protocol reports: the optional token-usage
object on the prompt response, optional usage-update notifications, and any
native cumulative cost carried by those updates.
"""

from __future__ import annotations

import json
from typing import Any

USAGE_ACCOUNTING_SCHEMA_VERSION = 1


def acp_json_value(value: Any) -> Any:
    """Return the JSON representation of an ACP SDK model, preserving aliases."""

    if value is None:
        return None
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", by_alias=True, exclude_none=True)
    return value


def usage_update_entries(session_updates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Select raw ACP usage-update notifications from recorded session updates."""

    selected: list[dict[str, Any]] = []
    for entry in session_updates:
        update = entry.get("update") if isinstance(entry, dict) else None
        if not isinstance(update, dict):
            continue
        update_type = update.get("sessionUpdate", update.get("session_update"))
        if update_type == "usage_update":
            selected.append(
                {
                    "session_id": entry.get("session_id"),
                    "update": update,
                }
            )
    return selected


def native_cost_reports(usage_updates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract native cumulative cost reports exactly as carried by usage updates."""

    reports: list[dict[str, Any]] = []
    for sequence, entry in enumerate(usage_updates):
        update = entry.get("update") if isinstance(entry, dict) else None
        if not isinstance(update, dict):
            continue
        cost = update.get("cost")
        if not isinstance(cost, dict):
            continue
        if "amount" not in cost or "currency" not in cost:
            continue
        reports.append(
            {
                "sequence": sequence,
                "session_id": entry.get("session_id"),
                "amount": cost.get("amount"),
                "currency": cost.get("currency"),
                "cost": cost,
            }
        )
    return reports


def token_measurement(prompt_response_usage: dict[str, Any] | None) -> dict[str, Any]:
    """Describe turn token consumption strictly from PromptResponse.usage.

    UsageUpdate.used is context occupancy, not cumulative turn consumption, so
    it is deliberately not substituted for missing PromptResponse.usage data.
    """

    if not isinstance(prompt_response_usage, dict):
        return {
            "basis": "unavailable",
            "total_tokens": None,
            "input_tokens": None,
            "output_tokens": None,
            "thought_tokens": None,
            "cached_read_tokens": None,
            "cached_write_tokens": None,
            "coverage_limitation": "the harness did not populate PromptResponse.usage",
        }
    return {
        "basis": "prompt_response_usage",
        "total_tokens": prompt_response_usage.get("totalTokens"),
        "input_tokens": prompt_response_usage.get("inputTokens"),
        "output_tokens": prompt_response_usage.get("outputTokens"),
        "thought_tokens": prompt_response_usage.get("thoughtTokens"),
        "cached_read_tokens": prompt_response_usage.get("cachedReadTokens"),
        "cached_write_tokens": prompt_response_usage.get("cachedWriteTokens"),
        "coverage_limitation": None,
    }


def build_usage_accounting(
    prompt_response_usage: Any,
    session_updates: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build the small structured usage-evidence object retained in a job log."""

    normalized_prompt_usage = acp_json_value(prompt_response_usage)
    updates = usage_update_entries(session_updates)
    costs = native_cost_reports(updates)
    return {
        "schema_version": USAGE_ACCOUNTING_SCHEMA_VERSION,
        "measurement_rule": "ACP-reported data only; no fallback estimation",
        "prompt_response_usage": normalized_prompt_usage,
        "token_measurement": token_measurement(normalized_prompt_usage),
        "usage_update_count": len(updates),
        "usage_updates": updates,
        "native_cost_report_count": len(costs),
        "native_cost_reports": costs,
        "final_native_cost_report": costs[-1] if costs else None,
    }


def extract_prompt_response_usage(protocol_exchanges: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Recover PromptResponse.usage from a historically recorded protocol exchange.

    Runtime versions before structured usage accounting discarded the field in
    ``protocol_result`` but still retained the raw JSON-RPC exchange in the job
    log. This function reads that raw evidence without inferring missing data.
    """

    found: dict[str, Any] | None = None
    for exchange in protocol_exchanges:
        message = exchange.get("message") if isinstance(exchange, dict) else None
        if not isinstance(message, dict):
            continue
        result = message.get("result")
        if not isinstance(result, dict):
            continue
        usage = result.get("usage")
        if isinstance(usage, dict):
            found = usage
    return found


def canonical_json_bytes(value: Any) -> bytes:
    """Serialize evidence deterministically for hashing and machine comparison."""

    return (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
