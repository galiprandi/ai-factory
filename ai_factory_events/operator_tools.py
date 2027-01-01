"""Reusable operator helpers: open interventions, resolutions, and intake lint.

This module holds the shared logic used by the operator CLI subcommands
``resolve-intervention`` and ``lint-intake`` so the CLI stays thin:

- ``find_open_interventions`` derives open ``human_intervention.requested``
  facts (those without a resolving ``human_intervention.resolved`` fact) from
  any iterable of bus events — projected facts or a finite replay;
- ``compose_intervention_resolution`` constructs a correct resolution fact
  for one open intervention, deriving the causal chain root and direct cause
  from bus evidence instead of operator-transcribed UUIDs;
- ``lint_intake_payload`` validates an intake payload against the
  ``intake.submitted.v1`` schema and runs the same deterministic mechanical
  checks the gatekeeper applies host-side, cloning the target repository
  shallowly and credential-free when network access is needed.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Iterable

from ai_factory_events.contract import Contract
from ai_factory_events.construction import construct_event
from ai_factory_events.errors import EventSdkError
from ai_factory_github.adapter import canonical_repo_url

INTERVENTION_REQUESTED_TYPE = "ai_factory.human_intervention.requested.v1"
INTERVENTION_RESOLVED_TYPE = "ai_factory.human_intervention.resolved.v1"
INTAKE_SUBMITTED_TYPE = "ai_factory.intake.submitted.v1"
RESOLUTION_SUBJECT_PREFIX = "intervention/"

# The standard resolution statement used when the operator resolves an
# intervention with re-dispatch approval and no additional guidance.
REDISPATCH_RESOLUTION = "Operator approved re-dispatch."


class OperatorToolError(EventSdkError):
    """Clear failure of an operator helper; never a silent partial result."""


def find_open_interventions(events: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return open intervention requests sorted by event time.

    An intervention request is open when no valid ``human_intervention.resolved``
    fact in the supplied events carries the request's id as its ``causationid``.
    Malformed entries (missing id or non-dict payloads) are ignored — the
    operator surface reflects only well-formed intervention facts.
    """

    resolved_request_ids: set[str] = set()
    requests: list[dict[str, Any]] = []
    for event in events:
        if not isinstance(event, dict):
            continue
        event_type = event.get("type")
        event_id = event.get("id")
        if event_type == INTERVENTION_RESOLVED_TYPE:
            causation = event.get("causationid")
            if isinstance(causation, str) and causation:
                resolved_request_ids.add(causation)
        elif event_type == INTERVENTION_REQUESTED_TYPE and isinstance(event_id, str) and event_id:
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            requests.append(
                {
                    "request_id": event_id,
                    "correlation_id": event.get("correlationid") or event_id,
                    "title": data.get("summary"),
                    "reason": data.get("context"),
                    "options": data.get("options"),
                    "time": event.get("time"),
                    "actor": event.get("actor"),
                }
            )
    open_requests = [r for r in requests if r["request_id"] not in resolved_request_ids]
    open_requests.sort(key=lambda r: (str(r.get("time") or ""), str(r["request_id"])))
    return open_requests


def select_open_intervention(
    open_interventions: list[dict[str, Any]], request_id: str
) -> dict[str, Any]:
    """Select exactly one open intervention by request id or fail clearly."""

    matches = [r for r in open_interventions if r["request_id"] == request_id]
    if matches:
        return matches[0]
    open_ids = sorted(str(r["request_id"]) for r in open_interventions)
    raise OperatorToolError(
        f"no open human intervention request with id {request_id!r}; "
        f"currently open request ids: {open_ids or 'none'}"
    )


def compose_intervention_resolution(
    request: dict[str, Any],
    *,
    resolution: str,
    actor: str,
    source: str,
) -> dict[str, Any]:
    """Construct the correct ``human_intervention.resolved.v1`` event.

    The causal reference is derived from the intervention request fact itself:
    ``correlationid`` is the chain root recorded on the request and
    ``causationid`` is the request event id. No UUIDs are operator-transcribed.
    """

    if not isinstance(resolution, str) or not resolution.strip():
        raise OperatorToolError("resolution text must be a non-empty string")
    request_id = request.get("request_id")
    correlation_id = request.get("correlation_id")
    if not isinstance(request_id, str) or not isinstance(correlation_id, str):
        raise OperatorToolError(
            "intervention request lacks a usable request id or correlation id"
        )
    return construct_event(
        type=INTERVENTION_RESOLVED_TYPE,
        source=source,
        actor=actor,
        data={"resolution": resolution.strip()},
        subject=RESOLUTION_SUBJECT_PREFIX + request_id,
        caused_by={"id": request_id, "correlationid": correlation_id},
    )


