"""MP-14 git-delivery lifecycle wrapper for git-enabled actors.

For actors whose catalog entry carries a ``git`` delivery spec, the job
lifecycle becomes:

    prepare_workdir (MP-11 adapter) -> mount workdir into the container ->
    run the agent -> after exit: credential re-scan -> inspect_diff ->
    push_branch -> open_pr.

The runtime/dispatcher layer then emits exactly one mechanical
``implementation.completed`` fact caused by the triggering pitch. There is no
semantic judgment anywhere in this module: delivery is purely mechanical
(commits exist, policy passes, branch pushed, PR opened). Policy violations
and empty delivery are failures that flow into the MP-12/13 retry/escalation
machinery unchanged.

Credentials never enter the container: the adapter performs every
credentialed operation host-side; the workdir is scan-verified
credential-free before the agent starts and re-scanned after the agent exits,
before any push.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_factory_github import (
    AdapterError,
    PatSecret,
    count_commits,
    current_merge_base,
    fetch_remote_refs,
    inspect_diff,
    open_pr,
    prepare_workdir,
    push_branch,
    ref_commit_sha,
    scan_workdir_for_credentials,
    try_merge_ref,
)
from ai_factory_runtime.catalog import ActorEntry
from ai_factory_runtime.routing import RoutingConfig, parse_routing_block

DEFAULT_WORKDIR_ROOT = Path(".factory/dispatcher-state/workdirs")
CONTAINER_WORKDIR = "/work"


class DeliveryError(RuntimeError):
    """A mechanical delivery failure. Always pre-redacted, never semantic."""


class NonDeliveryError(DeliveryError):
    """The agent exited cleanly but delivered no commits/changes."""


@dataclass
class DeliveryContext:
    """Per-job delivery state shared between the dispatcher and the runtime."""

    routing: RoutingConfig
    workdir: Path
    branch: str
    actor_name: str
    actor_email: str
    base_sha: str
    prepare_receipt: dict[str, Any]
    pitch_title: str = "approved pitch"
    # MP-15 correction-cycle fields. ``prompt`` carries the fully rendered
    # agent prompt (builder or correction); ``causation_event`` overrides the
    # completion fact causation (correction completions are caused by the
    # rejecting audit fact); ``pre_agent_head`` anchors the new-commit
    # non-delivery check when continuing an existing delivery branch.
    prompt: str | None = None
    causation_event: dict[str, Any] | None = None
    pre_agent_head: str | None = None
    correction_cycle: int = 0
    # MP-29 diff-base finalization: on correction cycles the deterministic
    # diff policy must be evaluated against the CURRENT merge-base with the
    # target base branch at finalization time, not the stale pre-agent base.
    # This is the local ref (``origin/<base_branch>``) the finalizer
    # re-derives the merge-base from; None keeps initial-delivery semantics.
    diff_base_ref: str | None = None


def branch_for_event(branch_prefix: str, event_id: str) -> str:
    return f"{branch_prefix}/{event_id}"


def prepare_delivery(
    *,
    actor: ActorEntry,
    triggering_event: dict[str, Any],
    job_id: str,
    workdir_root: Path,
    secret: PatSecret,
    correction: dict[str, Any] | None = None,
    operator_guidance: str | None = None,
) -> DeliveryContext:
    """Parse the routing block and clone the credential-free workdir.

    Raises ``RoutingBlockError`` (fail closed, no dispatch) or
    ``AdapterError``. Never guesses missing routing data.

    In correction mode (MP-15) the workdir is checked out on the existing
    delivery branch so the builder continues the same pull request thread;
    the diff base is the merge-base with the pitch's base branch.
    """

    git = actor.git
    if git is None:
        raise DeliveryError("prepare_delivery called for a non-git actor")
    pitch_text = str(triggering_event.get("data", {}).get("pitch_text", ""))
    routing = parse_routing_block(pitch_text)
    workdir = Path(workdir_root) / job_id
    checkout_ref = None
    base_ref = None
    if correction is not None:
        checkout_ref = str(correction["branch"])
        base_ref = f"origin/{routing.base_branch}"
    receipt = prepare_workdir(
        repo=routing.target_repository,
        workdir=workdir,
        actor_name=git.actor_name,
        actor_email=git.actor_email,
        secret=secret,
        checkout_ref=checkout_ref,
        base_ref=base_ref,
    )
    # The containerized agent runtime does not necessarily execute with the
    # host user's uid, and image users are ephemeral. The workdir is a fresh
    # scan-verified ephemeral clone, so widening permissions is safe and is
    # what makes the mounted copy writable for any in-container uid.
    import subprocess as _subprocess

    chmod = _subprocess.run(
        ["chmod", "-R", "a+rwX", str(workdir)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if chmod.returncode != 0:
        shutil.rmtree(workdir, ignore_errors=True)
        raise DeliveryError(f"cannot widen workdir permissions for container access: {chmod.stderr.strip()}")
    if correction is not None:
        branch = str(correction["branch"])
    else:
        branch = branch_for_event(git.branch_prefix, str(triggering_event["id"]))
    context = DeliveryContext(
        routing=routing,
        workdir=workdir,
        branch=branch,
        actor_name=git.actor_name,
        actor_email=git.actor_email,
        base_sha=str(receipt["base_sha"]),
        prepare_receipt=receipt,
        pitch_title=str(triggering_event.get("data", {}).get("title", "approved pitch")),
    )
    context.diff_base_ref = f"origin/{routing.base_branch}" if correction is not None else None
    operator_guidance_raw = (correction or {}).get("operator_guidance")
    if operator_guidance_raw is None:
        operator_guidance_raw = operator_guidance
    operator_guidance = str(operator_guidance_raw) if operator_guidance_raw is not None else None
    if correction is not None:
        if correction.get("feedback_kind") == "merge-conflict":
            # MP-29: integration-stale feedback composes its own correction
            # prompt (integrate the current base branch, resolve coherently);
            # the bounded correction budget accounting is shared with the
            # semantic and CI feedback kinds.
            from ai_factory_runtime.merger import build_merge_conflict_correction_prompt

            context.prompt = build_merge_conflict_correction_prompt(
                pitch_text=pitch_text,
                findings=str(correction["findings"]),
                branch=branch,
                base_branch=routing.base_branch,
                cycle=int(correction["cycle"]),
                operator_guidance=operator_guidance,
            )
        elif correction.get("feedback_kind") == "ci-failure":
            # MP-16/17: mechanical CI failure feedback composes a different
            # correction prompt than semantic audit findings; the bounded
            # correction budget accounting is shared either way.
            from ai_factory_runtime.merger import build_ci_correction_prompt

            context.prompt = build_ci_correction_prompt(
                pitch_text=pitch_text,
                failure_output=str(correction["findings"]),
                cycle=int(correction["cycle"]),
                operator_guidance=operator_guidance,
            )
        else:
            from ai_factory_runtime.audit import build_correction_prompt

            context.prompt = build_correction_prompt(
                pitch_text=pitch_text,
                findings=str(correction["findings"]),
                cycle=int(correction["cycle"]),
                operator_guidance=operator_guidance,
            )
        context.causation_event = correction.get("causation_event")
        context.pre_agent_head = receipt.get("checkout_sha") or None
        context.correction_cycle = int(correction["cycle"])
    else:
        context.prompt = build_prompt(pitch_text=pitch_text, operator_guidance=operator_guidance)
    return context


def delivery_context_checkpoint(context: DeliveryContext) -> dict[str, Any]:
    """Serialize the portable recovery state needed to continue delivery.

    This is job-private checkpoint data, not a domain fact. It contains no
    credential material: the PAT is reloaded host-side on recovery and never
    enters this document.
    """

    return {
        "routing": {
            "target_repository": context.routing.target_repository,
            "base_branch": context.routing.base_branch,
        },
        "workdir": str(context.workdir),
        "branch": context.branch,
        "actor_name": context.actor_name,
        "actor_email": context.actor_email,
        "base_sha": context.base_sha,
        "prepare_receipt": context.prepare_receipt,
        "pitch_title": context.pitch_title,
        "prompt": context.prompt,
        "causation_event": context.causation_event,
        "pre_agent_head": context.pre_agent_head,
        "correction_cycle": context.correction_cycle,
        "diff_base_ref": context.diff_base_ref,
    }


def delivery_context_from_checkpoint(document: dict[str, Any]) -> DeliveryContext:
    """Rebuild a delivery context from its checkpoint, failing closed on absence."""

    routing_doc = document.get("routing")
    if not isinstance(routing_doc, dict):
        raise DeliveryError("delivery checkpoint lacks routing; cannot recover")
    required = ("workdir", "branch", "actor_name", "actor_email", "base_sha", "prepare_receipt")
    missing = [key for key in required if key not in document]
    if missing:
        raise DeliveryError(f"delivery checkpoint lacks required fields {missing}; cannot recover")
    return DeliveryContext(
        routing=RoutingConfig(
            target_repository=str(routing_doc["target_repository"]),
            base_branch=str(routing_doc["base_branch"]),
        ),
        workdir=Path(str(document["workdir"])),
        branch=str(document["branch"]),
        actor_name=str(document["actor_name"]),
        actor_email=str(document["actor_email"]),
        base_sha=str(document["base_sha"]),
        prepare_receipt=dict(document["prepare_receipt"]),
        pitch_title=str(document.get("pitch_title", "approved pitch")),
        prompt=document.get("prompt"),
        causation_event=document.get("causation_event"),
        pre_agent_head=document.get("pre_agent_head"),
        correction_cycle=int(document.get("correction_cycle", 0)),
        diff_base_ref=document.get("diff_base_ref"),
    )


def finalize_delivery(
    context: DeliveryContext,
    *,
    secret: PatSecret,
    checkpoint: Any | None = None,
) -> dict[str, Any]:
    """Verify and deliver agent work mechanically. Pure delivery, no semantics.

    Order: credential re-scan (fail closed, destroys nothing but refuses
    delivery) -> diff-base finalization -> inspect diff (empty delivery is
    non-delivery failure) -> push branch (policy re-evaluated inside the
    adapter) -> open PR. Returns a machine-readable delivery receipt.
    ``checkpoint`` is an optional callback invoked immediately before and
    after externally visible delivery operations so violent death leaves an
    exact uncertainty window.

    MP-29 diff-base finalization: on correction cycles the diff policy base is
    re-derived from the CURRENT merge-base with the target base branch. If the
    builder integrated the base branch into the delivery branch, the
    merge-base has moved forward past the commits that are already upstream,
    so those commits leave the actor diff range and are no longer
    misclassified as actor-authored new work. The actor-introduced diff stays
    fully subject to authorship, denylist, empty-diff, and secret-pattern
    policy. A merge-base that cannot be determined fails closed.
    """

    def mark(stage: str, **fields: Any) -> None:
        if checkpoint is not None:
            checkpoint(stage, **fields)

    mark("delivery-credential-rescan-started")
    hits = scan_workdir_for_credentials(context.workdir, secret)
    if hits:
        raise DeliveryError(
            f"credential scan of the agent workdir after exit found token material in {hits}; "
            "refusing delivery, failing closed"
        )
    mark("delivery-credential-rescan-passed")
    diff_base_sha = str(context.base_sha)
    diff_base_refresh: dict[str, Any] | None = None
    if context.diff_base_ref is not None:
        mark("delivery-diff-base-refresh-started", base_ref=context.diff_base_ref)
        refreshed = current_merge_base(workdir=context.workdir, base_ref=context.diff_base_ref)
        if refreshed is None:
            raise DeliveryError(
                "cannot determine the current merge-base with "
                f"{context.diff_base_ref} for delivery finalization; failing closed rather than "
                "guessing a diff base"
            )
        diff_base_refresh = {
            "base_ref": context.diff_base_ref,
            "pre_agent_base_sha": str(context.base_sha),
            "final_base_sha": refreshed,
        }
        diff_base_sha = refreshed
        mark("delivery-diff-base-refreshed", **diff_base_refresh)
    report = inspect_diff(
        workdir=context.workdir,
        base_sha=diff_base_sha,
        actor_name=context.actor_name,
        actor_email=context.actor_email,
    )
    if context.pre_agent_head is not None:
        # Correction cycle: the branch already carries prior-cycle commits, so
        # non-delivery means no NEW commits since the pre-agent checkout state.
        new_commits = count_commits(
            workdir=context.workdir,
            base_sha=context.pre_agent_head,
        )
        if new_commits == 0:
            raise NonDeliveryError(
                "correction-cycle agent exited without delivering any new commits on the "
                f"continuation branch (pre-agent head {context.pre_agent_head[:12]})"
            )
    elif report["summary"]["commit_count"] == 0 or report["summary"]["file_count"] == 0:
        raise NonDeliveryError(
            "agent exited without delivering any committed changes: "
            f"commit_count={report['summary']['commit_count']} "
            f"file_count={report['summary']['file_count']}"
        )
    mark("delivery-push-started", branch=context.branch)
    push = push_branch(
        workdir=context.workdir,
        branch=context.branch,
        base_sha=diff_base_sha,
        actor_name=context.actor_name,
        actor_email=context.actor_email,
        secret=secret,
    )
    mark("delivery-push-completed", push=push)
    title = f"AI factory build: {context.pitch_title}"
    mark("delivery-open-pr-started", branch=context.branch)
    pr = open_pr(
        repo=context.routing.target_repository,
        branch=context.branch,
        base=context.routing.base_branch,
        title=title,
        body=(
            "Automated build delivered by the AI factory builder actor.\n\n"
            f"- branch: `{context.branch}`\n"
            f"- head commit: `{push['head_sha']}`\n"
        ),
        secret=secret,
    )
    mark("delivery-open-pr-completed", pull_request=pr)
    receipt = {
        "diff_report": report,
        "push": push,
        "pull_request": pr,
        "branch": context.branch,
        "repository": context.routing.target_repository,
        "head_sha": push["head_sha"],
        "credential_rescan": {"token_occurrences": 0, "scanned": True},
        "diff_base_refresh": diff_base_refresh,
    }
    mark("delivery-finalized", delivery=receipt)
    return receipt


def attempt_mechanical_reconciliation(
    *,
    repository: str,
    branch: str,
    base_branch: str,
    workdir_root: Path,
    job_id: str,
    secret: PatSecret,
) -> dict[str, Any]:
    """Attempt a purely mechanical reconciliation of a stale delivery branch.

    When the merger finds a classified merge conflict, the delivery branch's
    base may simply differ from the current base-branch tip because sibling
    chains merged meanwhile — pure branch aging, not a semantic collision.
    This function is the deterministic reconciliation step: no agent
    involvement, no history rewriting (never a rebase, never an amend, never
    a force push). It clones the delivery branch into a fresh ephemeral
    workdir, refreshes the remote refs through the credentialed boundary, and
    when the branch's merge-base with the base branch differs from the
    current base tip it merges ``origin/<base_branch>`` into the branch as an
    ordinary merge commit.

    Outcomes (machine-readable receipt ``outcome`` field):

    - ``reconciled``: the merge applied cleanly; the updated branch is
      pushed through the ordinary policy-checked push path at its new head.
    - ``already-current``: the branch already integrates the current base
      tip; nothing needed pushing.
    - ``conflict``: the mechanical merge stopped on conflicts; the workdir
      is destroyed and the caller routes into the builder correction loop
      unchanged. Nothing is pushed.
    - ``transport-failed``/any exception: no semantic meaning; the caller
      treats it as a transient failure, never as a conflict.

    The function never merges the pull request, never touches the base
    branch, and never mutates any history: the only mutation is ordinary
    forward-only commits on the delivery branch plus a non-forced push.
    """

    workdir = Path(workdir_root) / f"{job_id}-mechanical-reconciliation"
    receipt: dict[str, Any] = {
        "repository": repository,
        "branch": branch,
        "base_branch": base_branch,
    }
    prepare = prepare_workdir(
        repo=repository,
        workdir=workdir,
        actor_name="ai-factory-mechanical-reconciliation",
        actor_email="ai-factory-mechanical-reconciliation@ai-factory.local",
        secret=secret,
        checkout_ref=branch,
    )
    try:
        fetch_remote_refs(workdir=workdir, secret=secret)
        base_ref = f"origin/{base_branch}"
        base_tip = ref_commit_sha(workdir=workdir, ref=base_ref)
        if base_tip is None:
            shutil.rmtree(workdir, ignore_errors=True)
            raise DeliveryError(
                f"the base ref {base_ref!r} does not resolve after fetch; reconciliation impossible, failing closed"
            )
        merge_base = current_merge_base(workdir=workdir, base_ref=base_ref)
        receipt["base_tip_sha"] = base_tip
        receipt["merge_base_sha"] = merge_base
        receipt["stale"] = merge_base != base_tip
        if merge_base == base_tip:
            # The branch already carries the current base tip in its
            # ancestry: no staleness exists that a mechanical merge could
            # repair. Whatever GitHub reported is not branch aging.
            receipt["outcome"] = "already-current"
            receipt["head_sha"] = ref_commit_sha(workdir=workdir, ref="HEAD")
            return receipt
        merge = try_merge_ref(
            workdir=workdir,
            merge_ref=base_ref,
            actor_name="ai-factory-mechanical-reconciliation",
            actor_email="ai-factory-mechanical-reconciliation@ai-factory.local",
            message=(
                f"Merge {base_branch} into {branch}: mechanical branch-aging reconciliation\n\n"
                "Deterministic reconciliation by the ai-factory merger machinery: the "
                "delivery branch base differed from the current base-branch tip and the "
                "integration applied cleanly without conflicts. No agent involvement, no "
                "history rewriting."
            ),
        )
        receipt["merge"] = merge
        if merge["outcome"] == "conflict":
            receipt["outcome"] = "conflict"
            return receipt
        if merge["outcome"] == "already-up-to-date":
            receipt["outcome"] = "already-current"
            receipt["head_sha"] = str(merge["head_sha"])
            return receipt
        # Clean merge: the merge commit itself is factory-authored mechanical
        # integration work. Push it through the dedicated integration push
        # path: the agent-diff authorship policy cannot apply to integration
        # content (it would misclassify already-upstream commits), so the
        # adapter enforces the mechanical invariants that DO apply — exactly
        # one factory-authored merge commit, fast-forward-only over the
        # remote delivery branch tip, denylist intact, never forced.
        hits = scan_workdir_for_credentials(workdir, secret)
        if hits:
            raise DeliveryError(
                f"credential scan of the reconciliation workdir found token material in {hits}; refusing push, failing closed"
            )
        from ai_factory_github.adapter import push_integration_branch

        push = push_integration_branch(
            workdir=workdir,
            branch=branch,
            secret=secret,
        )
        receipt["outcome"] = "reconciled"
        receipt["head_sha"] = str(push["head_sha"])
        receipt["push"] = push
        receipt["prepare_receipt"] = {"credential_scan": prepare.get("credential_scan")}
        return receipt
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def cleanup_delivery(context: DeliveryContext) -> None:
    """Best-effort removal of the ephemeral workdir after terminal handling."""

    shutil.rmtree(context.workdir, ignore_errors=True)


PROMPT_TEMPLATE = """You are the AI factory builder agent. You implement exactly one approved pitch.

