"""Runtime loading of the AI factory event contract artifacts.

The SDK loads the base envelope schema, the event-type registry, and the
versioned payload schemas directly from the canonical `contracts/events/`
directory at runtime. No schema copies are embedded in or duplicated by the
SDK: `contracts/events/` remains the single source of truth.

The contract root is configurable through ``Contract.load(root)`` and defaults
to the repository copy, located relative to this SDK package.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from ai_factory_events.errors import ContractError

DRAFT_2020_12 = "https://json-schema.org/draft/2020-12/schema"

_ENVELOPE_SCHEMA_RELATIVE = Path("schemas") / "base-envelope.v1.schema.json"
_REGISTRY_RELATIVE = Path("registry") / "event-types.v1.json"

# Validation patterns are compiled out of the base envelope schema itself so
# the machine-readable schema stays the single source of truth for them.
_PATTERN_PROPERTIES = ("type", "dataschema", "id", "source", "actor")

_default_contract_cache: dict[Path, Contract] = {}


def default_contract_root() -> Path:
    """Default contract root: the repository copy of `contracts/events/`.

    This resolution assumes the SDK package lives at the repository root,
    which is the supported repository layout. Any other deployment must pass
    an explicit contract root to ``Contract.load``.
    """
    return Path(__file__).resolve().parent.parent / "contracts" / "events"


def _load_json_object(path: Path, issues: list[tuple[str, str]]) -> dict[str, Any] | None:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        issues.append(("artifact-missing", f"missing contract artifact file: {path}"))
        return None
    except OSError as exc:
        issues.append(("artifact-unreadable", f"cannot read contract artifact {path}: {exc}"))
        return None
    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        issues.append(
            (
                "artifact-json-malformed",
                f"{path} is not valid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}",
            )
        )
        return None
    if not isinstance(document, dict):
        issues.append(("artifact-json-malformed", f"{path} must contain a JSON object"))
        return None
    return document


def _compile_schema_pattern(
    schema: dict[str, Any], property_name: str, issues: list[tuple[str, str]]
) -> re.Pattern[str] | None:
    try:
        pattern = schema["properties"][property_name]["pattern"]
    except (KeyError, TypeError):
        issues.append(
            (
                "envelope-schema-incomplete",
                f"base envelope schema does not define a pattern for {property_name}",
            )
        )
        return None
    try:
        return re.compile(pattern)
    except re.error as exc:
        issues.append(
            (
                "envelope-schema-incomplete",
                f"base envelope schema pattern for {property_name} is not valid Python regex syntax: {exc}",
            )
        )
        return None


def derived_dataschema(event_type: str) -> str:
    """Derive the exact dataschema URN for a valid factory event type."""
    semantic_and_version = event_type.removeprefix("ai_factory.")
    domain, fact, version = semantic_and_version.split(".")
    return f"urn:ai-factory:schema:{domain}.{fact}.{version}"


@dataclass(frozen=True)
class RegistryEntry:
    """One loaded event-type registry entry with its compiled payload validator."""

    event_type: str
    dataschema: str
    payload_schema_file: str
    payload_schema: dict[str, Any]
    payload_validator: Draft202012Validator


@dataclass(frozen=True)
class Contract:
    """Loaded contract artifacts used by validation.

    Instances are immutable after loading. Use ``Contract.load()`` to load
    from a specific contract root, or rely on the cached default contract
    used implicitly by ``validate_event`` and ``EventPublisher``.
    """

    root: Path
    envelope_schema: dict[str, Any]
    envelope_validator: Draft202012Validator
    type_pattern: re.Pattern[str]
    dataschema_pattern: re.Pattern[str]
    uuid_pattern: re.Pattern[str]
    source_pattern: re.Pattern[str]
    actor_pattern: re.Pattern[str]
    registry_entries: dict[str, RegistryEntry]

    @classmethod
    def load(cls, root: str | Path | None = None, *, use_cache: bool = True) -> Contract:
        """Load contract artifacts from `root`, defaulting to the repository copy.

        Raises ``ContractError`` with machine-readable issue codes when any
        artifact is missing, malformed, or internally inconsistent. The
        default contract is cached per resolved path because artifacts are
        immutable versioned contract files within a process lifetime.
        """
        if root is None:
            root = default_contract_root()
        root_path = Path(root).resolve()
        if use_cache and root_path in _default_contract_cache:
            return _default_contract_cache[root_path]
        contract = cls._load_uncached(root_path)
        if use_cache:
            _default_contract_cache[root_path] = contract
        return contract

    @classmethod
    def _load_uncached(cls, root_path: Path) -> Contract:
        issues: list[tuple[str, str]] = []

        envelope_path = root_path / _ENVELOPE_SCHEMA_RELATIVE
        envelope_schema = _load_json_object(envelope_path, issues)
        if envelope_schema is None:
            raise ContractError(issues)

        if envelope_schema.get("$schema") != DRAFT_2020_12:
            issues.append(
                (
                    "envelope-schema-invalid",
                    f"{envelope_path} does not declare JSON Schema Draft 2020-12",
                )
            )
        try:
            Draft202012Validator.check_schema(envelope_schema)
        except SchemaError as exc:
            issues.append(
                (
                    "envelope-schema-invalid",
                    f"{envelope_path} is not a valid schema: {exc.message}",
                )
            )

        patterns: dict[str, re.Pattern[str] | None] = {
            name: _compile_schema_pattern(envelope_schema, name, issues)
            for name in _PATTERN_PROPERTIES
        }
        if issues:
            raise ContractError(issues)
        assert all(pattern is not None for pattern in patterns.values())

        registry_path = root_path / _REGISTRY_RELATIVE
        registry = _load_json_object(registry_path, issues)
        if registry is None:
            raise ContractError(issues)
        if not isinstance(registry.get("entries"), list):
            issues.append(("registry-invalid", f"{registry_path} must contain an entries array"))
            raise ContractError(issues)
        if not registry["entries"]:
            issues.append(("registry-empty", "the event-type registry contains no entries"))

        entries: dict[str, RegistryEntry] = {}
        for index, entry in enumerate(registry["entries"]):
            parsed = cls._load_registry_entry(
                entry,
                index,
                root_path,
                patterns["type"],
                patterns["dataschema"],
                issues,
            )
            if parsed is None:
                continue
            if parsed.event_type in entries:
                issues.append(
                    ("registry-duplicate", f"duplicate registry event type {parsed.event_type}")
                )
                continue
            entries[parsed.event_type] = parsed

        if issues:
            raise ContractError(issues)

        return cls(
            root=root_path,
            envelope_schema=envelope_schema,
            envelope_validator=Draft202012Validator(envelope_schema),
            type_pattern=patterns["type"],
            dataschema_pattern=patterns["dataschema"],
            uuid_pattern=patterns["id"],
            source_pattern=patterns["source"],
            actor_pattern=patterns["actor"],
            registry_entries=entries,
        )

    @classmethod
    def _load_registry_entry(
        cls,
        entry: Any,
        index: int,
        root_path: Path,
        type_pattern: re.Pattern[str],
        dataschema_pattern: re.Pattern[str],
        issues: list[tuple[str, str]],
    ) -> RegistryEntry | None:
        label = f"registry entry {index}"
        if not isinstance(entry, dict):
            issues.append(("registry-entry-incomplete", f"{label} must be an object"))
            return None
        missing = [
            field
            for field in ("type", "dataschema", "payload_schema_file")
            if field not in entry
        ]
        if missing:
            issues.append(
                ("registry-entry-incomplete", f"{label} misses fields: {', '.join(missing)}")
            )
            return None

        event_type = entry["type"]
        dataschema = entry["dataschema"]
        payload_schema_file = entry["payload_schema_file"]

        if not isinstance(event_type, str) or type_pattern.fullmatch(event_type) is None:
            issues.append(
                ("registry-entry-incomplete", f"{label} has malformed event type {event_type!r}")
            )
            return None
        if not isinstance(dataschema, str) or dataschema_pattern.fullmatch(dataschema) is None:
            issues.append(
                ("registry-entry-incomplete", f"{label} has malformed dataschema {dataschema!r}")
            )
            return None
        if dataschema != derived_dataschema(event_type):
            issues.append(
                (
                    "registry-type-dataschema-inconsistent",
                    f"{label} maps {event_type} to {dataschema}, but exact derivation requires {derived_dataschema(event_type)}",
                )
            )
        if not isinstance(payload_schema_file, str) or not payload_schema_file:
            issues.append(
                ("registry-entry-incomplete", f"{label} has an empty payload schema file path")
            )
            return None

        relative_schema_path = Path(payload_schema_file)
        if relative_schema_path.is_absolute() or ".." in relative_schema_path.parts:
            issues.append(
                (
                    "registry-schema-path-invalid",
                    f"{label} payload schema path must stay relative to contracts/events: {payload_schema_file}",
                )
            )
            return None

        schema_path = root_path / relative_schema_path
        payload_schema = _load_json_object(schema_path, issues)
        if payload_schema is None:
            return None
        if payload_schema.get("$schema") != DRAFT_2020_12:
            issues.append(
                (
                    "registry-schema-invalid",
                    f"{schema_path} does not declare JSON Schema Draft 2020-12",
                )
            )
        if payload_schema.get("$id") != dataschema:
            issues.append(
                (
                    "registry-schema-id-mismatch",
                    f"{schema_path} has $id {payload_schema.get('$id')!r}, expected {dataschema!r}",
                )
            )
        try:
            Draft202012Validator.check_schema(payload_schema)
        except SchemaError as exc:
            issues.append(
                ("registry-schema-invalid", f"{schema_path} is not a valid schema: {exc.message}")
            )
            return None

        return RegistryEntry(
            event_type=event_type,
            dataschema=dataschema,
            payload_schema_file=payload_schema_file,
            payload_schema=payload_schema,
            payload_validator=Draft202012Validator(payload_schema),
        )
