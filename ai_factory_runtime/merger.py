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

# MP-29 deterministic integration-state classification of the open pull
# request for the audited commit. Machine mergeability is a mechanical
# precondition, never a stochastic risk question and never a transient retry:
# a conflicted branch can never merge, so retrying the same unchanged merge is
# doomed by construction. GitHub computes ``mergeable`` asynchronously, so
# ``None`` is a legitimate machine answer ("not yet computed") that degrades
# to bounded re-verification — never to a merge and never to a correction.
MERGEABILITY_CLEAN = "clean"
MERGEABILITY_CONFLICT = "conflict"
MERGEABILITY_UNKNOWN = "unknown"
# The open PR thread exists but its head is not the audited commit: the
# machine state read cannot speak for the audited commit at all.
MERGEABILITY_FOREIGN_HEAD = "foreign-head"
# No open pull request exists for the delivery branch.
MERGEABILITY_ABSENT_PR = "absent-pr"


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


MERGE_CONFLICT_REDISPATCH_DATA_KEY = "merge_conflict_redispatch_of"


def count_merge_conflict_redispatches(
    events: list[dict[str, Any]],
    original_pitch_id: str,
) -> int:
    """Count the automatic merge-conflict re-dispatches a chain already consumed.

    The counter is a pure function of bus facts, never local state: each
    automatic re-dispatch republishes the original triggering pitch event as a
    NEW additive fact whose payload carries the original pitch id under the
    additive key ``merge_conflict_redispatch_of``. Existing event types and
    pre-existing payload keys are never mutated — the marker is additive and
    absent in every pre-existing fact.

    Counting is anchored at the chain ROOT, not at whichever pitch generation
    the walk happened to reach: a re-dispatched pitch's own causal chain is
    rooted at the re-publication event, so keying the counter by that event's
    id would reset the budget every generation and create an unbounded
    redispatch loop. The marker therefore always names the ORIGINAL pitch id
    (re-dispatches of re-dispatches still carry the root id), and counting
    walks the marker chain transitively: if the pitch the chain resolved to is
    itself a redispatch fact, the count includes every redispatch in its
    lineage, so exactly one automatic re-dispatch exists per root chain ever.
    """

    if not original_pitch_id:
        return 0
    indexed = index_events_by_id_fallback(events)
    # Resolve the root pitch id transitively: a pitch that is itself a
    # redispatch fact inherits the lineage of the pitch it re-drives.
    root_id = str(original_pitch_id)
    seen: set[str] = set()
    current = indexed.get(root_id)
    for _step in range(20):
        if current is None or not isinstance(current, dict):
            break
        data = current.get("data", {})
        marker = str(data.get(MERGE_CONFLICT_REDISPATCH_DATA_KEY, "") or "") if isinstance(data, dict) else ""
        if not marker or marker in seen:
            break
        seen.add(marker)
        root_id = marker
        current = indexed.get(marker)
    count = 0
    for event in events:
        if not isinstance(event, dict) or event.get("type") != PITCH_APPROVED:
            continue
        data = event.get("data", {})
        if not isinstance(data, dict):
            continue
        marker = str(data.get(MERGE_CONFLICT_REDISPATCH_DATA_KEY, "") or "")
        if not marker:
            continue
        # A redispatch fact belongs to this root chain when its marker names
        # the root directly OR any pitch inside the root's redispatch lineage
        # (a redispatch of a redispatch still belongs to the same root chain).
        if marker == root_id or marker in seen:
            count += 1
    return count


