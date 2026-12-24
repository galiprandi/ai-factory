"""MP-16/17 merger lifecycle support: correlation, verdict validation, risk-arbitration input.

The Merger is the factory's last auditor. Everything in this module is
deterministic machinery: preconditions (same-commit same-chain audit pass AND
green check states), merge-input acquisition through the MP-11 credentialed
boundary into a credential-free workdir, mechanical validation of the agent's
merge-verdict artifact, and merge-time re-verification. No risk judgment lives
here: arbitration verdicts come only from the stochastic merger agent, and
signal correlation is never agent-mediated.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_factory_github import (
    AdapterError,
    PatSecret,
    diff_patch,
    prepare_workdir,
    scan_workdir_for_credentials,
)

CONTAINER_MERGE_DIR = "/work"
MERGE_VERDICT_FILENAME = "merge_verdict.json"
PITCH_FILENAME = "pitch.md"
DIFF_FILENAME = "diff.patch"
CHECKS_FILENAME = "checks.json"
REPO_SUBDIR = "repo"

IMPLEMENTATION_COMPLETED = "ai_factory.implementation.completed.v1"
IMPLEMENTATION_COMPLETED_V2 = "ai_factory.implementation.completed.v2"
IMPLEMENTATION_COMPLETED_TYPES = frozenset({IMPLEMENTATION_COMPLETED, IMPLEMENTATION_COMPLETED_V2})
AUDIT_COMPLETED = "ai_factory.audit.completed.v1"
AUDIT_COMPLETED_V2 = "ai_factory.audit.completed.v2"
AUDIT_COMPLETED_TYPES = frozenset({AUDIT_COMPLETED, AUDIT_COMPLETED_V2})
MERGE_COMPLETED = "ai_factory.merge.completed.v1"
MERGE_COMPLETED_V2 = "ai_factory.merge.completed.v2"
MERGE_COMPLETED_TYPES = frozenset({MERGE_COMPLETED, MERGE_COMPLETED_V2})
PITCH_APPROVED = "ai_factory.pitch.approved.v1"

# Bounded re-verification of pending/missing checks: the merger never fires
# while validation is absent or inconclusive, but CI takes time after a push.
# The merger evaluation is rescheduled a bounded number of times before the
# chain is terminally closed unmerged (loud, never silent, never merged).
MERGER_MAX_RECHECKS = 12
MERGER_RECHECK_BACKOFF_SECONDS = 300.0


class MergerError(RuntimeError):
    """A mechanical merger-lifecycle failure. Always pre-redacted, never semantic."""


@dataclass
class MergerContext:
    """Per-job merger state shared between the dispatcher and the runtime."""

    workdir: Path
    repository: str
    branch: str
    commit: str
    base_branch: str
    pitch_event: dict[str, Any]
    implementation_event: dict[str, Any]
    audit_event: dict[str, Any]
    implementation_count: int
    check_report: dict[str, Any]
    prepare_receipt: dict[str, Any]
    prompt: str = ""


def validate_merge_verdict_artifact(document: Any, *, expected_commit: str) -> tuple[bool, str]:
    """Mechanically validate the merger agent's verdict artifact.

    Schema-conformant: exactly the keys verdict/rationale/commit. Non-empty:
    rationale is a non-empty string. Causally bound: commit matches exactly
    the commit both signals were verified against. No semantic evaluation of
    the rationale happens here.
    """

    if not isinstance(document, dict):
        return False, "merge verdict artifact is not a JSON object"
    allowed = {"verdict", "rationale", "commit"}
    unknown = sorted(set(document) - allowed)
    if unknown:
        return False, f"merge verdict artifact carries unknown fields: {', '.join(unknown)}"
    missing = sorted(allowed - set(document))
    if missing:
        return False, f"merge verdict artifact misses required fields: {', '.join(missing)}"
    if document["verdict"] not in ("auto-merge", "escalate-human"):
        return False, f"verdict must be 'auto-merge' or 'escalate-human', got {document['verdict']!r}"
    if not isinstance(document["rationale"], str) or not document["rationale"].strip():
        return False, "rationale must be a non-empty string"
    if not isinstance(document["commit"], str) or not document["commit"].strip():
        return False, "commit must be a non-empty string"
    if document["commit"] != expected_commit:
        return False, (
            f"merge verdict is not causally bound to the arbitrated commit: artifact carries "
            f"{document['commit']}, expected {expected_commit}"
        )
    return True, ""


def read_merge_verdict_artifact(workdir: Path) -> tuple[Any | None, str]:
    """Read the agent-written merge verdict artifact. Returns (document, error)."""

    path = Path(workdir) / MERGE_VERDICT_FILENAME
    if not path.is_file():
        return None, f"merge verdict artifact {MERGE_VERDICT_FILENAME} absent from the merger output location"
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as error:
        return None, f"merge verdict artifact unreadable: {error}"
    try:
        return json.loads(raw), ""
    except json.JSONDecodeError as error:
        return None, f"merge verdict artifact is not valid JSON: {error}"


def verify_pass_correlation(
    audit_event: dict[str, Any],
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    """Deterministic non-negotiable merger preconditions, chain half.

    Binds same commit AND same causal chain: the triggering audit.completed
    must be a pass verdict whose causation is exactly an
    implementation.completed fact carrying the SAME commit the audit
    certifies. Cross-chain or stale-commit correlation fails closed. Returns
    the implementation event, the pitch event, and the implementation count.
    """

    from ai_factory_runtime.audit import index_events_by_id, resolve_implementation_chain

    data = audit_event.get("data", {})
    if data.get("verdict") != "pass":
        raise MergerError(f"audit verdict is {data.get('verdict')!r}, not pass; merger preconditions unmet")
    audit_commit = str(data.get("commit", "") or "")
    if not audit_commit:
        raise MergerError("audit.completed pass fact carries no commit; correlation impossible, failing closed")
    causation = audit_event.get("causationid")
    if not isinstance(causation, str):
        raise MergerError("audit.completed pass fact has no causation; chain correlation impossible, failing closed")
    indexed = index_events_by_id(events)
    implementation_event = indexed.get(causation)
    if implementation_event is None:
        raise MergerError(
            f"audit causation event {causation} is not visible in the bus replay; failing closed"
        )
    if implementation_event.get("type") not in IMPLEMENTATION_COMPLETED_TYPES:
        raise MergerError(
            f"audit causation event is of type {implementation_event.get('type')}, "
            f"expected {IMPLEMENTATION_COMPLETED}; cross-chain correlation refused"
        )
    implementation_commit = str(implementation_event.get("data", {}).get("commit", "") or "")
    if implementation_commit != audit_commit:
        raise MergerError(
            f"stale-commit correlation refused: audit certifies commit {audit_commit[:12]} but the "
            f"causally-upstream implementation delivered {implementation_commit[:12] or '<missing>'}"
        )
    chain = resolve_implementation_chain(implementation_event, events)
    return {
        "implementation_event": implementation_event,
        "pitch_event": chain["pitch_event"],
        "implementation_count": int(chain["implementation_count"]),
        "commit": audit_commit,
    }


def find_already_integrated_merge(
    *,
    pitch_event: dict[str, Any],
    events: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Find bus proof that this implementation chain already integrated.

    ``merge.completed`` is terminal causality, not merely a success message.
    A duplicated/replayed audit pass for a chain whose root pitch already has
    a merge completion must never re-enter risk arbitration or escalation.
    The comparison is chain-rooted rather than only causation-adjacent so a
    duplicate audit fact (a new event id for the same implementation) still
    recognizes the original merge as terminal for the same chain.
    """

    from ai_factory_runtime.audit import index_events_by_id, resolve_implementation_chain

    indexed = index_events_by_id(events)
    pitch_id = str(pitch_event.get("id", ""))
    if not pitch_id:
        return None
    for event in events:
        if not isinstance(event, dict) or event.get("type") not in MERGE_COMPLETED_TYPES:
            continue
        causation = event.get("causationid")
        if not isinstance(causation, str):
            continue
        audit = indexed.get(causation)
        if not isinstance(audit, dict) or audit.get("type") not in AUDIT_COMPLETED_TYPES:
            continue
        implementation_causation = audit.get("causationid")
        if not isinstance(implementation_causation, str):
            continue
        implementation = indexed.get(implementation_causation)
        if not isinstance(implementation, dict) or implementation.get("type") not in IMPLEMENTATION_COMPLETED_TYPES:
            continue
        try:
            chain = resolve_implementation_chain(implementation, events)
        except Exception:
            # A partial replay cannot prove terminality. Absence of proof is
            # not treated as integration; conservative preconditions continue.
            continue
        merged_pitch = chain.get("pitch_event", {})
        if str(merged_pitch.get("id", "")) == pitch_id:
            return event
    return None


