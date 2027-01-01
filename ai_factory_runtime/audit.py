"""MP-15 audit lifecycle support: input acquisition, verdict validation, chain walking.

The Auditor is the factory's first semantic validation actor. Everything in
this module is deterministic machinery: it acquires the audit input (the
causally-upstream pitch text, the delivered diff, the repository state at the
audited commit) through the MP-11 credentialed boundary into a credential-free
workdir, validates the agent's verdict artifact mechanically (schema-conformant,
non-empty, causally bound), and walks causation chains for correction budget
accounting. No semantic judgment lives here: verdicts come only from the agent.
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
from ai_factory_runtime.routing import parse_routing_block

CONTAINER_AUDIT_DIR = "/work"
VERDICT_FILENAME = "verdict.json"
PITCH_FILENAME = "pitch.md"
DIFF_FILENAME = "diff.patch"
REPO_SUBDIR = "repo"

# Correction budget: at most 2 correction cycles per implementation chain,
# i.e. at most 3 builder runs total (the initial build plus two corrections).
MAX_IMPLEMENTATION_RUNS = 3

# Merge-conflict-class correction cycles are tracked separately from
# semantic-reject-class cycles: branch aging caused by sibling chains merging
# meanwhile is mechanical integration staleness, not semantic rejection of the
# delivered work. A chain classified as merge-conflict-led (the first
# correction feedback in the chain was a merge conflict, with no semantic
# audit reject anywhere in it) is bounded to 4 correction cycles — 5 builder
# runs total — and additionally granted exactly one automatic re-dispatch of
# the original triggering event after that budget is spent, before any human
# escalation. Chains carrying a semantic audit reject keep the shared budget
# (MAX_IMPLEMENTATION_RUNS) exactly as before.
MAX_MERGE_CONFLICT_IMPLEMENTATION_RUNS = 5
MAX_MERGE_CONFLICT_REDISPATCHES = 1

IMPLEMENTATION_COMPLETED = "ai_factory.implementation.completed.v1"
IMPLEMENTATION_COMPLETED_V2 = "ai_factory.implementation.completed.v2"
IMPLEMENTATION_COMPLETED_TYPES = frozenset({IMPLEMENTATION_COMPLETED, IMPLEMENTATION_COMPLETED_V2})
AUDIT_COMPLETED = "ai_factory.audit.completed.v1"
AUDIT_COMPLETED_V2 = "ai_factory.audit.completed.v2"
AUDIT_COMPLETED_TYPES = frozenset({AUDIT_COMPLETED, AUDIT_COMPLETED_V2})
PITCH_APPROVED = "ai_factory.pitch.approved.v1"


class AuditError(RuntimeError):
    """A mechanical audit-lifecycle failure. Always pre-redacted, never semantic."""


@dataclass
class AuditContext:
    """Per-job audit state shared between the dispatcher and the runtime."""

    workdir: Path
    repository: str
    branch: str
    commit: str
    base_branch: str
    pitch_event: dict[str, Any]
    implementation_event: dict[str, Any]
    implementation_count: int
    prepare_receipt: dict[str, Any]
    prompt: str = ""


def index_events_by_id(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for event in events:
        if isinstance(event, dict) and isinstance(event.get("id"), str):
            indexed[event["id"]] = event
    return indexed


def resolve_implementation_chain(
    implementation_event: dict[str, Any],
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    """Walk the causation chain backwards from an implementation.completed fact.

    Returns the causally-upstream pitch event and the number of
    implementation.completed facts in the chain (the builder runs so far,
    including the audited one). Fails closed on a broken chain: an audit must
    never evaluate against a stale or wrong pitch.
    """

    indexed = index_events_by_id(events)
    chain: list[str] = []
    implementation_count = 0
    current = implementation_event
    for _step in range(100):
        chain.append(str(current.get("id")))
        if current.get("type") in IMPLEMENTATION_COMPLETED_TYPES:
            implementation_count += 1
        # The pitch is the audit boundary regardless of whether it was a
        # governance-rooted event or itself caused by intake-gatekeeper
        # verdict machinery. Upstream intake history is valuable lineage, but
        # it is not part of the builder/auditor correction chain.
        if current.get("type") == PITCH_APPROVED:
            return {
                "pitch_event": current,
                "implementation_count": implementation_count,
                "chain": chain,
            }
        causation = current.get("causationid")
        if not isinstance(causation, str):
            raise AuditError(
                f"causal chain broken at event {current.get('id')} of type {current.get('type')}: "
                "no causation and not a pitch; refusing to audit against a guessed pitch"
            )
        parent = indexed.get(causation)
        if parent is None:
            raise AuditError(
                f"causal chain broken: causation event {causation} of {current.get('id')} "
                "is not visible in the bus replay; refusing to audit against a guessed pitch"
            )
        current = parent
    raise AuditError("causal chain walk exceeded 100 steps; refusing to audit")


def analyze_correction_chain(
    implementation_event: dict[str, Any],
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    """Classify the correction history of one implementation chain.

    Additive deterministic budget accounting: the correction class is derived
    purely from bus facts, never from local dispatcher state. Walking the same
    causation chain ``resolve_implementation_chain`` walks, every audit fact
    inside the chain is inspected:

    - any ``reject`` verdict anywhere in the chain means the chain carries
      semantic rejection history: the shared semantic budget applies;
    - otherwise, when the chain has more than one builder run, the chain was
      correction-driven exclusively by mechanical feedback (merge-conflict or
      CI integration feedback): the merge-conflict-class budget applies.

    Returns ``{"pitch_event", "implementation_count", "chain",
    "has_semantic_reject", "chain_class"}`` where chain_class is
    ``"merge-conflict"`` or ``"semantic"``. This helper invents no state:
    everything it reports is a pure function of the causal facts.
    """

    base = resolve_implementation_chain(implementation_event, events)
    indexed = index_events_by_id(events)
    chain_documents = [
        indexed[event_id]
        for event_id in reversed(base["chain"])
        if event_id in indexed
    ]
    has_semantic_reject = any(
        document.get("type") in AUDIT_COMPLETED_TYPES
        and document.get("data", {}).get("verdict") == "reject"
        for document in chain_documents
    )
    correction_driven = int(base["implementation_count"]) > 1
    chain_class = "merge-conflict" if (correction_driven and not has_semantic_reject) else "semantic"
    return {
        **base,
        "has_semantic_reject": has_semantic_reject,
        "chain_class": chain_class,
        "max_implementation_runs": (
            MAX_MERGE_CONFLICT_IMPLEMENTATION_RUNS if chain_class == "merge-conflict" else MAX_IMPLEMENTATION_RUNS
        ),
    }


def validate_verdict_artifact(document: Any, *, expected_commit: str) -> tuple[bool, str]:
    """Mechanically validate the agent-written verdict artifact.

    Schema-conformant: exactly the keys verdict/findings/audited_commit.
    Non-empty: findings is a non-empty string. Causally bound: audited_commit
    matches exactly the commit carried by the implementation.completed fact
    being audited. No semantic evaluation of the findings content happens here.
    """

    if not isinstance(document, dict):
        return False, "verdict artifact is not a JSON object"
    allowed = {"verdict", "findings", "audited_commit"}
    unknown = sorted(set(document) - allowed)
    if unknown:
        return False, f"verdict artifact carries unknown fields: {', '.join(unknown)}"
    missing = sorted(allowed - set(document))
    if missing:
        return False, f"verdict artifact misses required fields: {', '.join(missing)}"
    if document["verdict"] not in ("pass", "reject"):
        return False, f"verdict must be 'pass' or 'reject', got {document['verdict']!r}"
    if not isinstance(document["findings"], str) or not document["findings"].strip():
        return False, "findings must be a non-empty string"
    if not isinstance(document["audited_commit"], str) or not document["audited_commit"].strip():
        return False, "audited_commit must be a non-empty string"
    if document["audited_commit"] != expected_commit:
        return False, (
            f"verdict is not causally bound to the audited commit: artifact carries "
            f"{document['audited_commit']}, expected {expected_commit}"
        )
    return True, ""


def prepare_audit_input(
    *,
    triggering_event: dict[str, Any],
    pitch_event: dict[str, Any],
    implementation_count: int,
    job_id: str,
    workdir_root: Path,
    secret: PatSecret,
) -> AuditContext:
    """Acquire the audit input through the credentialed boundary.

    Clones the repository at the audited commit into a fresh scan-verified
    credential-free workdir, computes the delivered diff against the pitch's
    base branch, and packages pitch text + diff + repo state for the container.
    """

    data = triggering_event.get("data", {})
    repository = str(data.get("repository", "") or "")
    branch = str(data.get("branch", "") or "")
    commit = str(data.get("commit", "") or "")
    if not repository or not commit:
        raise AuditError(
            "implementation.completed fact lacks repository/commit data; audit input cannot be acquired"
        )
    pitch_text = str(pitch_event.get("data", {}).get("pitch_text", ""))
    routing = parse_routing_block(pitch_text)
    if routing.target_repository != repository:
        raise AuditError(
            f"implementation repository {repository!r} does not match the causal pitch routing "
            f"repository {routing.target_repository!r}; refusing to audit inconsistent input"
        )

    clone_dir = Path(workdir_root) / job_id / REPO_SUBDIR
    receipt = prepare_workdir(
        repo=repository,
        workdir=clone_dir,
        actor_name="ai-factory-auditor",
        actor_email="ai-factory-auditor@ai-factory.local",
        secret=secret,
        checkout_ref=commit,
        base_ref=f"origin/{routing.base_branch}",
    )
    audit_dir = clone_dir.parent
    patch_text = diff_patch(workdir=clone_dir, base_sha=str(receipt["base_sha"]), head_ref=commit)
    (audit_dir / PITCH_FILENAME).write_text(pitch_text, encoding="utf-8")
    (audit_dir / DIFF_FILENAME).write_text(patch_text, encoding="utf-8")

    # The containerized agent runtime does not necessarily execute with the
    # host user's uid; same widening rationale as the builder workdir.
    chmod = subprocess.run(
        ["chmod", "-R", "a+rwX", str(audit_dir)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if chmod.returncode != 0:
        shutil.rmtree(audit_dir, ignore_errors=True)
        raise AuditError(f"cannot widen audit workdir permissions for container access: {chmod.stderr.strip()}")

    # Re-scan the complete packaged audit dir (repo + pitch + diff) so the
    # credential-free evidence covers exactly what enters the container.
    hits = scan_workdir_for_credentials(audit_dir, secret)
    if hits:
        shutil.rmtree(audit_dir, ignore_errors=True)
        raise AuditError(
            f"credential scan of the packaged audit workdir found token material in {hits}; "
            "workdir destroyed, failing closed"
        )

    context = AuditContext(
        workdir=audit_dir,
        repository=repository,
        branch=branch,
        commit=commit,
        base_branch=routing.base_branch,
        pitch_event=pitch_event,
        implementation_event=triggering_event,
        implementation_count=implementation_count,
        prepare_receipt={**receipt, "diff_bytes": len(patch_text.encode("utf-8"))},
    )
    context.prompt = build_audit_prompt(context)
    return context


def audit_context_checkpoint(context: AuditContext) -> dict[str, Any]:
    """Serialize the portable recovery state needed to resume registration.

    MP-21 audit correction: this is job-private checkpoint data, not a domain
    fact. It contains no credential material — the verdict artifact lives in
    the retained credential-free workdir this document points at, and the
    mechanical validation/publication steps that resume from it need no
    secrets at all.
    """

    return {
        "workdir": str(context.workdir),
        "repository": context.repository,
        "branch": context.branch,
        "commit": context.commit,
        "base_branch": context.base_branch,
        "pitch_event": context.pitch_event,
        "implementation_event": context.implementation_event,
        "implementation_count": context.implementation_count,
        "prepare_receipt": context.prepare_receipt,
        "prompt": context.prompt,
    }


def audit_context_from_checkpoint(document: dict[str, Any]) -> AuditContext:
    """Rebuild an audit context from its checkpoint, failing closed on absence."""

    required = (
        "workdir",
        "repository",
        "branch",
        "commit",
        "base_branch",
        "pitch_event",
        "implementation_event",
        "implementation_count",
        "prepare_receipt",
    )
    missing = [key for key in required if key not in document]
    if missing:
        raise AuditError(f"audit checkpoint lacks required fields {missing}; cannot recover")
    return AuditContext(
        workdir=Path(str(document["workdir"])),
        repository=str(document["repository"]),
        branch=str(document["branch"]),
        commit=str(document["commit"]),
        base_branch=str(document["base_branch"]),
        pitch_event=dict(document["pitch_event"]),
        implementation_event=dict(document["implementation_event"]),
        implementation_count=int(document["implementation_count"]),
        prepare_receipt=dict(document["prepare_receipt"]),
        prompt=str(document.get("prompt", "")),
    )


def cleanup_audit_input(context: AuditContext) -> None:
    """Best-effort removal of the ephemeral audit workdir after terminal handling."""

    shutil.rmtree(context.workdir, ignore_errors=True)


def read_verdict_artifact(workdir: Path) -> tuple[Any | None, str]:
    """Read the agent-written verdict artifact. Returns (document, error)."""

    path = Path(workdir) / VERDICT_FILENAME
    if not path.is_file():
        return None, f"verdict artifact {VERDICT_FILENAME} absent from the audit output location"
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as error:
        return None, f"verdict artifact unreadable: {error}"
    try:
        return json.loads(raw), ""
    except json.JSONDecodeError as error:
        return None, f"verdict artifact is not valid JSON: {error}"


AUDIT_PROMPT_TEMPLATE = """You are the AI factory auditor agent. You independently evaluate whether one delivered implementation satisfies the business intent of its approved pitch.