def intake_payload_schema_issues(payload: Any, contract: Contract) -> list[str]:
    """Validate a decoded payload against the ``intake.submitted.v1`` schema."""

    entry = contract.registry_entries.get(INTAKE_SUBMITTED_TYPE)
    if entry is None:
        raise OperatorToolError(
            f"contract registry has no entry for {INTAKE_SUBMITTED_TYPE}"
        )
    issues: list[str] = []
    if not isinstance(payload, dict):
        return ["payload is not a JSON object"]
    for error in sorted(entry.payload_validator.iter_errors(payload), key=lambda e: list(e.path)):
        location = "/".join(str(part) for part in error.absolute_path) or "<root>"
        issues.append(f"{location}: {error.message}")
    return issues


def _clone_repository_shallow(
    repository: str, base_branch: str, destination: Path
) -> tuple[bool, str | None]:
    """Clone the target repository shallowly at the base branch, credential-free.

    Uses the adapter's canonical URL normalization so ``owner/repo`` and local
    offline remotes behave exactly as elsewhere in the factory. No credentials
    are involved: this is a read-only anonymous clone.
    """

    try:
        url = canonical_repo_url(repository)
    except Exception as error:
        return False, f"cannot derive repository URL for {repository!r}: {error}"
    destination.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            "git",
            "clone",
            "--no-tags",
            "--depth",
            "1",
            "--branch",
            base_branch,
            "--single-branch",
            url,
            str(destination),
        ],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        return False, f"shallow clone of {repository!r} at branch {base_branch!r} failed: {detail}"
    return True, None


def lint_intake_payload(
    payload: Any,
    *,
    contract: Contract,
    repo_root: Path | None = None,
    clone_func: Any = None,
) -> dict[str, Any]:
    """Run the gatekeeper's deterministic intake checks locally.

    Returns a machine-readable report. ``hard_failures`` non-empty means the
    gatekeeper would mechanically reject this submission; the lint command
    maps that to a non-zero exit. ``repo_root`` may point at an existing
    checkout (offline tests, operator reuse); otherwise the target repository
    is cloned shallowly through ``clone_func``.
    """

    from ai_factory_runtime.gatekeeper import mechanical_intake_report
    from ai_factory_runtime.routing import RoutingBlockError, parse_routing_block

    schema_issues = intake_payload_schema_issues(payload, contract)
    if schema_issues:
        return {
            "schema_valid": False,
            "schema_issues": schema_issues,
            "mechanical_report": None,
            "hard_failures": ["payload-schema-invalid"],
        }

    assert isinstance(payload, dict)
    work_text = str(payload["work_text"])
    repository = str(payload["target_repository"])
    base_branch = str(payload["base_branch"])

    routing_error: str | None = None
    try:
        from ai_factory_runtime.gatekeeper import build_pitch_text_from_submission

        parse_routing_block(build_pitch_text_from_submission(payload))
    except RoutingBlockError as error:
        routing_error = str(error)

    clone_error: str | None = None
    temporary_root = None
    effective_root = repo_root
    if effective_root is None:
        temporary_root = Path(tempfile.mkdtemp(prefix="ai-factory-intake-lint-"))
        clone_target = temporary_root / "repo"
        cloner = clone_func if clone_func is not None else _clone_repository_shallow
        ok, clone_error = cloner(repository, base_branch, clone_target)
        if ok:
            effective_root = clone_target

    try:
        if effective_root is None:
            # The clone failed: path existence cannot be determined honestly.
            # Report references as indeterminate and the clone failure itself
            # as the hard failure rather than fabricating absence evidence.
            from ai_factory_runtime.gatekeeper import extract_explicit_path_references

            return {
                "schema_valid": True,
                "schema_issues": [],
                "mechanical_report": {
                    "input_characters": len(work_text),
                    "explicit_references": [
                        {**reference, "exists": None}
                        for reference in extract_explicit_path_references(work_text)
                    ],
                    "hard_failures": [],
                },
                "clone_error": clone_error,
                "hard_failures": [f"clone-unavailable:{clone_error}"],
            }
        mechanical = mechanical_intake_report(
            work_text=work_text, repo_root=effective_root, routing_error=routing_error
        )
        return {
            "schema_valid": True,
            "schema_issues": [],
            "mechanical_report": mechanical,
            "clone_error": None,
            "hard_failures": list(mechanical["hard_failures"]),
        }
    finally:
        if temporary_root is not None:
            shutil.rmtree(temporary_root, ignore_errors=True)