def prepare_merger_input(
    *,
    audit_event: dict[str, Any],
    pitch_event: dict[str, Any],
    implementation_event: dict[str, Any],
    implementation_count: int,
    check_report: dict[str, Any],
    job_id: str,
    workdir_root: Path,
    secret: PatSecret,
) -> MergerContext:
    """Acquire the risk-arbitration input through the credentialed boundary.

    Same acquisition discipline as the audit input: the repository state at
    the verified commit, the delivered diff, the pitch text — plus the
    machine-readable check report the deterministic preconditions produced.
    Scan-verified credential-free before any container sees it.
    """

    from ai_factory_runtime.routing import parse_routing_block

    data = implementation_event.get("data", {})
    repository = str(data.get("repository", "") or "")
    branch = str(data.get("branch", "") or "")
    commit = str(data.get("commit", "") or "")
    if not repository or not commit:
        raise MergerError("implementation.completed fact lacks repository/commit data; merger input cannot be acquired")
    pitch_text = str(pitch_event.get("data", {}).get("pitch_text", ""))
    routing = parse_routing_block(pitch_text)
    if routing.target_repository != repository:
        raise MergerError(
            f"implementation repository {repository!r} does not match the causal pitch routing "
            f"repository {routing.target_repository!r}; refusing to arbitrate inconsistent input"
        )

    clone_dir = Path(workdir_root) / job_id / REPO_SUBDIR
    receipt = prepare_workdir(
        repo=repository,
        workdir=clone_dir,
        actor_name="ai-factory-merger",
        actor_email="ai-factory-merger@ai-factory.local",
        secret=secret,
        checkout_ref=commit,
        base_ref=f"origin/{routing.base_branch}",
    )
    merger_dir = clone_dir.parent
    patch_text = diff_patch(workdir=clone_dir, base_sha=str(receipt["base_sha"]), head_ref=commit)
    (merger_dir / PITCH_FILENAME).write_text(pitch_text, encoding="utf-8")
    (merger_dir / DIFF_FILENAME).write_text(patch_text, encoding="utf-8")
    checks_render = {
        "state": check_report.get("state"),
        "commit": check_report.get("commit"),
        "signals": [
            {key: signal.get(key) for key in ("kind", "name", "status", "conclusion")}
            for signal in check_report.get("signals", [])
        ],
    }
    (merger_dir / CHECKS_FILENAME).write_text(
        json.dumps(checks_render, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    chmod = subprocess.run(
        ["chmod", "-R", "a+rwX", str(merger_dir)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if chmod.returncode != 0:
        shutil.rmtree(merger_dir, ignore_errors=True)
        raise MergerError(f"cannot widen merger workdir permissions for container access: {chmod.stderr.strip()}")

    hits = scan_workdir_for_credentials(merger_dir, secret)
    if hits:
        shutil.rmtree(merger_dir, ignore_errors=True)
        raise MergerError(
            f"credential scan of the packaged merger workdir found token material in {hits}; "
            "workdir destroyed, failing closed"
        )

    context = MergerContext(
        workdir=merger_dir,
        repository=repository,
        branch=branch,
        commit=commit,
        base_branch=routing.base_branch,
        pitch_event=pitch_event,
        implementation_event=implementation_event,
        audit_event=audit_event,
        implementation_count=implementation_count,
        check_report=check_report,
        prepare_receipt={**receipt, "diff_bytes": len(patch_text.encode("utf-8"))},
    )
    context.prompt = build_merger_prompt(context)
    return context


def merger_context_checkpoint(context: MergerContext) -> dict[str, Any]:
    """Serialize the portable recovery state needed to resume registration.

    MP-21 audit correction: job-private checkpoint data, not a domain fact.
    No credential material — the merge verdict artifact lives in the retained
    credential-free workdir; the resumed mechanical steps re-read live state
    through the credentialed boundary with a freshly loaded secret.
    """

    return {
        "workdir": str(context.workdir),
        "repository": context.repository,
        "branch": context.branch,
        "commit": context.commit,
        "base_branch": context.base_branch,
        "pitch_event": context.pitch_event,
        "implementation_event": context.implementation_event,
        "audit_event": context.audit_event,
        "implementation_count": context.implementation_count,
        "check_report": context.check_report,
        "prepare_receipt": context.prepare_receipt,
        "prompt": context.prompt,
    }


def merger_context_from_checkpoint(document: dict[str, Any]) -> MergerContext:
    """Rebuild a merger context from its checkpoint, failing closed on absence."""

    required = (
        "workdir",
        "repository",
        "branch",
        "commit",
        "base_branch",
        "pitch_event",
        "implementation_event",
        "audit_event",
        "implementation_count",
        "check_report",
        "prepare_receipt",
    )
    missing = [key for key in required if key not in document]
    if missing:
        raise MergerError(f"merger checkpoint lacks required fields {missing}; cannot recover")
    return MergerContext(
        workdir=Path(str(document["workdir"])),
        repository=str(document["repository"]),
        branch=str(document["branch"]),
        commit=str(document["commit"]),
        base_branch=str(document["base_branch"]),
        pitch_event=dict(document["pitch_event"]),
        implementation_event=dict(document["implementation_event"]),
        audit_event=dict(document["audit_event"]),
        implementation_count=int(document["implementation_count"]),
        check_report=dict(document["check_report"]),
        prepare_receipt=dict(document["prepare_receipt"]),
        prompt=str(document.get("prompt", "")),
    )


def cleanup_merger_input(context: MergerContext) -> None:
    """Best-effort removal of the ephemeral merger workdir after terminal handling."""

    shutil.rmtree(context.workdir, ignore_errors=True)


MERGER_PROMPT_TEMPLATE = """You are the AI factory merger agent — the factory's last auditor. Two independent witnesses have already verified the delivery you are evaluating: an independent semantic audit PASSED the change against its approved pitch, and the target repository's own continuous validation is GREEN for the exact same commit. Your task is neither of theirs. You perform risk arbitration over the change itself: you decide WHO integrates it — the machine or a human.

# Inputs (already mounted for you)

- The approved pitch text: {workdir}/{pitch_file}
- The delivered diff (unified diff of the delivered work against the base branch): {workdir}/{diff_file}
- The full repository state at the verified commit: {workdir}/{repo_dir}/ (a git workdir checked out at commit {commit})
- The machine-readable validation check report: {workdir}/{checks_file}

# Your task

Evaluate the diff for INTEGRATION RISK:

1. Is this a simple, minor, non-dangerous change — the kind a careful operator would integrate without a second thought once all validations pass? Examples: small additive features, localized fixes, documentation, tests, self-contained increments with clear blast radius limited to the change itself.
2. Or is this sensitive, dangerous, production-risky, or doubtful — the kind that deserves human eyes even when all validations pass? Examples: changes touching authentication/authorization, secrets handling, data destruction or migration logic, infrastructure or deployment configuration, large or hard-to-review diffs, changes whose blast radius is unclear, deletions of significant existing behavior, anything you are not confident about.

When in doubt, escalate. A doubtful change is by definition not a simple safe change. The human is never the bottleneck of this factory — but they are the correct integrator for everything sensitive, and escalating a genuinely risky change is success, not failure.

Explicitly NOT your task:

- Re-auditing the implementation against the pitch (the semantic auditor already passed it).
- Re-running or re-interpreting the repository validation (the check report is final).
- Code style or elegance judgments.

# Required output

Before finishing your turn you MUST write your verdict as a JSON object to exactly this path:

  {workdir}/{verdict_file}

The format is strict — no extra keys, no missing keys:

  {{"verdict": "auto-merge" or "escalate-human", "rationale": "<non-empty string explaining the risk reasoning with specific evidence from the diff>", "commit": "{commit}"}}

# Constraints (binding)

- Work only inside {workdir}. Do not modify the repository state meaningfully; your only output artifact is {workdir}/{verdict_file}.
- You have NO credentials and no access to the remote git host. Do not attempt network access to git remotes. Do not look for or use any credentials, tokens, or secrets.
- When the verdict file is written, finish your turn.
"""


def build_merger_prompt(context: MergerContext) -> str:
    """Construct the merger prompt: inputs, risk-arbitration scope, output format."""

    return MERGER_PROMPT_TEMPLATE.format(
        workdir=CONTAINER_MERGE_DIR,
        pitch_file=PITCH_FILENAME,
        diff_file=DIFF_FILENAME,
        repo_dir=REPO_SUBDIR,
        checks_file=CHECKS_FILENAME,
        verdict_file=MERGE_VERDICT_FILENAME,
        commit=context.commit,
    )


CI_CORRECTION_PROMPT_TEMPLATE = """You are the AI factory builder agent. You are implementing a CORRECTION cycle for a pitch you (or a prior builder run) already delivered once. The delivery passed its semantic audit, but the target repository's own continuous validation FAILED for the delivered commit. Your job is to correct the work so the repository validation passes while the pitch remains fully satisfied.

# Approved pitch (original, still binding)

{pitch_text}

# Continuous-validation failure output from the delivered commit (correction cycle {cycle})

{findings}

# Working instructions (binding)

- Your working copy of the target repository is at {workdir}. It is already cloned and checked out on the EXISTING delivery branch, which carries the previously delivered work. Work only inside {workdir}.
- Continue on this same branch: make additional corrective commits. Do not rewrite or undo existing history; do not create a new branch. The pull request thread is shared — your corrections become additional commits on it.
- Git identity is already configured locally in the repository. Commit your work locally with `git -C {workdir}` commands. Make small, coherent commits.
- You have NO credentials and no network access to the remote git host. Do not attempt to push, fetch, pull, or configure remotes or credential helpers. Delivery is not your job: the factory delivers your committed work mechanically after you finish.
- Do not look for or use any credentials, tokens, or secrets. The credential file mounted for your own agent runtime authentication is outside {workdir} and must never be read, copied, printed, or committed.
- The repository validates itself through its own machinery (typically a validation script and CI workflow living in that repository). Read the failure output carefully and fix the root cause — do not weaken, disable, or game the validation itself. If the validation machinery in the target repository is itself broken in a way the pitch does not cover, use the request_human_help tool with a precise summary instead of patching around it.
- Address the validation failure precisely. Beyond the failure, the original pitch remains the full specification: the corrected result must still satisfy it entirely.
- When the corrections are complete and committed locally, finish your turn. If you cannot complete the work, use the request_human_help tool with a precise summary and context, then finish your turn.
"""


def build_ci_correction_prompt(*, pitch_text: str, failure_output: str, cycle: int) -> str:
    """Compose the CI-failure correction prompt: original pitch + check failure output."""

    return CI_CORRECTION_PROMPT_TEMPLATE.format(
        pitch_text=pitch_text,
        findings=failure_output,
        cycle=cycle,
        workdir="/work",
    )