# Inputs (already mounted for you)

- The approved pitch text: {workdir}/{pitch_file}
- The delivered diff (unified diff of the delivered work against the base branch): {workdir}/{diff_file}
- The full repository state at the audited commit: {workdir}/{repo_dir}/ (a git workdir checked out at commit {commit})

# Your task

Evaluate the delivered work against the pitch's business intent:

1. Does the implementation satisfy the pitch's stated goal and requirements (acceptance criteria)?
2. Does it respect the pitch's scope: nothing required is missing, nothing out-of-scope was added?
3. Does it respect the pitch's explicit constraints?

You MAY execute the code inside this container to form your judgment (for example running verification scripts or inspecting behavior). The repository state at the audited commit is available for exactly this purpose. Treat execution output as evidence for your judgment.

Judge the requirements AS WRITTEN. The pitch is the human's approval artifact — not a draft open to reinterpretation:

- If the pitch's requirements contradict each other so that no implementation can satisfy all of them as written, the pitch is unsatisfiable by construction. Your verdict MUST be reject in that case, and the findings must name the contradictory requirements precisely. This holds regardless of how sensible the builder's own reconciliation or reinterpretation was: a pass verdict certifies that the work satisfies the approved pitch as written, and no work can satisfy a contradiction.
- You MAY additionally note in your findings when the builder's reconciliation is obviously the correct product resolution — that informs the human — but you must never ratify a silent reshape with a pass.
- The same discipline applies to lesser drift: if the builder implemented a reasonable-but-different reading of an ambiguous requirement, judge the written requirement, and use your findings to report the divergence.

