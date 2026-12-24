#!/usr/bin/env python3
"""Retroactive behavioral corpus distillation pipeline (MP-23).

Scans operator-local job-record roots, distills every job record with
``ai_factory_runtime.behavior``, aggregates per-chain behavioral stories, and
renders the human surface FROM the machine facts.  Deterministic and offline:
same inputs produce byte-identical artifacts (apart from no timestamps — none
are embedded).

Usage: python3 scripts/distill_behavior.py [--output DIR]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai_factory_runtime.behavior import canonical_json_bytes, distill_job

REPO_ROOT = Path(__file__).resolve().parent.parent

# Operator-local custody roots scanned for retained job records.  Presence is
# a coverage fact: missing roots are disclosed in the manifest, not hidden.
JOB_RECORD_ROOTS = [
    ("mp1213", ".factory/evidence/mp1213"),
    ("mp14", ".factory/evidence/mp14"),
    ("mp15", ".factory/evidence/mp15"),
    ("mp1617", ".factory/evidence/mp1617"),
    ("mp18", ".factory/dispatcher-state/mp18/job-logs"),
    ("mp19-evidence", ".factory/evidence/mp19"),
    ("mp19", ".factory/dispatcher-state/mp19/job-logs"),
    ("mp20", ".factory/dispatcher-state/mp20/job-logs"),
    ("mp21-corrections", ".factory/evidence/mp21-corrections"),
    ("mp22", ".factory/dispatcher-state/mp22/job-logs"),
]

SIDECAR_SUFFIXES = (".audit.json", ".checkpoint.json", ".lifecycle.json", ".delivery.json", ".merger.json")


def is_job_record(path: Path) -> bool:
    name = path.name
    return "-attempt-" in name and name.endswith(".json") and not name.endswith(SIDECAR_SUFFIXES)


def scan_roots() -> tuple[list[dict], list[dict]]:
    """Return (job entries, root coverage disclosures)."""

    entries: list[dict] = []
    coverage: list[dict] = []
    for origin, relative in JOB_RECORD_ROOTS:
        root = REPO_ROOT / relative
        if not root.is_dir():
            coverage.append({"origin": origin, "root": relative, "present": False, "job_records": 0})
            continue
        files = sorted(p for p in root.rglob("*.json") if is_job_record(p))
        count = 0
        for path in files:
            try:
                record = json.loads(path.read_text())
            except Exception:
                continue
            if not isinstance(record, dict) or "session_updates" not in record:
                continue
            raw = path.read_bytes()
            entries.append(
                {
                    "origin": origin,
                    "path": path,
                    "relative_path": str(path.relative_to(REPO_ROOT)),
                    "record": record,
                    "source_sha256": hashlib.sha256(raw).hexdigest(),
                }
            )
            count += 1
        coverage.append({"origin": origin, "root": relative, "present": True, "job_records": count})
    return entries, coverage


def load_chain_linkage() -> dict[str, str]:
    """Map auditor/merger job ids to chain (pitch event) ids via sidecar artifacts.

    Chain identity rule: a builder job's triggering event IS the pitch event.
    Auditors and mergers are triggered downstream, so their chain is recovered
    from the pitch_event_id carried by their audit/merger sidecar artifacts.
    """

    linkage: dict[str, str] = {}
    for origin, relative in JOB_RECORD_ROOTS:
        root = REPO_ROOT / relative
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.json")):
            if not (path.name.endswith(".audit.json") or path.name.endswith(".merger.json")):
                continue
            try:
                sidecar = json.loads(path.read_text())
            except Exception:
                continue
            if not isinstance(sidecar, dict):
                continue
            job_id = sidecar.get("job_id")
            body = sidecar.get("audit") or sidecar.get("merger") or {}
            pitch_event = body.get("pitch_event_id") if isinstance(body, dict) else None
            if isinstance(job_id, str) and isinstance(pitch_event, str):
                linkage[job_id] = pitch_event
    return linkage


def chain_key(entry: dict, linkage: dict[str, str]) -> tuple[str, str]:
    """Return (chain_id, linkage_basis)."""

    record = entry["record"]
    actor = record.get("actor_identity") or ""
    triggering = record.get("triggering_event_id")
    job_id = record.get("job_id") or ""
    if "builder" in actor and isinstance(triggering, str):
        return triggering, "builder_triggering_event_is_pitch_event"
    if job_id in linkage:
        return linkage[job_id], "sidecar_pitch_event_id"
    if isinstance(triggering, str):
        return triggering, "unlinked_triggering_event_fallback"
    return "unknown", "no_linkage"


def aggregate_chains(facts: list[dict], linkages: list[tuple[str, str]]) -> list[dict]:
    """Build per-chain behavioral stories from per-job facts."""

    chains: dict[str, dict] = {}
    for fact, (chain_id, basis) in zip(facts, linkages):
        chain = chains.setdefault(
            chain_id,
            {
                "chain_id": chain_id,
                "jobs": [],
                "roles": {},
            },
        )
        role = "unknown"
        actor = fact.get("actor_identity") or ""
        for candidate in ("builder", "auditor", "merger"):
            if candidate in actor:
                role = candidate
                break
        chain["jobs"].append(
            {
                "job_id": fact["job_id"],
                "actor_identity": fact.get("actor_identity"),
                "harness": fact.get("harness"),
                "role": role,
                "outcome": fact.get("outcome"),
                "duration_seconds": fact.get("duration_seconds"),
                "tool_call_count": fact["iteration"]["tool_call_count"],
                "failed_tool_call_count": fact["errors"]["failed_tool_call_count"],
                "permission_denied_count": fact["permissions"]["denied_count"],
                "repeated_tool_signature_max_run": fact["iteration"]["repeated_tool_signature_max_run"],
                "diff_read_observed": fact["verification"]["diff_read_observed"],
                "validation_exec_observed": fact["verification"]["validation_exec_observed"],
                "thought_chunk_chars": fact["thinking"]["thought_chunk_chars"],
                "linkage_basis": basis,
                "origin": fact.get("origin"),
            }
        )
        chain["roles"].setdefault(role, 0)
        chain["roles"][role] += 1

    aggregated = []
    for chain_id, chain in sorted(chains.items()):
        chain["job_count"] = len(chain["jobs"])
        chain["total_duration_seconds"] = round(
            sum(job["duration_seconds"] or 0 for job in chain["jobs"]), 3
        )
        chain["chain_complete_trio"] = all(role in chain["roles"] for role in ("builder", "auditor", "merger"))
        aggregated.append(chain)
    return aggregated


def render_human_surface(chains: list[dict], facts_by_job: dict[str, dict]) -> str:
    """Render the operator-readable behavioral surface FROM the machine facts.

    This rendering is generated, never hand-edited: every number comes from
    the distilled JSON facts.
    """

    lines = [
        "# Behavioral corpus — human surface",
        "",
        "Generated deterministically from `behavioral-facts.jsonl` and `behavioral-chains.json`.",
        "Do not hand-edit; regenerate with `python3 scripts/distill_behavior.py`.",
        "",
    ]
    for chain in chains:
        lines.append(f"## Chain `{chain['chain_id'][:12]}…` — {chain['job_count']} job(s)")
        complete = "complete builder+auditor+merger trio" if chain["chain_complete_trio"] else "partial chain"
        lines.append(f"- Roles: {chain['roles']} ({complete}); total actor time {chain['total_duration_seconds']:.0f}s")
        lines.append("")
        lines.append("| role | harness | outcome | dur(s) | tools | failed | repeats(max run) | diff read | validation exec | thought chars |")
        lines.append("|---|---|---|---:|---:|---:|---:|---|---|---:|")
        for job in sorted(chain["jobs"], key=lambda j: (j["role"], j["job_id"] or "")):
            lines.append(
                "| {role} | {harness} | {outcome} | {dur} | {tools} | {failed} | {rep} | {diff} | {val} | {thought} |".format(
                    role=job["role"],
                    harness=job.get("harness") or "?",
                    outcome=job.get("outcome") or "?",
                    dur=round(job["duration_seconds"] or 0),
                    tools=job["tool_call_count"],
                    failed=job["failed_tool_call_count"],
                    rep=job["repeated_tool_signature_max_run"],
                    diff="yes" if job["diff_read_observed"] else "no",
                    val="yes" if job["validation_exec_observed"] else "no",
                    thought=job["thought_chunk_chars"],
                )
            )
        lines.append("")
        # per-job tool inventory detail
        for job in sorted(chain["jobs"], key=lambda j: (j["role"], j["job_id"] or "")):
            fact = facts_by_job.get(job["job_id"] or "")
            if not fact:
                continue
            kinds = fact["tool_inventory"]["by_kind"]
            verbs = fact["tool_inventory"]["exec_verbs"]
            lines.append(
                f"- `{job['role']}` job `{str(job['job_id'])[:24]}…`: kinds {json.dumps(kinds, sort_keys=True)}; exec verbs {json.dumps(verbs, sort_keys=True)}"
            )
        lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=str(REPO_ROOT / ".factory/evidence/mp23"))
    args = parser.parse_args()
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)

    entries, root_coverage = scan_roots()
    linkage = load_chain_linkage()

    entries.sort(key=lambda e: (e["record"].get("job_id") or "", e["origin"]))
    # Deduplicate identical jobs retained in multiple roots (evidence copies vs
    # operator-local dispatcher state): first occurrence in sorted order wins.
    seen_jobs: set[str] = set()
    deduped = []
    for entry in entries:
        key = entry["record"].get("job_id") or entry["relative_path"]
        if key in seen_jobs:
            continue
        seen_jobs.add(key)
        deduped.append(entry)
    entries = deduped
    facts: list[dict] = []
    linkages: list[tuple[str, str]] = []
    for entry in entries:
        fact = distill_job(entry["record"], source_sha256=entry["source_sha256"])
        fact["origin"] = entry["origin"]
        fact["source_path"] = entry["relative_path"]
        facts.append(fact)
        linkages.append(chain_key(entry, linkage))

    chains = aggregate_chains(facts, linkages)

    # Write per-job facts JSONL (canonical ordering for determinism)
    facts_path = output / "behavioral-facts.jsonl"
    with facts_path.open("wb") as handle:
        for fact in facts:
            handle.write(canonical_json_bytes(fact))

    chains_path = output / "behavioral-chains.json"
    chains_path.write_bytes(canonical_json_bytes({"schema_version": 1, "chains": chains}))

    facts_by_job = {}
    for fact in facts:
        facts_by_job.setdefault(fact.get("job_id") or "", fact)
    surface = render_human_surface(chains, facts_by_job)
    (output / "behavioral-surface.md").write_text(surface)

    harness_coverage: dict[str, dict] = {}
    for fact in facts:
        harness = fact.get("harness") or "unknown"
        slot = harness_coverage.setdefault(harness, {"jobs": 0, "coverage_union": {}})
        slot["jobs"] += 1
        for key, value in fact["coverage"].items():
            slot["coverage_union"][key] = bool(slot["coverage_union"].get(key)) or bool(value)
    for slot in harness_coverage.values():
        slot["coverage_union"] = {k: slot["coverage_union"][k] for k in sorted(slot["coverage_union"])}

    manifest = {
        "schema_version": 1,
        "generator": "scripts/distill_behavior.py",
        "determinism": "offline; no timestamps embedded; reruns over identical inputs are byte-identical",
        "job_record_count": len(facts),
        "chain_count": len(chains),
        "root_coverage": root_coverage,
        "harness_coverage": dict(sorted(harness_coverage.items())),
        "facts_sha256": hashlib.sha256(facts_path.read_bytes()).hexdigest(),
        "chains_sha256": hashlib.sha256(chains_path.read_bytes()).hexdigest(),
    }
    (output / "distillation-manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"jobs": len(facts), "chains": len(chains), "output": str(output)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
