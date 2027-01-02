"""Command registry for the unified ``factory`` CLI — the single source of truth.

Both the argparse parser and the ``factory discover`` machine-readable
manifest are generated from the ``COMMANDS`` registry below. There is no
hand-maintained copy of the interface anywhere: drift between manifest and
implementation is impossible by construction, and the offline test suite
mechanically re-verifies completeness (every registered command appears in
the manifest with parameters and examples).

Every write verb exposes ``--dry-run``: the event is fully constructed and
contract-validated but never published.
"""

from __future__ import annotations

from typing import Any

# Parameter kinds drive argparse rendering and manifest typing:
#   "string"    — free text
#   "integer"   — positive-int-like number
#   "flag"      — boolean switch (never carries a value)
#   "enum"      — value must be one of `choices`
#   "uuid"      — syntactic UUID (validated inside the SDK with instructions)
#   "path"      — filesystem path
#
# Positional parameters are required by construction.

COMMANDS: list[dict[str, Any]] = [
    {
        "name": "discover",
        "synopsis": (
            "Print the complete machine-readable interface manifest as one JSON document: "
            "every command and subcommand with parameters, types, required/defaults, enum "
            "values, output schema references, and invocation examples. This is the canonical "
            "entry point for an agent learning this CLI in flight."
        ),
        "params": [],
        "write": False,
        "output_schema": "urn:ai-factory:cli:discover-manifest.v1",
        "examples": ["factory discover"],
    },
    {
        "name": "status",
        "synopsis": (
            "Exception-first attention check: answers 'does anything require my attention right "
            "now?' in bounded JSON. Exceptions: pending human interventions, stalled in-flight "
            "chains (lane-aware: queued chains are silent by design, never stalled), stale or "
            "silent actors, active model-probe holds, invalid bus messages. Empty exceptions = "
            "healthy factory = tiny output. Also carries the compact live work board: genuinely "
            "in-flight chains only, concise one-row-per-chain objects small enough for an agent "
            "context — chains whose terminal fact (merge completed, cancellation applied, "
            "not-buildable verdict) exists on the bus are folded out of the live board. "
            "Liveness heartbeats are actor telemetry and never appear as work chains."
        ),
        "params": [
            {
                "name": "--board",
                "kind": "flag",
                "required": False,
                "default": False,
                "description": (
                    "Opt-in verbosity: include per-chain live board rows (correlation id, title, "
                    "lifecycle phase, time-in-phase, lane position). Default output is exceptions-first only."
                ),
            },
            {
                "name": "--include-terminal",
                "kind": "flag",
                "required": False,
                "default": False,
                "description": (
                    "Also expose terminal/historical chains (merged, cancelled, rejected) "
                    "and machinery noise groups under terminal_chains. Default: hidden — the board is live work only."
                ),
            },
            {
                "name": "--full",
                "kind": "flag",
                "required": False,
                "default": False,
                "description": (
                    "Full per-chain detail (event counts, first/last times) in board rows "
                    "instead of the concise default rows. Event payloads stay behind: factory chains show <id>"
                ),
            },
            {
                "name": "--database",
                "kind": "path",
                "required": False,
                "default": ".factory/projections/operational.sqlite",
                "description": "SQLite projection path used for bus catch-up and queries.",
            },
            {
                "name": "--timeout-seconds",
                "kind": "number",
                "required": False,
                "default": 30.0,
                "description": "Finite broker replay timeout in seconds.",
            },
        ],
        "write": False,
        "output_schema": "urn:ai-factory:cli:factory-status.v1",
        "examples": [
            "factory status",
            "factory status --board",
            "factory status --human",
            "factory status --include-terminal",
            "factory status --full",
        ],
    },
    {
        "name": "chains list",
        "synopsis": (
            "List WORK chains known to the bus-derived projection, most recent first. "
            "Liveness heartbeats and other actor telemetry are never chains — see 'actors "
            "health' for those. Default shows live chains only; terminal chains appear only "
            "under --state completed."
        ),
        "params": [
            {
                "name": "--state",
                "kind": "enum",
                "required": False,
                "default": None,
                "choices": ["in-flight", "escalated", "completed", "cancelled", "rejected"],
                "description": "Optional chain-state filter.",
            },
            {
                "name": "--database",
                "kind": "path",
                "required": False,
                "default": ".factory/projections/operational.sqlite",
                "description": "SQLite projection path.",
            },
            {
                "name": "--timeout-seconds",
                "kind": "number",
                "required": False,
                "default": 30.0,
                "description": "Finite broker replay timeout in seconds.",
            },
        ],
        "write": False,
        "output_schema": "urn:ai-factory:cli:chains-list.v1",
        "examples": [
            "factory chains list",
            "factory chains list --state escalated",
        ],
    },
    {
        "name": "chains show",
        "synopsis": (
            "Compact causal timeline of one chain: every fact in the correlation group exactly "
            "once in causal order, trimmed to causally meaningful fields, with the derived "
            "lifecycle phase. Telemetry-only groups are labeled honestly as non-work."
        ),
        "params": [
            {
                "name": "correlation_id",
                "kind": "string",
                "required": True,
                "positional": True,
                "description": "Chain correlation root UUID. Find candidates with: factory chains list",
            },
            {
                "name": "--database",
                "kind": "path",
                "required": False,
                "default": ".factory/projections/operational.sqlite",
                "description": "SQLite projection path.",
            },
            {
                "name": "--timeout-seconds",
                "kind": "number",
                "required": False,
                "default": 30.0,
                "description": "Finite broker replay timeout in seconds.",
            },
        ],
        "write": False,
        "output_schema": "urn:ai-factory:cli:chains-show.v1",
        "examples": ["factory chains show 3fa85f64-5717-4562-b3fc-2c963f66afa6"],
    },
    {
        "name": "actors health",
        "synopsis": (
            "Actor health projected from liveness heartbeat telemetry: component, last-seen, "
            "age in seconds, freshness, busy/idle status, probe-hold evidence. Heartbeats are "
            "actor telemetry and NEVER work chains; stale actors are exceptions in 'status'."
        ),
        "params": [
            {
                "name": "--database",
                "kind": "path",
                "required": False,
                "default": ".factory/projections/operational.sqlite",
                "description": "SQLite projection path.",
            },
            {
                "name": "--timeout-seconds",
                "kind": "number",
                "required": False,
                "default": 30.0,
                "description": "Finite broker replay timeout in seconds.",
            },
        ],
        "write": False,
        "output_schema": "urn:ai-factory:cli:actors-health.v1",
        "examples": ["factory actors health"],
    },
    {
        "name": "pitch submit",
        "synopsis": (
            "Ingest one approved pitch file: the complete UTF-8 file text becomes the "
            "pitch.approved payload pitch_text. Validate-first publication through the event SDK."
        ),
        "params": [
            {
                "name": "file",
                "kind": "path",
                "required": True,
                "positional": True,
                "description": "Path to the approved pitch file.",
            },
            {
                "name": "--title",
                "kind": "string",
                "required": False,
                "default": None,
                "description": "Human-readable pitch title (default: the file name stem).",
            },
            {
                "name": "--actor",
                "kind": "string",
                "required": False,
                "default": None,
                "description": (
                    "Operator identity: bare suffix ('alice'), 'operator.alice', or full URN. "
                    "Default: urn:ai-factory:actor:operator.human"
                ),
            },
            {
                "name": "--dry-run",
                "kind": "flag",
                "required": False,
                "default": False,
                "description": "Construct and contract-validate the event without publishing anything.",
            },
        ],
        "write": True,
        "output_schema": "urn:ai-factory:cli:publication-result.v1",
        "examples": [
            "factory pitch submit pitch.md --title 'My pitch' --dry-run",
            "factory pitch submit pitch.md --title 'My pitch'",
        ],
    },
    {
        "name": "cancel",
        "synopsis": (
            "Truthful operator cancellation: publish work_cancellation.requested keyed by work id "
            "(intake submission event id, chain correlation root id, or reactor registration id). "
            "Idempotent, irreversible, honored at machinery boundaries only — never mid-job."
        ),
        "params": [
            {
                "name": "correlation_id",
                "kind": "string",
                "required": True,
                "positional": True,
                "description": "UUID of the work to cancel. Find it with: factory chains list",
            },
            {
                "name": "--reason",
                "kind": "string",
                "required": True,
                "default": None,
                "description": "Non-empty human-readable cancellation reason.",
            },
            {
                "name": "--actor",
                "kind": "string",
                "required": False,
                "default": None,
                "description": "Operator identity suffix or URN (default: operator.human).",
            },
            {
                "name": "--dry-run",
                "kind": "flag",
                "required": False,
                "default": False,
                "description": "Validate the cancellation event without publishing.",
            },
        ],
        "write": True,
        "output_schema": "urn:ai-factory:cli:publication-result.v1",
        "examples": [
            "factory cancel 3fa85f64-5717-4562-b3fc-2c963f66afa6 --reason 'superseded' --dry-run",
            "factory cancel 3fa85f64-5717-4562-b3fc-2c963f66afa6 --reason 'superseded by a sharper pitch'",
        ],
    },
    {
        "name": "resolve",
        "synopsis": (
            "Resolve one open human intervention: publish human_intervention.resolved caused by "
            "the original request. Discover what a specific intervention expects — including the "
            "verbatim valid --option values — in flight with: factory resolve --show <id>"
        ),
        "params": [
            {
                "name": "intervention_id",
                "kind": "string",
                "required": True,
                "positional": True,
                "description": (
                    "UUID of the human_intervention.requested event. Find pending ones with: factory status"
                ),
            },
            {
                "name": "--resolution",
                "kind": "string",
                "required": False,
                "default": None,
                "description": "Non-empty resolution statement. Required unless --show is used.",
            },
            {
                "name": "--option",
                "kind": "string",
                "required": False,
                "default": None,
                "description": (
                    "Chosen option from the original request, verbatim. Discover valid values with: "
                    "factory resolve --show <intervention-id>"
                ),
            },
            {
                "name": "--guidance",
                "kind": "string",
                "required": False,
                "default": None,
                "description": "Optional operator guidance text carried as a CloudEvents extension attribute.",
            },
            {
                "name": "--show",
                "kind": "flag",
                "required": False,
                "default": False,
                "description": (
                    "Live enum discovery: describe the intervention (context, valid options, whether "
                    "already resolved) instead of resolving it. No write is performed."
                ),
            },
            {
                "name": "--actor",
                "kind": "string",
                "required": False,
                "default": None,
                "description": "Operator identity suffix or URN (default: operator.human).",
            },
            {
                "name": "--database",
                "kind": "path",
                "required": False,
                "default": ".factory/projections/operational.sqlite",
                "description": "SQLite projection path.",
            },
            {
                "name": "--timeout-seconds",
                "kind": "number",
                "required": False,
                "default": 30.0,
                "description": "Finite broker replay timeout in seconds.",
            },
            {
                "name": "--dry-run",
                "kind": "flag",
                "required": False,
                "default": False,
                "description": "Validate the resolution event without publishing.",
            },
        ],
        "write": True,
        "output_schema": "urn:ai-factory:cli:publication-result.v1",
        "examples": [
            "factory resolve 3fa85f64-5717-4562-b3fc-2c963f66afa6 --show",
            "factory resolve 3fa85f64-5717-4562-b3fc-2c963f66afa6 --resolution 'restarted dispatcher' --option 'restart the dispatcher process' --dry-run",
            "factory resolve 3fa85f64-5717-4562-b3fc-2c963f66afa6 --resolution 'investigated: broker was down' --guidance 'no further action needed'",
        ],
    },
    {
        "name": "merge declare",
        "synopsis": (
            "Declare a merge fact for a merge performed outside the machinery: publish "
            "merge.completed v2 recording the pull request and validated head commit."
        ),
        "params": [
            {
                "name": "--pr",
                "kind": "integer",
                "required": True,
                "default": None,
                "description": "Pull request number (positive integer).",
            },
            {
                "name": "--commit",
                "kind": "string",
                "required": True,
                "default": None,
                "description": "The validated head commit SHA that was merged.",
            },
            {
                "name": "--repository",
                "kind": "string",
                "required": False,
                "default": "galiprandi/ai-factory",
                "description": "Target repository slug owner/name.",
            },
            {
                "name": "--summary",
                "kind": "string",
                "required": False,
                "default": None,
                "description": "Human-readable merge summary (default: generated from the PR number).",
            },
            {
                "name": "--merge-commit",
                "kind": "string",
                "required": False,
                "default": None,
                "description": "Resulting commit on the base branch, when known.",
            },
            {
                "name": "--branch",
                "kind": "string",
                "required": False,
                "default": None,
                "description": "The merged delivery branch, when relevant.",
            },
            {
                "name": "--actor",
                "kind": "string",
                "required": False,
                "default": None,
                "description": "Operator identity suffix or URN (default: operator.human).",
            },
            {
                "name": "--dry-run",
                "kind": "flag",
                "required": False,
                "default": False,
                "description": "Validate the merge fact without publishing.",
            },
        ],
        "write": True,
        "output_schema": "urn:ai-factory:cli:publication-result.v1",
        "examples": [
            "factory merge declare --pr 27 --commit 0123456789abcdef0123456789abcdef01234567 --dry-run",
            "factory merge declare --pr 27 --commit 0123456789abcdef0123456789abcdef01234567 --merge-commit aaaaaaaa00000000aaaaaaaa00000000aaaaaaaa",
        ],
    },
    {
        "name": "events tail",
        "synopsis": "Finite read-only inspection of the most recent bus facts in an approved factory topic.",
        "params": [
            {
                "name": "--count",
                "kind": "integer",
                "required": False,
                "default": 10,
                "description": "Number of most recent facts to return.",
            },
            {
                "name": "--topic",
                "kind": "enum",
                "required": False,
                "default": "ai-factory.events.v1",
                "choices": ["ai-factory.events.v1", "ai-factory.smoke.v1", "ai-factory.deadletter.v1"],
                "description": "Approved factory topic to inspect.",
            },
            {
                "name": "--timeout-seconds",
                "kind": "number",
                "required": False,
                "default": 10.0,
                "description": "Finite broker replay timeout in seconds.",
            },
        ],
        "write": False,
        "output_schema": "urn:ai-factory:cli:events-read.v1",
        "examples": [
            "factory events tail",
            "factory events tail --count 25 --topic ai-factory.events.v1",
        ],
    },
    {
        "name": "events query",
        "synopsis": "Full read-only replay of one approved topic with optional type/correlation filters.",
        "params": [
            {
                "name": "--topic",
                "kind": "enum",
                "required": False,
                "default": "ai-factory.events.v1",
                "choices": ["ai-factory.events.v1", "ai-factory.smoke.v1"],
                "description": "Approved factory topic to replay.",
            },
            {
                "name": "--type",
                "kind": "string",
                "required": False,
                "default": None,
                "description": "Exact event type filter, e.g. ai_factory.merge.completed.v2",
            },
            {
                "name": "--correlation-id",
                "kind": "string",
                "required": False,
                "default": None,
                "description": "Correlation id filter.",
            },
            {
                "name": "--timeout-seconds",
                "kind": "number",
                "required": False,
                "default": 10.0,
                "description": "Finite broker replay timeout in seconds.",
            },
        ],
        "write": False,
        "output_schema": "urn:ai-factory:cli:events-read.v1",
        "examples": [
            "factory events query --type ai_factory.human_intervention.requested.v1",
            "factory events query --correlation-id 3fa85f64-5717-4562-b3fc-2c963f66afa6",
        ],
    },
]


def command_index() -> dict[str, dict[str, Any]]:
    return {command["name"]: command for command in COMMANDS}