Explicitly NOT your task — do not reject or pass on these grounds:

- Code style, code quality, elegance, or idiomaticity.
- Test quality or coverage.
- Security analysis.

# Required output

Before finishing your turn you MUST write your verdict as a JSON object to exactly this path:

  {workdir}/{verdict_file}

The format is strict — no extra keys, no missing keys:

  {{"verdict": "pass" or "reject", "findings": "<non-empty string describing what you checked and what you found, including specific evidence>", "audited_commit": "{commit}"}}

If you reject, the findings must precisely identify which pitch requirements are unmet or which scope/constraint violations you found, with the evidence you gathered — another agent will implement corrections guided only by your findings and the pitch.

# Constraints (binding)

- Work only inside {workdir}. Do not modify the repository state meaningfully; your only output artifact is {workdir}/{verdict_file}.
- You have NO credentials and no access to the remote git host. Do not attempt network access to git remotes. Do not look for or use any credentials, tokens, or secrets.
- When the verdict file is written, finish your turn.
"""


def build_audit_prompt(context: AuditContext) -> str:
    """Construct the auditor prompt: inputs, evaluation scope, output format."""

    return AUDIT_PROMPT_TEMPLATE.format(
        workdir=CONTAINER_AUDIT_DIR,
        pitch_file=PITCH_FILENAME,
        diff_file=DIFF_FILENAME,
        repo_dir=REPO_SUBDIR,
        verdict_file=VERDICT_FILENAME,
        commit=context.commit,
    )


CORRECTION_PROMPT_TEMPLATE = """You are the AI factory builder agent. You are implementing a CORRECTION cycle for a pitch you (or a prior builder run) already delivered once. An independent auditor rejected the delivery. Your job is to correct the work so it satisfies the pitch.

