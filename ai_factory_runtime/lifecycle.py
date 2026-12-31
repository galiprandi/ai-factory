"""Declarative lifecycle registry for the dispatcher.

Architecture: actor lifecycles were historically hardcoded as boolean
markers on catalog entries (``git``/``audit``/``merger``/``gatekeeper``)
dispatched through an if/elif chain inside ``Dispatcher._run_job_lifecycle``.
This module introduces the registry the catalog now names declaratively:
``LIFECYCLE_HANDLERS`` maps lifecycle names to handler callables sharing one
common interface::

    handler(dispatcher, actor, triggering_event, *, attempt, record=None)
        -> tuple[JobResult, dict | None]

Dispatch resolution is registry-first: an actor entry whose catalog data
carries ``lifecycle: "<name>"`` resolves through the registry and never
touches the legacy if-chain. Entries without a lifecycle name fall back to
the legacy boolean markers with unchanged semantics — full backward
compatibility, no behavior change in any lifecycle path.

Handler implementations are bound lazily: the registry values are loader
thunks resolving against the live ``ai_factory_runtime.dispatcher`` module
at call time. The lifecycles still execute as ``Dispatcher`` methods while
being extracted one at a time; lazy binding keeps the heavy import graph of
the dispatcher out of this module and makes the resolution seam explicit and
test-visible. Unknown lifecycle names fail closed before any container runs.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Protocol

from ai_factory_runtime.catalog import ActorEntry

if TYPE_CHECKING:
    from ai_factory_runtime.runtime import JobResult


class LifecycleHandler(Protocol):
    """Common interface every lifecycle handler implements.

    Returns the job result plus the lifecycle receipt: a free-form dict the
    post-completion choreography inspects (merger outcome, gatekeeper
    verdict wiring) or ``None`` when the lifecycle produces no receipt.
    """

    def __call__(
        self,
        dispatcher: Any,
        actor: ActorEntry,
        triggering_event: dict[str, Any],
        *,
        attempt: int,
        record: dict[str, Any] | None = None,
    ) -> tuple["JobResult", dict[str, Any] | None]: ...


def _extracted(module_name: str, func_name: str, *, accepts_record: bool) -> LifecycleHandler:
    """Bind one extracted lifecycle module function into the registry lazily.

    The function is imported at first call time, never at registry definition
    time, keeping this module free of the dispatcher's heavy import graph and
    free of any load-time circularity: lifecycle_<name> modules resolve their
    globals through the dispatcher namespace at call time.
    """

    def handler(
        dispatcher: Any,
        actor: ActorEntry,
        triggering_event: dict[str, Any],
        *,
        attempt: int,
        record: dict[str, Any] | None = None,
    ) -> tuple["JobResult", dict[str, Any] | None]:
        import importlib

        function = getattr(importlib.import_module(module_name), func_name)
        if accepts_record:
            return function(dispatcher, actor, triggering_event, attempt=attempt, record=record)
        return function(dispatcher, actor, triggering_event, attempt=attempt)

    return handler


LIFECYCLE_HANDLERS: dict[str, LifecycleHandler] = {
    "merger": _extracted("ai_factory_runtime.lifecycle_merger", "run_merger_lifecycle", accepts_record=True),
    "audit": _extracted("ai_factory_runtime.lifecycle_audit", "run_audit_lifecycle", accepts_record=False),
    "gatekeeper": _extracted("ai_factory_runtime.lifecycle_gatekeeper", "run_gatekeeper_lifecycle", accepts_record=False),
    "builder": _extracted("ai_factory_runtime.lifecycle_builder", "run_builder_lifecycle", accepts_record=True),
}

#: Lifecycle name resolved for each legacy boolean marker, in the exact
#: precedence order the historical if/elif chain applied.
LEGACY_MARKER_LIFECYCLES: tuple[tuple[str, str], ...] = (
    ("merger", "merger"),
    ("audit", "audit"),
    ("gatekeeper", "gatekeeper"),
    ("git", "builder"),
)


def lifecycle_name_for(actor: ActorEntry) -> str | None:
    """Resolve the lifecycle name for one catalog entry.

    Registry-first: an explicit ``lifecycle`` catalog field wins. Entries
    without it fall back to the legacy boolean markers in the historical
    precedence order (merger, audit, gatekeeper, git). ``None`` means the
    actor runs plain through the bare runtime with no lifecycle wrapper.
    """

    if actor.lifecycle is not None:
        return actor.lifecycle
    for marker, name in LEGACY_MARKER_LIFECYCLES:
        if getattr(actor, marker) is not None:
            return name
    return None


def handler_for(actor: ActorEntry) -> LifecycleHandler | None:
    """Resolve the registered handler for one catalog entry, failing closed.

    Returns ``None`` for plain actors without any lifecycle. Raises
    ``KeyError`` for a lifecycle name absent from the registry: an unknown
    lifecycle is corrupt declarative data and must never silently degrade
    into a plain run.
    """

    name = lifecycle_name_for(actor)
    if name is None:
        return None
    return LIFECYCLE_HANDLERS[name]
