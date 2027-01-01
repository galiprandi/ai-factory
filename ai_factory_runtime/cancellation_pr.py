"""Cancellation delivery-PR cleanup: integration truthfulness.

When a work chain is operator-cancelled after its builder already pushed a
branch and opened a pull request, the open PR is integration surface that
lies about work the factory no longer intends to land. This module is the
machinery that closes — or, when closing is impossible, comments — exactly
the delivery pull request causally linked to the cancelled chain, and folds
the truthful outcome into the ``work_cancellation.applied`` v2 fact.

Integrity boundaries (binding no-gos):

- cancellation boundaries and semantics are untouched: this module is only
  invoked when the machinery already records the terminal applied fact;
- only the delivery PR carried by the cancelled chain's own
  ``implementation.completed`` facts is ever acted upon — never another
  chain's PR and never human-authored work;
- the adapter write is limited to PR close/comment: no force-pushes, no
  branch deletion;
- the cleanup is best-effort and reversible by reopening. Failures are
  degraded truthfully (``commented`` when closing is impossible; the
  terminal applied fact is recorded regardless) and never re-raise into the
  cancellation path.

Idempotence under replay: the applied-fact publication is already
bus-deduped per cancellation; each adapter operation is naturally idempotent
(closing a closed PR is a no-op state write). Exactly one close-or-comment
action is attempted per applied-fact creation.
"""

from __future__ import annotations

from typing import Any, Iterable


def canonical_uuid(value: Any) -> str | None:
    """Semantic UUID normalization, mirroring the cancellation projection."""

    import uuid

    if not isinstance(value, str):
        return None
    try:
        return str(uuid.UUID(value))
    except (ValueError, AttributeError, TypeError):
        return None


def chain_cancellation_witness(
    cancellation: dict[str, Any], documents: Iterable[Any]
) -> bool:
    """True when any bus document is answerable to this cancellation.

    Cancellation covers a chain when the cancelled work identifier is the
    correlation root or the causal ancestor of chain facts. This helper
    answers the narrow question of whether the cancellation's target work id
    matches the correlation identity of bus documents — used to scope the
    delivery-PR search to the cancelled chain only.
    """

    work_id = canonical_uuid(cancellation.get("data", {}).get("work_id") if isinstance(cancellation.get("data"), dict) else None)
    if work_id is None:
        return False
    for item in documents:
        document = getattr(item, "document", item)
        if not isinstance(document, dict):
            continue
        if canonical_uuid(document.get("correlationid")) == work_id:
            return True
        if canonical_uuid(document.get("id")) == work_id:
            return True
    return False


def find_chain_delivery_prs(
    documents: Iterable[Any],
    *,
    implementation_completed_types: frozenset[str] | set[str],
) -> list[dict[str, Any]]:
    """Delivery pull requests recorded by implementation.completed facts.

    Returns one entry per completed delivery carrying repository and branch
    data, in bus order. The completion fact is the causal witness binding the
    PR to its chain: only completions inside the cancelled chain's causal
    cone are ever passed to the cleanup action, which is why acting on them
    can never touch another chain's or a human's pull request.
    """

    deliveries: list[dict[str, Any]] = []
    for item in documents:
        document = getattr(item, "document", item)
        if not isinstance(document, dict):
            continue
        if document.get("type") not in implementation_completed_types:
            continue
        data = document.get("data")
        if not isinstance(data, dict):
            continue
        repository = data.get("repository")
        branch = data.get("branch")
        if isinstance(repository, str) and repository and isinstance(branch, str) and branch:
            deliveries.append(
                {
                    "repository": repository,
                    "branch": branch,
                    "completion_event_id": document.get("id"),
                }
            )
    return deliveries


def cleanup_chain_delivery_pr(
    cancellation: dict[str, Any],
    chain_documents: Iterable[Any],
    *,
    secret: Any,
    implementation_completed_types: frozenset[str] | set[str],
    find_open_pr_fn: Any,
    close_pr_fn: Any,
    comment_on_pr_fn: Any,
) -> dict[str, Any]:
    """Close or comment the cancelled chain's delivery PR exactly once.

    ``chain_documents`` must already be scoped to the cancelled chain's
    causal cone by the caller — this function never decides chain
    membership, it only acts on the delivery witnesses it is given. Returns
    the truthful ``pull_request`` payload member for the applied v2 fact:

    - ``none-existed`` when the chain never produced a delivery PR;
    - ``closed`` when the open delivery PR was closed through the adapter;
    - ``commented`` when closing was impossible (adapter refusal, or the PR
      was already closed/merged by other means) and the explanatory comment
      carried the cancellation reference instead.

    Adapter failures degrade to the commented fallback, and a failure of the
    fallback itself degrades to an honest ``failed`` record — the terminal
    applied fact must never be suppressed by integration-cleanup friction,
    and it must never lie about an action that did not happen.
    """

    work_id = str(cancellation.get("data", {}).get("work_id", ""))
    cancellation_id = str(cancellation.get("id", ""))
    reference = f"cancellation fact {cancellation_id} (work {work_id})"

    deliveries = find_chain_delivery_prs(
        chain_documents, implementation_completed_types=implementation_completed_types
    )
    if not deliveries:
        return {
            "action": "none-existed",
            "detail": (
                f"No delivery pull request existed for the cancelled chain; "
                f"nothing to clean up for {reference}."
            ),
        }

    delivery = deliveries[-1]
    repository = delivery["repository"]
    branch = delivery["branch"]

    base = {
        "repository": repository,
        "branch": branch,
    }

    open_pr = find_open_pr_fn(repo=repository, branch=branch, secret=secret)
    if not open_pr:
        return {
            **base,
            "action": "none-existed",
            "detail": (
                f"The cancelled chain's delivery branch {branch} in {repository} has no open "
                f"pull request (already closed or merged by other means); no cleanup action "
                f"was needed for {reference}."
            ),
        }

    pr_number = int(open_pr["number"])
    pr_url = open_pr.get("url")
    identified = {**base, "pr_number": pr_number}
    if isinstance(pr_url, str) and pr_url:
        identified["pr_url"] = pr_url

    comment_body = (
        f"This pull request was the delivery surface of work the factory has cancelled. "
        f"Operator {reference} withdrew the chain; the factory no longer intends to land "
        f"this work and this thread is being wound down truthfully."
    )

    try:
        close_pr_fn(repo=repository, pr_number=pr_number, secret=secret)
        return {
            **identified,
            "action": "closed",
            "detail": (
                f"The chain's delivery pull request #{pr_number} was closed through the "
                f"credentialed adapter because of {reference}."
            ),
        }
    except Exception as close_error:
        # Closing is impossible (adapter refusal, permission failure, race
        # with external state): degrade to the explanatory comment. The
        # close error text is recorded pre-redacted by the adapter itself.
        try:
            comment_on_pr_fn(
                repo=repository, pr_number=pr_number, body=comment_body, secret=secret
            )
        except Exception as comment_error:
            return {
                **identified,
                "action": "failed",
                "detail": (
                    f"The chain's delivery pull request #{pr_number} exists, but neither closing it "
                    f"({type(close_error).__name__}) nor commenting the cancellation reference "
                    f"({type(comment_error).__name__}) succeeded for {reference}; the operator must "
                    f"wind down the thread by hand."
                ),
            }
        return {
            **identified,
            "action": "commented",
            "detail": (
                f"Closing the chain's delivery pull request #{pr_number} was impossible "
                f"({type(close_error).__name__}); an explanatory comment referencing the "
                f"cancellation was posted instead for {reference}."
            ),
        }