# Approved pitch

{pitch_text}

# Working instructions (binding)

- Your working copy of the target repository is at {workdir}. It is already cloned from the target repository and checked out at the base branch state. Work only inside {workdir}.
- Git identity is already configured locally in the repository. Commit your work locally with `git -C {workdir}` commands. Make small, coherent commits.
- You have NO credentials and no network access to the remote git host. Do not attempt to push, fetch, pull, or configure remotes or credential helpers. Delivery is not your job: the factory delivers your committed work mechanically after you finish.
- Do not look for or use any credentials, tokens, or secrets. The credential file mounted for your own agent runtime authentication is outside {workdir} and must never be read, copied, printed, or committed.
- Implement exactly what the pitch requires, nothing more. Respect the pitch's out-of-scope section.
- STOP CONDITION — internal contradiction: if the pitch's requirements contradict each other so that no implementation can satisfy all of them as written, the pitch is impossible as approved. Do NOT implement a reconciliation or reinterpretation of your own — you are not the author of the pitch. Instead use the request_human_help tool with a precise summary naming the contradictory requirements, then finish your turn without implementing.
- Mere ambiguity or underspecification (not contradiction) may be resolved with normal engineering judgment, but every such resolution must be surfaced explicitly in your final message and in your commit messages — never reconcile silently.
- When the implementation is complete and committed locally, finish your turn. If you cannot complete the work, use the request_human_help tool with a precise summary and context, then finish your turn.
"""


def operator_guidance_section(operator_guidance: str | None) -> str:
    """Render the operator-guidance prompt section, or nothing when absent.

    When a human resolution armed the redispatch carrying guidance text, the
    correction/redispatch prompt renders it prominently as operator
    instructions that complement — never replace — the audit findings or
    mechanical failure feedback. Absent or blank guidance produces no section
    at all, so pre-guidance prompts render byte-identically.
    """

    if operator_guidance is None or not str(operator_guidance).strip():
        return ""
    return (
        "# Operator guidance from the human who approved this re-dispatch (binding instructions)\n\n"
        "A human operator reviewed the escalation and approved re-dispatch of this work with the following guidance. "
        "This guidance is binding operator instruction: it complements the pitch and the findings/failure output below — "
        "it never replaces them, and the pitch remains the full specification.\n\n"
        f"{str(operator_guidance).strip()}\n\n"
    )


def build_prompt(*, pitch_text: str, operator_guidance: str | None = None) -> str:
    """Construct the builder prompt: approved pitch text plus working instructions.

    ``operator_guidance`` is only ever set on resolution-armed redispatches of
    a plain (non-correction) dispatch; when present it is prepended as binding
    operator instructions.
    """

    return operator_guidance_section(operator_guidance) + PROMPT_TEMPLATE.format(pitch_text=pitch_text, workdir=CONTAINER_WORKDIR)
