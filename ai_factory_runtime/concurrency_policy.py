"""Declarative per-target-repository active-chain concurrency policy.

The policy is deliberately small deployment data: a JSON object mapping exact
``owner/repository`` target repository names to positive-integer active-chain
limits. Any target repository not explicitly configured defaults to 1 — one
active chain at a time — because parallel chains against the same target
repository age each other's branches into serial merge conflicts.

The operational policy file lives outside the repository (operator-specific
deployment values); the reactor CLI receives its path through
``--concurrency-policy-file`` or ``AI_FACTORY_REACTOR_CONCURRENCY_POLICY_FILE``.
A repository-owned fixture policy lives at
``tests/fixtures/reactor-concurrency-policy.fixture.json`` for offline tests.
Loading is fail-closed: a malformed file raises ``ConcurrencyPolicyError``
before the service may start. A configured path that does not exist is a loud
error; only the *absence of configuration* means the all-defaults policy.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

DEFAULT_REPOSITORY_LIMIT = 1

FIXTURE_POLICY_PATH = (
    Path(__file__).resolve().parent.parent
    / "tests"
    / "fixtures"
    / "reactor-concurrency-policy.fixture.json"
)

_REPOSITORY_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class ConcurrencyPolicyError(ValueError):
    """The concurrency policy data is missing, malformed, or unsafe to use."""


def repository_limit(policy: dict[str, int], target_repository: Any) -> int:
    """The active-chain limit for one target repository; default 1 when unconfigured."""

    if not isinstance(target_repository, str):
        return DEFAULT_REPOSITORY_LIMIT
    return int(policy.get(target_repository, DEFAULT_REPOSITORY_LIMIT))


def validate_policy_document(document: Any, *, origin: str) -> dict[str, int]:
    """Validate a raw decoded policy document, failing closed on any defect."""

    if not isinstance(document, dict):
        raise ConcurrencyPolicyError(f"concurrency policy {origin} is not a JSON object")
    unknown = set(document) - {"schema_version", "repository_limits"}
    if unknown:
        raise ConcurrencyPolicyError(
            f"concurrency policy {origin} carries unknown keys: {', '.join(sorted(unknown))}"
        )
    limits = document.get("repository_limits")
    if not isinstance(limits, dict):
        raise ConcurrencyPolicyError(
            f"concurrency policy {origin} misses required object key 'repository_limits'"
        )
    validated: dict[str, int] = {}
    for repository, raw_limit in limits.items():
        if not isinstance(repository, str) or not _REPOSITORY_NAME_RE.match(repository):
            raise ConcurrencyPolicyError(
                f"concurrency policy {origin} key {repository!r} is not an owner/repository name"
            )
        if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or raw_limit < 1:
            raise ConcurrencyPolicyError(
                f"concurrency policy {origin} limit for {repository!r} must be a positive integer"
            )
        validated[repository] = raw_limit
    return validated


def load_concurrency_policy(path: Path | str | None) -> dict[str, int]:
    """Load the per-repository concurrency policy map.

    ``None`` means unconfigured: the empty map, so every repository uses the
    default limit of 1. A configured path must exist and decode to a valid
    document; anything else fails closed.
    """

    if path is None:
        return {}
    policy_path = Path(path)
    origin = str(policy_path)
    try:
        text = policy_path.read_text(encoding="utf-8")
    except OSError as error:
        raise ConcurrencyPolicyError(
            f"cannot read concurrency policy file {origin}: {error}"
        ) from error
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise ConcurrencyPolicyError(
            f"concurrency policy file {origin} is not valid JSON: {error}"
        ) from error
    return validate_policy_document(document, origin=origin)
