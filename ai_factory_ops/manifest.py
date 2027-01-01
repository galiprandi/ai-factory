"""Machine-readable manifest generation for the ``factory`` CLI.

The manifest is generated from the same ``COMMANDS`` registry that implements
the argparse parser — never a hand-maintained copy. ``factory discover``
prints exactly the document produced here.
"""

from __future__ import annotations

from typing import Any

from ai_factory_ops.commands import COMMANDS

MANIFEST_SCHEMA_VERSION = 1
ENVELOPE_SCHEMA_VERSION = 1


def build_manifest() -> dict[str, Any]:
    """Return the complete self-discovery manifest as a JSON-compatible dict."""

    commands = []
    for command in COMMANDS:
        params = []
        for param in command["params"]:
            entry: dict[str, Any] = {
                "name": param["name"],
                "type": param["kind"],
                "required": bool(param.get("required", False)),
                "positional": bool(param.get("positional", False)),
                "default": param.get("default"),
                "description": param.get("description", ""),
            }
            if param.get("choices") is not None:
                entry["enum"] = list(param["choices"])
            params.append(entry)
        commands.append(
            {
                "name": command["name"],
                "invocation": f"factory {command['name']}",
                "synopsis": command["synopsis"],
                "write": bool(command.get("write", False)),
                "parameters": params,
                "output_schema": command["output_schema"],
                "examples": list(command["examples"]),
            }
        )
    return {
        "manifest_schema_version": MANIFEST_SCHEMA_VERSION,
        "envelope_schema_version": ENVELOPE_SCHEMA_VERSION,
        "cli": "factory",
        "purpose": (
            "Unified operator CLI over the ai_factory_ops SDK. JSON output is the canonical "
            "contract; every write verb supports --dry-run for validation without publication; "
            "misuse errors always print corrective usage and point back to this manifest."
        ),
        "envelope": {
            "description": (
                "Every command prints exactly one JSON document with keys: "
                "schema_version (int), command (str), status ('ok' or 'error'), data (object, "
                "command-specific, see output_schema), error (object or null)."
            ),
            "schema_version": ENVELOPE_SCHEMA_VERSION,
        },
        "global_options": [
            {
                "name": "--human",
                "type": "flag",
                "description": "Render a human-friendly summary after the JSON document instead of JSON only.",
            }
        ],
        "environment": [
            {
                "name": "AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS",
                "description": "Required for any command that touches the bus. host:port list; no default exists.",
            }
        ],
        "commands": commands,
    }
