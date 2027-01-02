"""AI factory operator SDK — the reusable core beneath the unified ``factory`` CLI.

One function per operator verb. Every function returns structured data
(plain JSON-compatible dicts) and never prints. Publication verbs construct
and validate events through the canonical ``ai_factory_events`` SDK before
any broker write — there is no unvalidated write path here, exactly as in
the rest of the factory. Read verbs derive truth from the bus (directly or
through the persistent operational projection) and never mutate broker state.

The module is deliberately free of any CLI concerns: argument parsing,
rendering, and error presentation live in ``scripts/factory`` and in the
command registry ``ai_factory_ops.commands``.
"""

from ai_factory_ops.ops import (
    OpsError,
    OpsUsageError,
    OpsConfigurationError,
    OpsBrokerError,
    OpsValidationFailure,
    cancel_work,
    chains_list,
    chain_show,
    declare_merge,
    events_query,
    events_tail,
    factory_status,
    pending_interventions,
    production_status,
    resolve_intervention,
    resolve_work_handle,
    show_intervention,
    stall_report,
    submit_pitch,
)

__all__ = [
    "OpsError",
    "OpsUsageError",
    "OpsConfigurationError",
    "OpsBrokerError",
    "OpsValidationFailure",
    "cancel_work",
    "chains_list",
    "chain_show",
    "declare_merge",
    "events_query",
    "events_tail",
    "factory_status",
    "pending_interventions",
    "production_status",
    "resolve_intervention",
    "resolve_work_handle",
    "show_intervention",
    "stall_report",
    "submit_pitch",
]
