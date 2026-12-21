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
    inspect_diff,
    open_pr,
    prepare_workdir,
    push_branch,
    scan_workdir_for_credentials,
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


def branch_for_event(branch_prefix: str, event_id: str) -> str:
    return f"{branch_prefix}/{event_id}"


def prepare_delivery(
    *,
    actor: ActorEntry,
    triggering_event: dict[str, Any],
    job_id: str,
    workdir_root: Path,
    secret: PatSecret,
) -> DeliveryContext:
    """Parse the routing block and clone the credential-free workdir.

    Raises ``RoutingBlockError`` (fail closed, no dispatch) or
    ``AdapterError``. Never guesses missing routing data.
    """

    git = actor.git
    if git is None:
        raise DeliveryError("prepare_delivery called for a non-git actor")
    pitch_text = str(triggering_event.get("data", {}).get("pitch_text", ""))
    routing = parse_routing_block(pitch_text)
    workdir = Path(workdir_root) / job_id
    receipt = prepare_workdir(
        repo=routing.target_repository,
        workdir=workdir,
        actor_name=git.actor_name,
        actor_email=git.actor_email,
        secret=secret,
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
    return DeliveryContext(
        routing=routing,
        workdir=workdir,
        branch=branch_for_event(git.branch_prefix, str(triggering_event["id"])),
        actor_name=git.actor_name,
        actor_email=git.actor_email,
        base_sha=str(receipt["base_sha"]),
        prepare_receipt=receipt,
        pitch_title=str(triggering_event.get("data", {}).get("title", "approved pitch")),
    )


def finalize_delivery(context: DeliveryContext, *, secret: PatSecret) -> dict[str, Any]:
    """Verify and deliver agent work mechanically. Pure delivery, no semantics.

    Order: credential re-scan (fail closed, destroys nothing but refuses
    delivery) -> inspect diff (empty delivery is non-delivery failure) ->
    push branch (policy re-evaluated inside the adapter) -> open PR.
    Returns a machine-readable delivery receipt.
    """

    hits = scan_workdir_for_credentials(context.workdir, secret)
    if hits:
        raise DeliveryError(
            f"credential scan of the agent workdir after exit found token material in {hits}; "
            "refusing delivery, failing closed"
        )
    report = inspect_diff(
        workdir=context.workdir,
        base_sha=context.base_sha,
        actor_name=context.actor_name,
        actor_email=context.actor_email,
    )
    if report["summary"]["commit_count"] == 0 or report["summary"]["file_count"] == 0:
        raise NonDeliveryError(
            "agent exited without delivering any committed changes: "
            f"commit_count={report['summary']['commit_count']} "
            f"file_count={report['summary']['file_count']}"
        )
    push = push_branch(
        workdir=context.workdir,
        branch=context.branch,
        base_sha=context.base_sha,
        actor_name=context.actor_name,
        actor_email=context.actor_email,
        secret=secret,
    )
    title = f"AI factory build: {context.pitch_title}"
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
    return {
        "diff_report": report,
        "push": push,
        "pull_request": pr,
        "branch": context.branch,
        "repository": context.routing.target_repository,
        "head_sha": push["head_sha"],
        "credential_rescan": {"token_occurrences": 0, "scanned": True},
    }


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
- When the implementation is complete and committed locally, finish your turn. If you cannot complete the work, use the request_human_help tool with a precise summary and context, then finish your turn.
"""


def build_prompt(*, pitch_text: str) -> str:
    """Construct the builder prompt: approved pitch text plus working instructions."""

    return PROMPT_TEMPLATE.format(pitch_text=pitch_text, workdir=CONTAINER_WORKDIR)
