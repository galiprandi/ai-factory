"""Structured error types for the AI factory event SDK.

Every SDK failure is explicit and machine-readable: validation failures carry
the full list of failure codes and human-readable reasons, publish failures
identify the broker outcome, and configuration failures identify the exact
missing or malformed configuration input.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from ai_factory_events.validation import ValidationIssue


class EventSdkError(Exception):
    """Base class for every structured AI factory event SDK failure."""


class ContractError(EventSdkError):
    """Raised when contract artifacts cannot be loaded or are inconsistent.

    The SDK never falls back silently to embedded or partial contract
    artifacts: a contract loading failure is always a hard error.
    """

    def __init__(self, issues: Sequence[tuple[str, str]]):
        self.issues: tuple[tuple[str, str], ...] = tuple(issues)
        rendered = "; ".join(f"{code}: {message}" for code, message in self.issues)
        super().__init__(f"contract artifact loading failed ({rendered})")


class EventValidationError(EventSdkError):
    """Raised when an event fails contract validation.

    Carries every validation issue as a machine-readable failure code with a
    human-readable reason. Validation failures are never silently dropped:
    publish raises this error before any write to any topic.
    """

    def __init__(self, issues: Sequence[ValidationIssue]):
        self.issues: tuple[ValidationIssue, ...] = tuple(issues)
        summary = "; ".join(f"{issue.code}: {issue.message}" for issue in self.issues)
        super().__init__(
            f"event validation failed with {len(self.issues)} issue(s) ({summary})"
        )

    @property
    def codes(self) -> tuple[str, ...]:
        """Machine-readable failure codes for every validation issue."""
        return tuple(issue.code for issue in self.issues)


class ConfigurationError(EventSdkError):
    """Raised when required explicit broker configuration is missing or malformed."""


class EventPublishError(EventSdkError):
    """Raised when a valid event cannot be published through the broker.

    The SDK reports publish success only after broker acknowledgment; every
    other outcome is this explicit error, never a silent success.
    """