# Approved pitch (original, still binding)

{pitch_text}

{operator_guidance_section}# Auditor findings from the rejected audit (correction cycle {cycle})

{findings}

# Working instructions (binding)

- Your working copy of the target repository is at {workdir}. It is already cloned and checked out on the EXISTING delivery branch, which carries the previously delivered (rejected) work. Work only inside {workdir}.
- Continue on this same branch: make additional corrective commits. Do not rewrite or undo existing history; do not create a new branch. The pull request thread is shared — your corrections become additional commits on it.
- Git identity is already configured locally in the repository. Commit your work locally with `git -C {workdir}` commands. Make small, coherent commits.
- You have NO credentials and no network access to the remote git host. Do not attempt to push, fetch, pull, or configure remotes or credential helpers. Delivery is not your job: the factory delivers your committed work mechanically after you finish.
- Do not look for or use any credentials, tokens, or secrets. The credential file mounted for your own agent runtime authentication is outside {workdir} and must never be read, copied, printed, or committed.
- Address every audit finding precisely. Beyond the findings, the original pitch remains the full specification: the corrected result must satisfy it entirely.
- STOP CONDITION — internal contradiction: if the pitch's requirements contradict each other so that no implementation can satisfy all of them as written, do NOT implement or preserve a reconciliation of your own. Use the request_human_help tool with a precise summary naming the contradictory requirements, then finish your turn.
- When the corrections are complete and committed locally, finish your turn. If you cannot complete the work, use the request_human_help tool with a precise summary and context, then finish your turn.
"""


def build_correction_prompt(*, pitch_text: str, findings: str, cycle: int, operator_guidance: str | None = None) -> str:
    """Compose the correction prompt: original pitch + audit findings + continuation instructions.

    When the redispatch was armed by a human resolution carrying operator
    guidance, that guidance is rendered prominently as operator instructions
    that complement — never replace — the audit findings.
    """

    from ai_factory_runtime.delivery import operator_guidance_section

    return CORRECTION_PROMPT_TEMPLATE.format(
        pitch_text=pitch_text,
        operator_guidance_section=operator_guidance_section(operator_guidance),
        findings=findings,
        cycle=cycle,
        workdir="/work",
    )