def index_events_by_id_fallback(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for event in events:
        if isinstance(event, dict) and isinstance(event.get("id"), str):
            indexed[event["id"]] = event
    return indexed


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

{operator_guidance_section}# Continuous-validation failure output from the delivered commit (correction cycle {cycle})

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


def build_ci_correction_prompt(*, pitch_text: str, failure_output: str, cycle: int, operator_guidance: str | None = None) -> str:
    """Compose the CI-failure correction prompt: original pitch + check failure output.

    Resolution-armed redispatches render the operator guidance prominently as
    instructions that complement — never replace — the failure output.
    """

    from ai_factory_runtime.delivery import operator_guidance_section

    return CI_CORRECTION_PROMPT_TEMPLATE.format(
        pitch_text=pitch_text,
        operator_guidance_section=operator_guidance_section(operator_guidance),
        findings=failure_output,
        cycle=cycle,
        workdir="/work",
    )


def classify_open_pr_mergeability(*, pr_state: dict[str, Any] | None, expected_commit: str) -> dict[str, Any]:
    """Classify the open PR's machine integration state for the audited commit.

    MP-29 deterministic mergeability gate. The classification is mechanical:
    it reads GitHub's ``mergeable`` answer for the open pull request whose
    head is exactly the audited commit. It never arbitrates risk, never
    resolves a conflict, and never invents a state: an unreadable or foreign
    PR is reported as such and the caller keeps its existing behavior.

    Returns a machine-readable classification document:
    ``{"mergeability": <state>, "pr_number": ..., "pr_head_sha": ...,
    "mergeable": <raw machine answer>, "base_ref": ...}``.
    """

    if not expected_commit:
        raise MergerError("mergeability classification requires the audited commit; failing closed")
    if pr_state is None:
        return {"mergeability": MERGEABILITY_ABSENT_PR}
    head = str(pr_state.get("head_sha", "") or "")
    if head != expected_commit:
        return {
            "mergeability": MERGEABILITY_FOREIGN_HEAD,
            "pr_number": pr_state.get("number"),
            "pr_head_sha": head,
            "mergeable": pr_state.get("mergeable"),
            "base_ref": pr_state.get("base_ref"),
        }
    mergeable = pr_state.get("mergeable")
    if mergeable is None:
        return {
            "mergeability": MERGEABILITY_UNKNOWN,
            "pr_number": pr_state.get("number"),
            "pr_head_sha": head,
            "mergeable": None,
            "base_ref": pr_state.get("base_ref"),
        }
    if mergeable is False:
        return {
            "mergeability": MERGEABILITY_CONFLICT,
            "pr_number": pr_state.get("number"),
            "pr_head_sha": head,
            "mergeable": False,
            "base_ref": pr_state.get("base_ref"),
        }
    if mergeable is True:
        return {
            "mergeability": MERGEABILITY_CLEAN,
            "pr_number": pr_state.get("number"),
            "pr_head_sha": head,
            "mergeable": True,
            "base_ref": pr_state.get("base_ref"),
        }
    # Anything else (a future/unknown machine value) is ambiguity: never clean,
    # never a conflict. The caller reschedules bounded re-verification.
    return {
        "mergeability": MERGEABILITY_UNKNOWN,
        "pr_number": pr_state.get("number"),
        "pr_head_sha": head,
        "mergeable": mergeable,
        "base_ref": pr_state.get("base_ref"),
    }


def render_merge_conflict_findings(
    *,
    repository: str,
    branch: str,
    base_branch: str,
    commit: str,
    pr_number: int | None,
    pr_head_sha: str | None,
    machine_mergeable: Any,
    http_status: int | None,
    detail: str,
) -> str:
    """Render the precise conflict evidence the correction context carries.

    The builder sees machine-readable facts only: which repository, which
    delivery branch, which base branch, which audited commit, and exactly what
    GitHub said. No semantic conflict-resolution judgment is embedded here —
    the merger never resolves conflicts, the builder does.
    """

    lines = [
        "GitHub reports the delivery branch no longer integrates with the current base branch.",
        f"repository: {repository}",
        f"delivery branch: {branch}",
        f"target base branch: {base_branch}",
        f"audited commit on the branch: {commit}",
    ]
    if pr_number is not None:
        lines.append(f"pull request: #{pr_number}")
    if pr_head_sha is not None:
        lines.append(f"pull request head reported by GitHub: {pr_head_sha}")
    if machine_mergeable is not None:
        lines.append(f"machine mergeable state: {machine_mergeable!r}")
    if http_status is not None:
        lines.append(f"merge API HTTP status: {http_status}")
    if detail:
        lines.append(f"machine evidence: {detail}")
    return "\n".join(lines)


MERGE_CONFLICT_CORRECTION_PROMPT_TEMPLATE = """You are the AI factory builder agent. You are implementing a CORRECTION cycle for a pitch you (or a prior builder run) already delivered once. The delivered work PASSED its independent semantic audit, and this is NOT an audit rejection and NOT a continuous-validation failure: the delivered work itself was judged correct. The delivery branch has fallen behind the current base branch and GitHub now reports the pull request as having merge conflicts. Your job is to integrate the current base branch into the existing delivery branch, resolving the conflicts coherently so that BOTH the approved pitch's delivered behavior AND the already-merged baseline behavior on the base branch are preserved.

# Approved pitch (original, still binding)

{pitch_text}

{operator_guidance_section}# Merge-conflict evidence from GitHub (correction cycle {cycle})

{findings}

# Working instructions (binding)

- Your working copy of the target repository is at {workdir}. It is already cloned and checked out on the EXISTING delivery branch `{branch}`, which carries the previously delivered (audited) work. Work only inside {workdir}.
- Integrate the locally available current base branch into this delivery branch: run `git -C {workdir} merge origin/{base_branch}` (the clone already carries the base branch locally; that local tip IS the current base branch for this correction). Resolve the reported conflicts coherently and commit the integration. If the merge is already up to date, verify the branch state and finish your turn without inventing changes.
- Resolve every conflict coherently: the resolution must preserve BOTH the pitch's delivered behavior AND the already-merged baseline behavior that came in from the base branch. Never resolve a conflict by discarding baseline functionality, and never resolve it by undoing the pitch's delivered work. Where the two genuinely collide, preserve the intent of both.
- After integrating, the original pitch remains the full specification: the integrated result must still satisfy it entirely.
- Continue on this same branch: your integration and any corrective work are ordinary additional commits on this existing branch. Do not rewrite or undo existing history, do not rebase, do not amend existing commits, do not create a new branch, and never force anything. The pull request thread is shared — your commits become additional commits on it.
- Git identity is already configured locally in the repository. Commit your work locally with `git -C {workdir}` commands. Make small, coherent commits.
- You have NO credentials and no network access to the remote git host. Do not attempt to push, fetch, pull, or configure remotes or credential helpers. Delivery is not your job: the factory delivers your committed work mechanically after you finish.
- Do not look for or use any credentials, tokens, or secrets. The credential file mounted for your own agent runtime authentication is outside {workdir} and must never be read, copied, printed, or committed.
- If the conflicts cannot be resolved coherently while preserving both the pitch and the baseline behavior — for example the base branch removed or fundamentally changed something the pitch depends on — do NOT improvise a product decision. Use the request_human_help tool with a precise summary, then finish your turn.
- When the integration is complete and committed locally, finish your turn.
"""


def build_merge_conflict_correction_prompt(
    *,
    pitch_text: str,
    findings: str,
    branch: str,
    base_branch: str,
    cycle: int,
    operator_guidance: str | None = None,
) -> str:
    """Compose the merge-conflict correction prompt.

    MP-29: integration-specific feedback. This prompt is deliberately distinct
    from the semantic-audit correction prompt (rejected work) and the CI
    correction prompt (failing validation): here the work was accepted, the
    branch is merely stale against the base branch, and the required action is
    an ordinary integration commit on the same branch — never a push, never a
    fetch, never history rewriting, never a new pull request.
    """

    from ai_factory_runtime.delivery import operator_guidance_section

    return MERGE_CONFLICT_CORRECTION_PROMPT_TEMPLATE.format(
        pitch_text=pitch_text,
        operator_guidance_section=operator_guidance_section(operator_guidance),
        findings=findings,
        branch=branch,
        base_branch=base_branch,
        cycle=cycle,
        workdir="/work",
    )


def render_reconciliation_evidence_section(evidence: dict[str, Any]) -> str:
    """Render the deterministic reconciliation facts attached to a correction.

    MP-39: the corrector receives exact machine evidence — which hunks the
    deterministic mechanical reconciler classified as semantic and why, or
    why the verified reconciliation did not happen — so it never burns
    budget re-deriving what the machinery already knows, and never treats a
    semantic hunk as mechanically fixable. Purely evidentiary rendering:
    no resolution advice, no judgment.
    """

    outcome = str(evidence.get("reconciliation_outcome", "") or "")
    semantic_hunks = evidence.get("reconciliation_semantic_hunks")
    verification_error = str(evidence.get("reconciliation_verification_error", "") or "")
    detail = str(evidence.get("reconciliation_detail", "") or "")
    if not outcome and not semantic_hunks:
        return ""
    lines = [
        "# Deterministic pre-merge mechanical reconciliation facts (machine evidence)",
        "",
        "Before this correction was dispatched, the factory's deterministic mechanical reconciler "
        "attempted a purely mechanical integration of the base branch into your delivery branch. "
        "Its verdict is machine evidence, exactly:",
    ]
    if outcome == "semantic-conflict" or semantic_hunks:
        lines.append(
            "- outcome: SEMANTIC CONFLICT — the conflict is NOT mechanically resolvable. "
            "The reconciler mutated nothing: your delivery branch is exactly as the audited delivery left it."
        )
        if isinstance(semantic_hunks, list) and semantic_hunks:
            lines.append("- the exact hunks classified as semantic (these are the conflicts YOU must resolve coherently):")
            for hunk in semantic_hunks[:50]:
                path = hunk.get("path", "<unknown>")
                index = hunk.get("index")
                reason = hunk.get("reason", "")
                lines.append(f"  - file `{path}` hunk {index}: {reason}")
                ours = hunk.get("ours") or []
                base = hunk.get("base") or []
                theirs = hunk.get("theirs") or []
                if ours:
                    lines.append("    your delivery side added/edited:")
                    lines.extend(f"      | {line}" for line in ours[:40])
                if base:
                    lines.append("    base region both sides edited:")
                    lines.extend(f"      | {line}" for line in base[:40])
                if theirs:
                    lines.append("    base-branch side added/edited:")
                    lines.extend(f"      | {line}" for line in theirs[:40])
        lines.append(
            "- every OTHER conflict in the merge was mechanically resolvable; only the hunks listed above "
            "are genuinely semantic. Resolve precisely those, preserving BOTH the pitch's delivered behavior "
            "AND the baseline behavior."
        )
    elif outcome == "verification-failed":
        lines.append(
            "- outcome: VERIFICATION FAILED — the reconciler produced a mechanically merged tree, but the tree "
            "FAILED the repository validation gate, so the reconciliation did not happen and nothing was pushed. "
            "Your delivery branch is exactly as the audited delivery left it."
        )
        if verification_error:
            lines.append("- validation failure evidence from the reconciled tree:")
            lines.append("  " + verification_error.replace("\n", "\n  ")[:1800])
    elif outcome == "unresolvable":
        lines.append(
            "- outcome: UNRESOLVABLE — the mechanical classification resolved every conflict hunk but the "
            "resolution application could not produce a clean tree; nothing was pushed."
        )
        if detail:
            lines.append(f"- machine detail: {detail[:800]}")
    return "\n".join(lines)
