"""Deterministic routing block parsing for git-enabled actor dispatch.

Approved pitch texts for automated work carry a machine-readable routing
block as YAML-style frontmatter at the very start of the pitch text::

    ---
    target_repository: owner/repo
    base_branch: main
    ---

The format is deliberately minimal and parsed deterministically without a
YAML dependency: the document must start with a line that is exactly ``---``,
followed by ``key: value`` lines, followed by a closing line that is exactly
``---``. Required keys: ``target_repository`` and ``base_branch``. Unknown
keys, missing keys, malformed values, duplicate keys, or a missing block are
all hard failures: the dispatch path fails closed and never guesses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

REQUIRED_KEYS = ("target_repository", "base_branch")
ALLOWED_KEYS = frozenset(REQUIRED_KEYS)
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_BRANCH_RE = re.compile(r"^(?!/)(?!.*//)(?!.*\.\.)(?!.*@\{)[A-Za-z0-9._/-]+(?<!/)(?<!\.)(?<!\.lock)$")
_KEY_VALUE_RE = re.compile(r"^([A-Za-z_]+):\s*(\S.*)$")


class RoutingBlockError(ValueError):
    """The pitch text carries no valid routing block; dispatch must fail closed."""


@dataclass(frozen=True)
class RoutingConfig:
    target_repository: str
    base_branch: str


def parse_routing_block(pitch_text: str) -> RoutingConfig:
    """Parse and strictly validate the routing block at the start of ``pitch_text``.

    Raises ``RoutingBlockError`` on any deviation; never returns partial or
    guessed configuration.
    """

    if not isinstance(pitch_text, str) or not pitch_text:
        raise RoutingBlockError("pitch text is empty; no routing block present")
    lines = pitch_text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise RoutingBlockError(
            "pitch text does not start with a routing block fence (---); failing closed"
        )
    entries: dict[str, str] = {}
    closed_at = None
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            closed_at = index
            break
        if not line.strip():
            continue
        match = _KEY_VALUE_RE.match(line)
        if match is None:
            raise RoutingBlockError(f"routing block line {index + 1} is not a 'key: value' pair: {line!r}")
        key, value = match.group(1), match.group(2).strip()
        if key in entries:
            raise RoutingBlockError(f"routing block repeats key {key!r}")
        entries[key] = value
    if closed_at is None:
        raise RoutingBlockError("routing block fence is never closed; failing closed")

    unknown = sorted(set(entries) - ALLOWED_KEYS)
    if unknown:
        raise RoutingBlockError(f"routing block carries unknown keys: {', '.join(unknown)}")
    missing = sorted(set(REQUIRED_KEYS) - set(entries))
    if missing:
        raise RoutingBlockError(f"routing block misses required keys: {', '.join(missing)}")

    repository = entries["target_repository"]
    if repository.startswith("/"):
        # Offline test seam mirroring the MP-11 adapter: local bare repository
        # paths pass through. Production pitches carry owner/repo references.
        if ".." in repository or " " in repository or "//" in repository:
            raise RoutingBlockError(f"target_repository {repository!r} is not a valid local repository path")
    elif _REPO_RE.fullmatch(repository) is None or ".." in repository:
        raise RoutingBlockError(f"target_repository {repository!r} is not a valid owner/repo reference")
    branch = entries["base_branch"]
    if _BRANCH_RE.fullmatch(branch) is None or len(branch) > 200:
        raise RoutingBlockError(f"base_branch {branch!r} is not a valid branch name")
    return RoutingConfig(target_repository=repository, base_branch=branch)
