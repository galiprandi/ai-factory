#!/usr/bin/env python3
"""Derive factory performance and economics metrics from committed evidence.

Inputs are raw evidence artifacts, not operator memory:
- the finite bus-window JSONL exported by export_bus_window.py;
- the ACP usage job summary produced by extract_usage_evidence.py;
- an explicit pricing JSON document.

The analysis never estimates missing consumption.  DORA keys are exposed only
through the conservative proxy definitions written into the output.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MP20_FORWARD_ROOT_OFFSET = 91

# Explicit, reviewable chain-purpose labels.  Offsets are stable inside one
# committed bus-window extract.  Every chain remains in the output regardless;
# these labels exist so fixture evidence is never silently mixed into real
# product-operation aggregates.
CHAIN_CLASSIFICATIONS: dict[int, dict[str, str]] = {
    0: {"era": "mp05-manual-walkthrough", "purpose": "manual_walkthrough", "cohort": "pre_automation"},
    1: {"era": "mp06-manual-walkthrough", "purpose": "manual_walkthrough", "cohort": "pre_automation"},
    4: {"era": "mp14-builder-evidence", "purpose": "product_increment_environment_failure", "cohort": "pre_merger"},
    6: {"era": "mp14-builder-evidence", "purpose": "product_increment", "cohort": "pre_merger"},
    8: {"era": "mp14-builder-evidence", "purpose": "negative_fixture", "cohort": "pre_merger_fixture"},
    11: {"era": "mp15-auditor-evidence", "purpose": "product_increment_experiment", "cohort": "pre_merger"},
    14: {"era": "mp15-auditor-evidence", "purpose": "product_increment_experiment", "cohort": "pre_merger"},
    17: {"era": "mp15-auditor-evidence", "purpose": "adversarial_pitch_fixture", "cohort": "pre_merger_fixture"},
    20: {"era": "mp15-auditor-evidence", "purpose": "adversarial_pitch_fixture", "cohort": "pre_merger_fixture"},
    23: {"era": "mp15-auditor-evidence", "purpose": "adversarial_pitch_fixture", "cohort": "pre_merger_fixture"},
    26: {"era": "mp15-correction-evidence", "purpose": "correction_fixture", "cohort": "pre_merger_fixture"},
    33: {"era": "mp1617-merger-evidence", "purpose": "product_increment", "cohort": "post_merger"},
    41: {"era": "mp1617-merger-evidence", "purpose": "semantic_correction_fixture", "cohort": "post_merger_fixture"},
    47: {"era": "mp1617-merger-evidence", "purpose": "malformed_pitch_fixture", "cohort": "post_merger_fixture"},
    50: {"era": "mp1617-merger-evidence", "purpose": "semantic_correction_fixture", "cohort": "post_merger_fixture"},
    56: {"era": "mp1617-merger-evidence", "purpose": "credential_boundary_fixture", "cohort": "post_merger_fixture"},
    61: {"era": "mp1617-merger-evidence", "purpose": "induced_ci_flake_fixture", "cohort": "post_merger_fixture"},
    67: {"era": "mp18-sustained-operation", "purpose": "product_increment", "cohort": "sustained_real"},
    73: {"era": "mp18-sustained-operation", "purpose": "product_increment", "cohort": "sustained_real"},
    77: {"era": "mp18-sustained-operation", "purpose": "product_increment", "cohort": "sustained_real"},
    81: {"era": "mp19-self-modification", "purpose": "factory_improvement", "cohort": "sustained_real"},
    85: {"era": "mp19-self-modification", "purpose": "factory_improvement", "cohort": "sustained_real"},
}

EVENT_PREFIX = "ai_factory."


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def iso_days(seconds: float) -> float:
    return seconds / 86400.0


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_bus(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            document = row["decoded"]["document"]
            rows.append({"offset": row["offset"], "document": document})
    return sorted(rows, key=lambda row: row["offset"])


def short_type(event_type: str) -> str:
    if event_type.startswith(EVENT_PREFIX):
        event_type = event_type[len(EVENT_PREFIX):]
    return event_type.replace(".v1", "")


def classification(root_offset: int, title: str, pitch_text: str) -> dict[str, str]:
    if root_offset in CHAIN_CLASSIFICATIONS:
        return dict(CHAIN_CLASSIFICATIONS[root_offset])
    if root_offset >= MP20_FORWARD_ROOT_OFFSET:
        purpose = "factory_improvement" if title.lower().startswith("factory improvement") else "product_increment"
        return {"era": "mp20-forward-measurement", "purpose": purpose, "cohort": "sustained_real"}
    lowered = (title + "\n" + pitch_text[:1000]).lower()
    if "failure-path" in lowered or "fixture" in lowered:
        purpose = "fixture_unclassified"
    elif "factory improvement" in lowered:
        purpose = "factory_improvement"
    else:
        purpose = "product_increment_unclassified"
    return {"era": "unclassified", "purpose": purpose, "cohort": "unclassified"}


def event_linkage(rows: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    by_id: dict[str, dict[str, Any]] = {}
    chains: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        document = row["document"]
        by_id[document["id"]] = row
        chains.setdefault(document.get("correlationid") or document["id"], []).append(row)
    for chain_rows in chains.values():
        chain_rows.sort(key=lambda row: row["offset"])
    return by_id, chains


def duration_between(later: dict[str, Any], earlier: dict[str, Any]) -> float:
    return (parse_time(later["document"]["time"]) - parse_time(earlier["document"]["time"])).total_seconds()


def analyze_chain(root_id: str, chain_rows: list[dict[str, Any]], by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    root_row = chain_rows[0]
    root = root_row["document"]
    data = root.get("data") or {}
    title = data.get("title", "")
    pitch_text = data.get("pitch_text", "")
    labels = classification(root_row["offset"], title, pitch_text)

    implementations = [row for row in chain_rows if row["document"]["type"] == "ai_factory.implementation.completed.v1"]
    audits = [row for row in chain_rows if row["document"]["type"] == "ai_factory.audit.completed.v1"]
    merges = [row for row in chain_rows if row["document"]["type"] == "ai_factory.merge.completed.v1"]
    interventions = [row for row in chain_rows if row["document"]["type"] == "ai_factory.human_intervention.requested.v1"]
    resolutions = [row for row in chain_rows if row["document"]["type"] == "ai_factory.human_intervention.resolved.v1"]

    implementation_runs: list[dict[str, Any]] = []
    correction_cycles = 0
    semantic_correction_cycles = 0
    ci_or_other_correction_cycles = 0
    for index, implementation in enumerate(implementations):
        document = implementation["document"]
        cause = by_id.get(document.get("causationid", ""))
        caused_by_rejecting_audit = False
        caused_by_any_audit = False
        if cause and cause["document"]["type"] == "ai_factory.audit.completed.v1":
            caused_by_any_audit = True
            caused_by_rejecting_audit = cause["document"].get("data", {}).get("verdict") == "reject"
        if caused_by_any_audit:
            correction_cycles += 1
            if caused_by_rejecting_audit:
                semantic_correction_cycles += 1
            else:
                ci_or_other_correction_cycles += 1
        start_reference = cause if cause is not None else root_row
        implementation_runs.append(
            {
                "event_id": document["id"],
                "offset": implementation["offset"],
                "sequence": index + 1,
                "causation_id": document.get("causationid"),
                "is_correction": caused_by_any_audit,
                "correction_kind": "semantic_audit_reject" if caused_by_rejecting_audit else ("ci_or_other" if caused_by_any_audit else "initial"),
                "duration_seconds_from_cause": duration_between(implementation, start_reference),
            }
        )

    audit_runs: list[dict[str, Any]] = []
    for audit in audits:
        document = audit["document"]
        cause = by_id.get(document.get("causationid", ""))
        audit_runs.append(
            {
                "event_id": document["id"],
                "offset": audit["offset"],
                "verdict": document.get("data", {}).get("verdict"),
                "caused_implementation_id": document.get("causationid"),
                "duration_seconds_from_implementation": duration_between(audit, cause) if cause else None,
            }
        )

    merge_rows: list[dict[str, Any]] = []
    for merge in merges:
        document = merge["document"]
        cause = by_id.get(document.get("causationid", ""))
        merge_rows.append(
            {
                "event_id": document["id"],
                "offset": merge["offset"],
                "actor": document.get("actor"),
                "human_integrated": ":human" in str(document.get("actor", "")),
                "duration_seconds_from_pitch": duration_between(merge, root_row),
                "duration_seconds_from_causing_audit": duration_between(merge, cause) if cause else None,
                "causing_audit_id": document.get("causationid"),
            }
        )

    intervention_rows: list[dict[str, Any]] = []
    resolution_elapsed: list[float] = []
    for intervention in interventions:
        document = intervention["document"]
        resolution = next(
            (row for row in resolutions if row["document"].get("causationid") == document["id"]),
            None,
        )
        elapsed = duration_between(resolution, intervention) if resolution else None
        if elapsed is not None:
            resolution_elapsed.append(elapsed)
        intervention_rows.append(
            {
                "event_id": document["id"],
                "offset": intervention["offset"],
                "summary": (document.get("data") or {}).get("summary"),
                "resolved": resolution is not None,
                "resolution_event_id": resolution["document"]["id"] if resolution else None,
                "resolution_elapsed_seconds": elapsed,
            }
        )

    pass_count = sum(1 for row in audits if row["document"].get("data", {}).get("verdict") == "pass")
    reject_count = sum(1 for row in audits if row["document"].get("data", {}).get("verdict") == "reject")
    merged = bool(merges)
    unresolved_interventions = sum(1 for row in intervention_rows if not row["resolved"])
    terminal_row = chain_rows[-1]
    if merged:
        outcome = "merged"
    elif unresolved_interventions:
        outcome = "escalated_unresolved"
    elif pass_count and root_row["offset"] < 33:
        outcome = "audit_passed_pre_merger_machinery"
    elif reject_count:
        outcome = "audit_rejected_unresolved"
    else:
        outcome = "incomplete_or_stopped"

    first_implementation = implementations[0] if implementations else None
    merge = merges[-1] if merges else None
    pass_audit_times = [row for row in audits if row["document"].get("data", {}).get("verdict") == "pass"]
    first_failure_or_blocker: dict[str, Any] | None = None
    for row in chain_rows:
        document = row["document"]
        if document["type"] == "ai_factory.audit.completed.v1" and document.get("data", {}).get("verdict") == "reject":
            first_failure_or_blocker = row
            break
        if document["type"] == "ai_factory.human_intervention.requested.v1":
            first_failure_or_blocker = row
            break
    restoration_seconds = None
    if first_failure_or_blocker is not None and merge is not None:
        restoration_seconds = duration_between(merge, first_failure_or_blocker)

    return {
        "chain_root_id": root_id,
        "root_offset": root_row["offset"],
        "title": title,
        **labels,
        "started_at": root["time"],
        "terminal_at": terminal_row["document"]["time"],
        "event_count": len(chain_rows),
        "outcome": outcome,
        "merged": merged,
        "machine_merged": bool(merges) and not merge_rows[-1]["human_integrated"],
        "human_integrated": bool(merges) and merge_rows[-1]["human_integrated"],
        "implementation_count": len(implementations),
        "audit_count": len(audits),
        "audit_pass_count": pass_count,
        "audit_reject_count": reject_count,
        "merge_count": len(merges),
        "intervention_count": len(interventions),
        "unresolved_intervention_count": unresolved_interventions,
        "resolved_intervention_count": len(interventions) - unresolved_interventions,
        "resolution_elapsed_seconds": resolution_elapsed,
        "correction_cycles": correction_cycles,
        "semantic_correction_cycles": semantic_correction_cycles,
        "ci_or_other_correction_cycles": ci_or_other_correction_cycles,
        "lead_time_seconds": {
            "pitch_to_first_implementation": duration_between(first_implementation, root_row) if first_implementation else None,
            "pitch_to_merge": duration_between(merge, root_row) if merge else None,
            "pitch_to_terminal_event": duration_between(terminal_row, root_row),
            "first_pass_audit_to_merge": duration_between(merge, pass_audit_times[0]) if merge and pass_audit_times else None,
        },
        "restoration_proxy_seconds": restoration_seconds,
        "implementation_runs": implementation_runs,
        "audit_runs": audit_runs,
        "merge_rows": merge_rows,
        "intervention_rows": intervention_rows,
    }


def summarize_numeric(values: list[float | int | None]) -> dict[str, Any]:
    clean = [float(value) for value in values if value is not None]
    if not clean:
        return {"count": 0, "mean_seconds": None, "median_seconds": None, "min_seconds": None, "max_seconds": None}
    return {
        "count": len(clean),
        "mean_seconds": statistics.fmean(clean),
        "median_seconds": statistics.median(clean),
        "min_seconds": min(clean),
        "max_seconds": max(clean),
    }


def aggregate_chains(chains: list[dict[str, Any]]) -> dict[str, Any]:
    outcomes: dict[str, int] = {}
    for chain in chains:
        outcomes[chain["outcome"]] = outcomes.get(chain["outcome"], 0) + 1
    merged = [chain for chain in chains if chain["merged"]]
    return {
        "chain_count": len(chains),
        "outcome_distribution": outcomes,
        "merged_chain_count": len(merged),
        "machine_merged_chain_count": sum(1 for chain in merged if chain["machine_merged"]),
        "human_integrated_chain_count": sum(1 for chain in merged if chain["human_integrated"]),
        "intervention_total": sum(chain["intervention_count"] for chain in chains),
        "resolved_intervention_total": sum(chain["resolved_intervention_count"] for chain in chains),
        "unresolved_intervention_total": sum(chain["unresolved_intervention_count"] for chain in chains),
        "correction_cycles_total": sum(chain["correction_cycles"] for chain in chains),
        "semantic_correction_cycles_total": sum(chain["semantic_correction_cycles"] for chain in chains),
        "ci_or_other_correction_cycles_total": sum(chain["ci_or_other_correction_cycles"] for chain in chains),
        "pitch_to_first_implementation": summarize_numeric([chain["lead_time_seconds"]["pitch_to_first_implementation"] for chain in chains]),
        "pitch_to_merge": summarize_numeric([chain["lead_time_seconds"]["pitch_to_merge"] for chain in chains]),
        "pitch_to_terminal_event": summarize_numeric([chain["lead_time_seconds"]["pitch_to_terminal_event"] for chain in chains]),
        "first_pass_audit_to_merge": summarize_numeric([chain["lead_time_seconds"]["first_pass_audit_to_merge"] for chain in chains]),
        "intervention_resolution_elapsed": summarize_numeric([seconds for chain in chains for seconds in chain["resolution_elapsed_seconds"]]),
        "restoration_proxy": summarize_numeric([chain["restoration_proxy_seconds"] for chain in chains]),
    }


def flatten_usage_rows(path: Path | None) -> list[dict[str, Any]]:
    if path is None or not path.exists():
        return []
    document = json.loads(path.read_text(encoding="utf-8"))
    return document.get("jobs") or []


def price_tokens(tokens: int | float | None, rates: dict[str, float], *, use_cache_discount: bool, cached_tokens: int | float | None = 0, output_tokens: int | float | None = 0) -> float | None:
    if tokens is None:
        return None
    input_tokens = float(tokens)
    output = float(output_tokens or 0)
    if use_cache_discount:
        cached = min(float(cached_tokens or 0), input_tokens)
        uncached = input_tokens - cached
        return (uncached * rates["input_usd_per_million"] + cached * rates["cached_input_usd_per_million"] + output * rates["output_usd_per_million"]) / 1_000_000.0
    return (input_tokens * rates["input_usd_per_million"] + output * rates["output_usd_per_million"]) / 1_000_000.0


def usage_analysis(
    usage_rows: list[dict[str, Any]],
    chains: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    pricing: dict[str, Any],
) -> dict[str, Any]:
    _by_id, chain_events = event_linkage(rows)
    event_to_chain: dict[str, str] = {}
    for chain_id, events in chain_events.items():
        for row in events:
            event_to_chain[row["document"]["id"]] = chain_id
    chain_by_root = {chain["chain_root_id"]: chain for chain in chains}

    actual_rates = pricing["actual_selected_tier"]
    reference_rates = pricing["reference_priority_tier"]
    per_chain: dict[str, dict[str, Any]] = {}
    unlinked_jobs: list[dict[str, Any]] = []
    for job in usage_rows:
        trigger = job.get("triggering_event_id")
        chain_id = event_to_chain.get(trigger)
        if chain_id is None and trigger in chain_by_root:
            chain_id = trigger
        if chain_id is None:
            unlinked_jobs.append({"job_id": job.get("job_id"), "triggering_event_id": trigger})
            continue
        bucket = per_chain.setdefault(
            chain_id,
            {
                "chain_root_id": chain_id,
                "coverage": "complete_for_acp_jobs_in_extracted_window",
                "job_count": 0,
                "unmeasured_job_count": 0,
                "roles": {},
                "total_tokens": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cached_read_tokens": 0,
                "duration_seconds": 0.0,
                "actual_selected_tier_cost_usd": 0.0,
                "reference_priority_upper_bound_cost_usd": 0.0,
                "reference_priority_cache_adjusted_cost_usd": 0.0,
                "native_cost_totals": {},
                "jobs": [],
            },
        )
        bucket["job_count"] += 1
        measured = job.get("measurement_basis") == "prompt_response_usage"
        if not measured:
            bucket["unmeasured_job_count"] += 1
        role = job.get("actor_role") or "unknown"
        role_bucket = bucket["roles"].setdefault(
            role,
            {
                "job_count": 0,
                "total_tokens": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cached_read_tokens": 0,
                "duration_seconds": 0.0,
                "actual_selected_tier_cost_usd": 0.0,
                "reference_priority_upper_bound_cost_usd": 0.0,
                "reference_priority_cache_adjusted_cost_usd": 0.0,
            },
        )
        input_tokens = job.get("input_tokens") or 0
        output_tokens = job.get("output_tokens") or 0
        total_tokens = job.get("total_tokens") or 0
        cached = job.get("cached_read_tokens") or 0
        duration = float(job.get("duration_seconds") or 0)
        actual_cost = price_tokens(input_tokens, actual_rates, use_cache_discount=False, output_tokens=output_tokens) or 0.0
        reference_upper = price_tokens(input_tokens, reference_rates, use_cache_discount=False, output_tokens=output_tokens) or 0.0
        reference_cache_adjusted = price_tokens(
            input_tokens,
            reference_rates,
            use_cache_discount=True,
            cached_tokens=cached,
            output_tokens=output_tokens,
        ) or 0.0
        for target in (bucket, role_bucket):
            target["total_tokens"] += total_tokens
            target["input_tokens"] += input_tokens
            target["output_tokens"] += output_tokens
            target["cached_read_tokens"] += cached
            target["duration_seconds"] += duration
            target["actual_selected_tier_cost_usd"] += actual_cost
            target["reference_priority_upper_bound_cost_usd"] += reference_upper
            target["reference_priority_cache_adjusted_cost_usd"] += reference_cache_adjusted
        role_bucket["job_count"] += 1
        final_native = job.get("final_native_cost_report")
        if isinstance(final_native, dict):
            currency = final_native.get("currency")
            amount = final_native.get("amount")
            if currency and isinstance(amount, (int, float)):
                bucket["native_cost_totals"][currency] = bucket["native_cost_totals"].get(currency, 0.0) + float(amount)
        bucket["jobs"].append(
            {
                "job_id": job.get("job_id"),
                "actor_role": role,
                "triggering_event_id": trigger,
                "total_tokens": job.get("total_tokens"),
                "measurement_basis": job.get("measurement_basis"),
                "source_sha256": job.get("source_sha256"),
            }
        )

    chain_rows: list[dict[str, Any]] = []
    for chain_id, bucket in sorted(per_chain.items(), key=lambda item: chain_by_root.get(item[0], {}).get("root_offset", 999999)):
        chain = chain_by_root.get(chain_id, {})
        correction_cycles = chain.get("correction_cycles", 0)
        correction_cost: dict[str, Any]
        if correction_cycles == 0:
            correction_cost = {
                "correction_cycles": 0,
                "correction_total_tokens": 0,
                "correction_cost_actual_selected_tier_usd": 0.0,
                "allocation_basis": "no correction cycles occurred in this chain",
            }
        else:
            correction_cost = {
                "correction_cycles": correction_cycles,
                "correction_total_tokens": None,
                "correction_cost_actual_selected_tier_usd": None,
                "allocation_basis": "correction cycles occurred, but this analysis does not reassign overlapping retry/correction job triggers without stronger evidence",
            }
        row = {
            **bucket,
            "chain_title": chain.get("title"),
            "chain_outcome": chain.get("outcome"),
            "chain_cohort": chain.get("cohort"),
            "correction_overhead": correction_cost,
        }
        chain_rows.append(row)

    role_totals: dict[str, dict[str, Any]] = {}
    for chain in chain_rows:
        for role, values in chain["roles"].items():
            aggregate = role_totals.setdefault(
                role,
                {
                    "job_count": 0,
                    "total_tokens": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cached_read_tokens": 0,
                    "duration_seconds": 0.0,
                    "actual_selected_tier_cost_usd": 0.0,
                    "reference_priority_upper_bound_cost_usd": 0.0,
                    "reference_priority_cache_adjusted_cost_usd": 0.0,
                },
            )
            for key in aggregate:
                aggregate[key] += values[key]

    return {
        "coverage_rule": "usage is aggregated only for retained ACP job logs explicitly included in the extract; absent jobs are not estimated",
        "pricing": pricing,
        "measured_chain_count": len(chain_rows),
        "chains": chain_rows,
        "role_totals": role_totals,
        "unlinked_jobs": unlinked_jobs,
        "token_totals": {
            "total_tokens": sum(chain["total_tokens"] for chain in chain_rows),
            "input_tokens": sum(chain["input_tokens"] for chain in chain_rows),
            "output_tokens": sum(chain["output_tokens"] for chain in chain_rows),
            "cached_read_tokens": sum(chain["cached_read_tokens"] for chain in chain_rows),
            "actual_selected_tier_cost_usd": sum(chain["actual_selected_tier_cost_usd"] for chain in chain_rows),
            "reference_priority_upper_bound_cost_usd": sum(chain["reference_priority_upper_bound_cost_usd"] for chain in chain_rows),
            "reference_priority_cache_adjusted_cost_usd": sum(chain["reference_priority_cache_adjusted_cost_usd"] for chain in chain_rows),
        },
    }


def dora_analysis(chains: list[dict[str, Any]]) -> dict[str, Any]:
    sustained = [chain for chain in chains if chain["cohort"] == "sustained_real"]
    merged = [chain for chain in sustained if chain["merged"]]
    result: dict[str, Any] = {
        "cohort": "sustained_real chains only (MP-18 sustained operation, MP-19 factory self-modification, and any MP-20 forward chain); fixtures and pre-merger evidence excluded from this focused cohort but retained elsewhere",
        "chain_count": len(sustained),
        "merged_count": len(merged),
    }
    if sustained:
        start = min(parse_time(chain["started_at"]) for chain in sustained)
        end = max(parse_time(chain["terminal_at"]) for chain in sustained)
        elapsed = max((end - start).total_seconds(), 1.0)
        merge_count = sum(chain["merge_count"] for chain in sustained)
        result["deployment_frequency"] = {
            "proxy_definition": "merge.completed facts on the target repository main branch per elapsed calendar day in the sustained-real cohort window; merge is not production deployment, so this is a weak conservative integration-frequency proxy",
            "window_started_at": start.isoformat().replace("+00:00", "Z"),
            "window_ended_at": end.isoformat().replace("+00:00", "Z"),
            "elapsed_days": iso_days(elapsed),
            "merge_count": merge_count,
            "merges_per_day": merge_count / iso_days(elapsed),
        }
    lead_values = [chain["lead_time_seconds"]["pitch_to_merge"] for chain in sustained]
    result["lead_time_for_changes"] = {
        "proxy_definition": "pitch.approved timestamp to merge.completed timestamp for merged sustained-real chains; this measures factory flow time, not commit-to-production deployment time",
        **summarize_numeric(lead_values),
    }
    risky = [chain for chain in sustained if chain["merged"] and (chain["correction_cycles"] or chain["intervention_count"])]
    result["change_failure_rate"] = {
        "proxy_definition": "merged sustained-real chains requiring any correction cycle or human intervention before integration, divided by merged sustained-real chains. This is integration friction, not production failure; it deliberately overcounts risk rather than inflating reliability because no production incident signal exists.",
        "numerator": len(risky),
        "denominator": len(merged),
        "rate": (len(risky) / len(merged)) if merged else None,
        "weakness": "no production service or incident stream exists; this is not a literal DORA change failure rate",
    }
    restoration_values = [chain["restoration_proxy_seconds"] for chain in sustained]
    result["time_to_restore"] = {
        "proxy_definition": "for sustained-real chains that hit a rejecting audit or human escalation and later merged, elapsed time from the first such rejection/escalation fact to merge.completed. This is recovery of a blocked change, not restoration of production service.",
        **summarize_numeric(restoration_values),
        "unrecovered_or_unresolved_chain_count": sum(1 for chain in sustained if not chain["merged"] and (chain["intervention_count"] or chain["audit_reject_count"])),
        "weakness": "no production outage exists; unresolved chains are counted separately rather than excluded silently",
    }
    return result


def render_markdown(analysis: dict[str, Any]) -> str:
    lines = [
        "# MP-20 derived economics tables",
        "",
        "Generated by `scripts/economics/analyze_factory_economics.py` from the committed raw extracts named in `input_hashes`. These are derivation tables, not the distilled public narrative.",
        "",
        "## Per-chain performance",
        "",
        "| root | offset | cohort | purpose | outcome | impl | audits P/R | corr | interventions | pitch→impl | pitch→merge/terminal | merge |",
        "|---|---:|---|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for chain in analysis["chains"]:
        lead_impl = chain["lead_time_seconds"]["pitch_to_first_implementation"]
        lead_merge = chain["lead_time_seconds"]["pitch_to_merge"]
        terminal = chain["lead_time_seconds"]["pitch_to_terminal_event"]
        lead_final = lead_merge if lead_merge is not None else terminal
        merge_kind = "human" if chain["human_integrated"] else ("machine" if chain["machine_merged"] else "—")
        fmt = lambda seconds: "—" if seconds is None else f"{seconds/60:.1f}m"
        lines.append(
            f"| `{chain['chain_root_id'][:8]}` | {chain['root_offset']} | {chain['cohort']} | {chain['purpose']} | {chain['outcome']} | {chain['implementation_count']} | {chain['audit_pass_count']}/{chain['audit_reject_count']} | {chain['correction_cycles']} | {chain['intervention_count']} | {fmt(lead_impl)} | {fmt(lead_final)} | {merge_kind} |"
        )
    lines.extend(["", "## Aggregates", "", "```json", json.dumps(analysis["aggregates"], indent=2, sort_keys=True), "```"])
    lines.extend(["", "## DORA-key proxy derivation", "", "```json", json.dumps(analysis["dora"], indent=2, sort_keys=True), "```"])
    lines.extend(["", "## Consumption derivation", "", "```json", json.dumps(analysis["usage"], indent=2, sort_keys=True), "```"])
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bus-window", type=Path, required=True)
    parser.add_argument("--usage-summary", type=Path)
    parser.add_argument("--pricing", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    rows = load_bus(args.bus_window)
    by_id, grouped = event_linkage(rows)
    chains = [analyze_chain(root_id, chain_rows, by_id) for root_id, chain_rows in sorted(grouped.items(), key=lambda item: item[1][0]["offset"])]
    usage_rows = flatten_usage_rows(args.usage_summary)
    pricing_document = json.loads(args.pricing.read_text(encoding="utf-8"))

    cohorts: dict[str, list[dict[str, Any]]] = {}
    for chain in chains:
        cohorts.setdefault(chain["cohort"], []).append(chain)
    analysis = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z"),
        "measurement_window": {
            "first_offset": rows[0]["offset"] if rows else None,
            "last_offset": rows[-1]["offset"] if rows else None,
            "event_count": len(rows),
            "chain_count": len(chains),
            "window_rule": "every chain root present in the committed finite bus extract is included; omissions are impossible by construction of this script",
        },
        "input_hashes": {
            "bus_window_sha256": sha256_file(args.bus_window),
            "usage_summary_sha256": sha256_file(args.usage_summary) if args.usage_summary and args.usage_summary.exists() else None,
            "pricing_sha256": sha256_file(args.pricing),
        },
        "chains": chains,
        "aggregates": {
            "all_chains": aggregate_chains(chains),
            "by_cohort": {name: aggregate_chains(items) for name, items in sorted(cohorts.items())},
        },
        "dora": dora_analysis(chains),
        "usage": usage_analysis(usage_rows, chains, rows, pricing_document),
        "human_cost": {
            "proxy_definition": "formal human_intervention.requested facts per chain; resolution elapsed time is request-to-resolution wall clock and is an upper-bound availability measurement, not proof of continuous active effort",
            "total_interventions": sum(chain["intervention_count"] for chain in chains),
            "chains_with_interventions": sum(1 for chain in chains if chain["intervention_count"]),
            "manual_integrations": sum(1 for chain in chains if chain["human_integrated"]),
            "resolution_elapsed": summarize_numeric([seconds for chain in chains for seconds in chain["resolution_elapsed_seconds"]]),
        },
    }

    args.output_dir.mkdir(parents=True, exist_ok=True)
    analysis_path = args.output_dir / "economics-analysis.json"
    tables_path = args.output_dir / "economics-derived-tables.md"
    analysis_bytes = (json.dumps(analysis, ensure_ascii=True, indent=2, sort_keys=True) + "\n").encode("utf-8")
    analysis_path.write_bytes(analysis_bytes)
    tables_path.write_text(render_markdown(analysis), encoding="utf-8")
    print(json.dumps({"analysis": str(analysis_path), "tables": str(tables_path), "sha256": hashlib.sha256(analysis_bytes).hexdigest()}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
