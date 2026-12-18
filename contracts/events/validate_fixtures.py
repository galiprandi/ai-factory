#!/usr/bin/env python3
"""Event contract fixture validation harness.

This executable harness proves the local contract artifacts against the local
fixture corpus, including MP-05 pitch.approved payload fixtures. It is not a
reusable runtime validation library, not a public validation API, and not part
of the event SDK. It performs no Kafka, broker, or network operations.
"""

from __future__ import annotations

if __name__ != "__main__":
    raise ImportError(
        "validate_fixtures.py is an executable fixture harness, not a reusable validation library"
    )

import json
import re
import sys
import uuid
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

CONTRACT_ROOT = Path(__file__).resolve().parent
ENVELOPE_SCHEMA_PATH = CONTRACT_ROOT / "schemas" / "base-envelope.v1.schema.json"
REGISTRY_PATH = CONTRACT_ROOT / "registry" / "event-types.v1.json"
VALID_EVENTS_DIR = CONTRACT_ROOT / "fixtures" / "events" / "valid"
INVALID_EVENTS_DIR = CONTRACT_ROOT / "fixtures" / "events" / "invalid"
PAYLOAD_FIXTURES_DIR = CONTRACT_ROOT / "fixtures" / "payloads"
INVALID_EXPECTATIONS_PATH = CONTRACT_ROOT / "fixtures" / "invalid-expectations.json"
DRAFT_2020_12 = "https://json-schema.org/draft/2020-12/schema"

REQUIRED_ATTRIBUTES = (
    "specversion",
    "id",
    "source",
    "type",
    "time",
    "datacontenttype",
    "dataschema",
    "actor",
    "correlationid",
    "data",
)

KNOWN_ENVELOPE_PROPERTIES = frozenset(
    {
        "specversion",
        "id",
        "source",
        "type",
        "time",
        "datacontenttype",
        "dataschema",
        "actor",
        "correlationid",
        "causationid",
        "subject",
        "data",
    }
)

EXTENSION_NAME_RE = re.compile(r"^[a-z0-9]+$")
GENERIC_RFC3339_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})$"
)
CANONICAL_UTC_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?Z$"
)

# RFC3339 represents positive UTC leap seconds as 23:59:60Z on the UTC
# date when the leap second is inserted. This is the complete positive
# leap-second date table through the most recent insertion, 2016-12-31.
RFC3339_POSITIVE_LEAP_SECOND_DATES = frozenset(
    {
        date(1972, 6, 30),
        date(1972, 12, 31),
        date(1973, 12, 31),
        date(1974, 12, 31),
        date(1975, 12, 31),
        date(1976, 12, 31),
        date(1977, 12, 31),
        date(1978, 12, 31),
        date(1979, 12, 31),
        date(1981, 6, 30),
        date(1982, 6, 30),
        date(1983, 6, 30),
        date(1985, 6, 30),
        date(1987, 12, 31),
        date(1989, 12, 31),
        date(1990, 12, 31),
        date(1992, 6, 30),
        date(1993, 6, 30),
        date(1994, 6, 30),
        date(1995, 12, 31),
        date(1997, 6, 30),
        date(1998, 12, 31),
        date(2005, 12, 31),
        date(2008, 12, 31),
        date(2012, 6, 30),
        date(2015, 6, 30),
        date(2016, 12, 31),
    }
)
INT32_MIN = -(2**31)
INT32_MAX = 2**31 - 1


class DuplicateTrackingDict(dict):
    """Dictionary that preserves duplicate-member evidence lost by normal JSON parsing."""

    def __init__(self, pairs: list[tuple[str, Any]]):
        seen: set[str] = set()
        duplicates: list[str] = []
        for key, _value in pairs:
            if key in seen and key not in duplicates:
                duplicates.append(key)
            seen.add(key)
        super().__init__(pairs)
        self.duplicate_keys = tuple(duplicates)


def duplicate_member_issues(document: Any) -> list[Issue]:
    """Return duplicate-member failures for every object in a parsed event document."""
    issues: list[Issue] = []

    def child_path(parent_path: str, key: str) -> str:
        return f"{parent_path}[{json.dumps(key, ensure_ascii=False)}]"

    def visit(value: Any, object_path: str) -> None:
        if isinstance(value, DuplicateTrackingDict):
            for key in value.duplicate_keys:
                if object_path == "$":
                    code = "duplicate-envelope-member"
                elif object_path.startswith('$["data"]'):
                    code = "duplicate-payload-member"
                else:
                    code = "duplicate-object-member"
                issues.append(
                    Issue(
                        code,
                        f"duplicate JSON object member {key!r} at object path {object_path}",
                    )
                )
            for key, child in value.items():
                visit(child, child_path(object_path, key))
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, f"{object_path}[{index}]")

    visit(document, "$")
    return issues


@dataclass(frozen=True)
class Issue:
    """One human-diagnosable validation failure."""

    code: str
    message: str


@dataclass(frozen=True)
class RegistryEntry:
    """Parsed local registry entry used only by this harness."""

    event_type: str
    dataschema: str
    payload_schema_file: str
    operational: bool
    status: str
    payload_schema: dict[str, Any]
    payload_validator: Draft202012Validator


@dataclass(frozen=True)
class ContractArtifacts:
    """Loaded local contract artifacts used only by this harness."""

    envelope_schema: dict[str, Any]
    envelope_validator: Draft202012Validator
    type_pattern: re.Pattern[str]
    dataschema_pattern: re.Pattern[str]
    uuid_pattern: re.Pattern[str]
    source_pattern: re.Pattern[str]
    actor_pattern: re.Pattern[str]
    registry_entries: dict[str, RegistryEntry]
    invalid_expectations: dict[str, dict[str, Any]]


class ArtifactLoadFailure(Exception):
    """Raised when local contract artifacts are internally inconsistent."""

    def __init__(self, issues: list[Issue]):
        super().__init__("contract artifact loading failed")
        self.issues = issues


def reject_nonstandard_json_constant(constant: str) -> None:
    raise ValueError(f"non-standard JSON numeric constant {constant} is not valid JSON")


def load_json_file(path: Path) -> tuple[Any | None, Issue | None]:
    try:
        return json.loads(
            path.read_text(encoding="utf-8"),
            parse_constant=reject_nonstandard_json_constant,
        ), None
    except FileNotFoundError:
        return None, Issue("artifact-missing", f"missing file: {path}")
    except json.JSONDecodeError as exc:
        return None, Issue(
            "artifact-json-malformed",
            f"{path} is not valid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}",
        )
    except ValueError as exc:
        return None, Issue("artifact-json-malformed", f"{path} is not valid strict JSON: {exc}")
    except OSError as exc:
        return None, Issue("artifact-unreadable", f"cannot read {path}: {exc}")


def json_path(path: list[Any] | tuple[Any, ...]) -> str:
    if not path:
        return "<root>"
    rendered = ""
    for part in path:
        if isinstance(part, int):
            rendered += f"[{part}]"
        else:
            rendered += f".{part}" if rendered else str(part)
    return rendered


def schema_error_message(error: Any) -> str:
    return f"{json_path(list(error.absolute_path))}: {error.message}"


def compile_schema_pattern(
    schema: dict[str, Any], property_name: str, issues: list[Issue]
) -> re.Pattern[str] | None:
    try:
        pattern = schema["properties"][property_name]["pattern"]
    except KeyError:
        issues.append(
            Issue(
                "envelope-schema-incomplete",
                f"base envelope schema does not define a pattern for {property_name}",
            )
        )
        return None
    try:
        return re.compile(pattern)
    except re.error as exc:
        issues.append(
            Issue(
                "envelope-schema-incomplete",
                f"base envelope schema pattern for {property_name} is not valid Python regex syntax: {exc}",
            )
        )
        return None


def derived_dataschema(event_type: str) -> str:
    semantic_and_version = event_type.removeprefix("ai_factory.")
    domain, fact, version = semantic_and_version.split(".")
    return f"urn:ai-factory:schema:{domain}.{fact}.{version}"


def valid_uuid_syntax(value: Any, pattern: re.Pattern[str]) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def same_uuid(left: str, right: str) -> bool:
    return uuid.UUID(left) == uuid.UUID(right)


def valid_rfc3339_canonical_utc(value: Any) -> tuple[str | None, str]:
    """Return (failure-code-or-None, detail) for the factory time contract."""
    if not isinstance(value, str):
        return "time-malformed", "time must be a string"
    if GENERIC_RFC3339_RE.fullmatch(value) is None:
        return "time-malformed", "time does not have RFC3339 date-time syntax"
    match = CANONICAL_UTC_RE.fullmatch(value)
    if match is None:
        return (
            "time-not-canonical-utc",
            "time must use the canonical UTC form ending in uppercase Z; numeric offsets and lowercase z are not accepted",
        )

    year, month, day, hour, minute, second = (int(part) for part in match.groups())
    try:
        calendar_date = date(year, month, day)
    except ValueError:
        return "time-malformed", "time contains a calendar date that does not exist"
    if hour > 23 or minute > 59 or second > 60:
        return "time-malformed", "time contains an impossible hour, minute, or second"
    if second == 60:
        if hour != 23 or minute != 59 or calendar_date not in RFC3339_POSITIVE_LEAP_SECOND_DATES:
            return (
                "time-invalid-leap-second",
                "time uses second 60 somewhere other than an actual positive UTC leap-second insertion at 23:59:60Z",
            )
    return None, "time is valid"


def extension_string_is_valid(value: str) -> bool:
    for character in value:
        codepoint = ord(character)
        if 0x0000 <= codepoint <= 0x001F or 0x007F <= codepoint <= 0x009F:
            return False
        if 0xD800 <= codepoint <= 0xDFFF:
            return False
        if 0xFDD0 <= codepoint <= 0xFDEF or (codepoint & 0xFFFE) == 0xFFFE:
            return False
    return True


def extension_value_is_valid(value: Any) -> bool:
    if isinstance(value, bool):
        return True
    if isinstance(value, str):
        return extension_string_is_valid(value)
    if isinstance(value, int):
        return INT32_MIN <= value <= INT32_MAX
    return False


def first_unpaired_surrogate_index(value: str) -> int | None:
    """Return the index of the first unpaired surrogate code point, or None.

    Mirrors the SDK validation layer exactly: a high surrogate immediately
    followed by the matching low surrogate encodes a legitimate astral scalar
    value; every other surrogate code point occurrence is unpaired and invalid
    anywhere in a factory event document.
    """

    index = 0
    length = len(value)
    while index < length:
        codepoint = ord(value[index])
        if 0xD800 <= codepoint <= 0xDBFF:
            if index + 1 < length and 0xDC00 <= ord(value[index + 1]) <= 0xDFFF:
                index += 2
                continue
            return index
        if 0xDC00 <= codepoint <= 0xDFFF:
            return index
        index += 1
    return None


def unpaired_surrogate_issues(document: Any) -> list[Issue]:
    """Return a coded failure for every unpaired surrogate in the document.

    Mirrors the SDK validation layer exactly: unpaired surrogate code points
    are invalid in every string value at any depth, including payload strings,
    and in every string object member name. Control characters and Unicode
    noncharacters remain valid in payload data strings.
    """

    issues: list[Issue] = []

    def child_path(parent_path: str, key: str) -> str:
        return f"{parent_path}[{json.dumps(key, ensure_ascii=True)}]"

    def scan_string(value: str, object_path: str, role: str) -> None:
        index = first_unpaired_surrogate_index(value)
        if index is not None:
            issues.append(
                Issue(
                    "document-string-unpaired-surrogate",
                    f"{role} at object path {object_path} contains an unpaired surrogate code point at character index {index}; unpaired surrogates are invalid anywhere in a factory event document",
                )
            )

    def visit(value: Any, object_path: str) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if isinstance(key, str):
                    scan_string(key, object_path, "object member name")
                    visit(child, child_path(object_path, key))
                else:
                    visit(child, f"{object_path}[<non-string-name>]")
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, f"{object_path}[{index}]")
        elif isinstance(value, str):
            scan_string(value, object_path, "string value")

    visit(document, "$")
    return issues


def validate_registry_schema_file(
    entry: dict[str, Any],
    index: int,
    type_pattern: re.Pattern[str],
    dataschema_pattern: re.Pattern[str],
    issues: list[Issue],
) -> RegistryEntry | None:
    label = f"registry entry {index}"
    required_fields = (
        "type",
        "dataschema",
        "payload_schema_file",
        "operational",
        "status",
    )
    missing = [field for field in required_fields if field not in entry]
    if missing:
        issues.append(
            Issue("registry-entry-incomplete", f"{label} misses fields: {', '.join(missing)}")
        )
        return None

    event_type = entry["type"]
    dataschema = entry["dataschema"]
    payload_schema_file = entry["payload_schema_file"]

    if not isinstance(event_type, str) or type_pattern.fullmatch(event_type) is None:
        issues.append(
            Issue("registry-entry-incomplete", f"{label} has malformed event type {event_type!r}")
        )
        return None
    if not isinstance(dataschema, str) or dataschema_pattern.fullmatch(dataschema) is None:
        issues.append(
            Issue(
                "registry-entry-incomplete",
                f"{label} has malformed dataschema {dataschema!r}",
            )
        )
        return None
    if dataschema != derived_dataschema(event_type):
        issues.append(
            Issue(
                "registry-type-dataschema-inconsistent",
                f"{label} maps {event_type} to {dataschema}, but exact derivation requires {derived_dataschema(event_type)}",
            )
        )
    operational = entry["operational"]
    status = entry["status"]
    if not isinstance(operational, bool) or not isinstance(status, str):
        issues.append(
            Issue(
                "registry-entry-status-inconsistent",
                f"{label} must declare operational as a boolean and status as a string",
            )
        )
        return None
    expected_status = "operational" if operational else "fixture-only"
    if status != expected_status:
        issues.append(
            Issue(
                "registry-entry-status-inconsistent",
                f"{label} declares operational={operational} but status={status!r}; expected status={expected_status!r}",
            )
        )
    if not isinstance(payload_schema_file, str) or not payload_schema_file:
        issues.append(
            Issue("registry-entry-incomplete", f"{label} has an empty payload schema file path")
        )
        return None

    relative_schema_path = Path(payload_schema_file)
    if relative_schema_path.is_absolute() or ".." in relative_schema_path.parts:
        issues.append(
            Issue(
                "registry-schema-path-invalid",
                f"{label} payload schema path must stay relative to contracts/events: {payload_schema_file}",
            )
        )
        return None

    schema_path = CONTRACT_ROOT / relative_schema_path
    schema, load_issue = load_json_file(schema_path)
    if load_issue is not None:
        issues.append(load_issue)
        return None
    if not isinstance(schema, dict):
        issues.append(
            Issue("registry-schema-invalid", f"{schema_path} must contain a JSON object schema")
        )
        return None
    if schema.get("$schema") != DRAFT_2020_12:
        issues.append(
            Issue(
                "registry-schema-invalid",
                f"{schema_path} does not declare JSON Schema Draft 2020-12",
            )
        )
    if schema.get("$id") != dataschema:
        issues.append(
            Issue(
                "registry-schema-id-mismatch",
                f"{schema_path} has $id {schema.get('$id')!r}, expected {dataschema!r}",
            )
        )
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        issues.append(
            Issue("registry-schema-invalid", f"{schema_path} is not a valid schema: {exc.message}")
        )
        return None

    return RegistryEntry(
        event_type=event_type,
        dataschema=dataschema,
        payload_schema_file=payload_schema_file,
        operational=operational,
        status=status,
        payload_schema=schema,
        payload_validator=Draft202012Validator(schema),
    )


def load_invalid_expectations(issues: list[Issue]) -> dict[str, dict[str, Any]]:
    manifest, load_issue = load_json_file(INVALID_EXPECTATIONS_PATH)
    if load_issue is not None:
        issues.append(load_issue)
        return {}
    if not isinstance(manifest, dict) or not isinstance(manifest.get("expectations"), dict):
        issues.append(
            Issue(
                "invalid-expectations-invalid",
                f"{INVALID_EXPECTATIONS_PATH} must contain an expectations object",
            )
        )
        return {}

    expectations = manifest["expectations"]
    for filename, expectation in expectations.items():
        if not isinstance(expectation, dict) or not expectation.get("required_codes"):
            issues.append(
                Issue(
                    "invalid-expectations-invalid",
                    f"expectation for {filename} must contain non-empty required_codes",
                )
            )
        elif not all(isinstance(code, str) for code in expectation["required_codes"]):
            issues.append(
                Issue(
                    "invalid-expectations-invalid",
                    f"expectation for {filename} contains a non-string required code",
                )
            )
    return expectations


def load_contract_artifacts() -> ContractArtifacts:
    issues: list[Issue] = []

    envelope_schema, load_issue = load_json_file(ENVELOPE_SCHEMA_PATH)
    if load_issue is not None:
        issues.append(load_issue)
        raise ArtifactLoadFailure(issues)
    if not isinstance(envelope_schema, dict):
        issues.append(
            Issue("envelope-schema-invalid", f"{ENVELOPE_SCHEMA_PATH} must contain a JSON object")
        )
        raise ArtifactLoadFailure(issues)
    if envelope_schema.get("$schema") != DRAFT_2020_12:
        issues.append(
            Issue(
                "envelope-schema-invalid",
                f"{ENVELOPE_SCHEMA_PATH} does not declare JSON Schema Draft 2020-12",
            )
        )
    try:
        Draft202012Validator.check_schema(envelope_schema)
    except SchemaError as exc:
        issues.append(
            Issue(
                "envelope-schema-invalid",
                f"{ENVELOPE_SCHEMA_PATH} is not a valid schema: {exc.message}",
            )
        )

    type_pattern = compile_schema_pattern(envelope_schema, "type", issues)
    dataschema_pattern = compile_schema_pattern(envelope_schema, "dataschema", issues)
    uuid_pattern = compile_schema_pattern(envelope_schema, "id", issues)
    source_pattern = compile_schema_pattern(envelope_schema, "source", issues)
    actor_pattern = compile_schema_pattern(envelope_schema, "actor", issues)
    if issues:
        raise ArtifactLoadFailure(issues)
    assert (
        type_pattern is not None
        and dataschema_pattern is not None
        and uuid_pattern is not None
        and source_pattern is not None
        and actor_pattern is not None
    )

    registry, load_issue = load_json_file(REGISTRY_PATH)
    if load_issue is not None:
        issues.append(load_issue)
        raise ArtifactLoadFailure(issues)
    if not isinstance(registry, dict) or not isinstance(registry.get("entries"), list):
        issues.append(
            Issue("registry-invalid", f"{REGISTRY_PATH} must contain an entries array")
        )
        raise ArtifactLoadFailure(issues)
    fixture_only = registry.get("fixture_only")
    if not isinstance(fixture_only, bool):
        issues.append(
            Issue("registry-invalid", f"{REGISTRY_PATH} must declare fixture_only as a boolean")
        )
    if not registry["entries"]:
        issues.append(Issue("registry-empty", "the local event-type registry contains no entries"))

    entries: dict[str, RegistryEntry] = {}
    seen_dataschemas: set[str] = set()
    seen_schema_files: set[str] = set()
    for index, entry in enumerate(registry["entries"]):
        if not isinstance(entry, dict):
            issues.append(
                Issue("registry-entry-incomplete", f"registry entry {index} must be an object")
            )
            continue
        parsed = validate_registry_schema_file(
            entry, index, type_pattern, dataschema_pattern, issues
        )
        if parsed is None:
            continue
        if parsed.event_type in entries:
            issues.append(
                Issue(
                    "registry-duplicate",
                    f"duplicate registry event type {parsed.event_type}",
                )
            )
        if parsed.dataschema in seen_dataschemas:
            issues.append(
                Issue(
                    "registry-duplicate",
                    f"duplicate registry dataschema {parsed.dataschema}",
                )
            )
        if parsed.payload_schema_file in seen_schema_files:
            issues.append(
                Issue(
                    "registry-duplicate",
                    f"duplicate payload schema file {parsed.payload_schema_file}",
                )
            )
        entries[parsed.event_type] = parsed
        seen_dataschemas.add(parsed.dataschema)
        seen_schema_files.add(parsed.payload_schema_file)

    operational_entries = [entry for entry in entries.values() if entry.operational]
    if fixture_only is True and operational_entries:
        issues.append(
            Issue(
                "registry-invalid",
                "registry declares fixture_only=true but contains operational entries",
            )
        )
    if fixture_only is False and not operational_entries:
        issues.append(
            Issue(
                "registry-invalid",
                "registry declares fixture_only=false but contains no operational entries",
            )
        )

    registered_payload_schema_files = {entry.payload_schema_file for entry in entries.values()}
    payload_schema_dir = CONTRACT_ROOT / "schemas" / "payloads"
    actual_payload_schema_files = {
        path.relative_to(CONTRACT_ROOT).as_posix()
        for path in payload_schema_dir.rglob("*.json")
    }
    for schema_file in sorted(actual_payload_schema_files - registered_payload_schema_files):
        issues.append(
            Issue(
                "registry-schema-unregistered",
                f"payload schema file {schema_file} exists but is not registered in {REGISTRY_PATH.name}",
            )
        )
    for schema_file in sorted(registered_payload_schema_files - actual_payload_schema_files):
        issues.append(
            Issue(
                "registry-schema-missing",
                f"registered payload schema file {schema_file} does not exist under schemas/payloads",
            )
        )

    invalid_expectations = load_invalid_expectations(issues)
    invalid_files = {path.name for path in INVALID_EVENTS_DIR.glob("*.json")}
    expected_files = set(invalid_expectations)
    for filename in sorted(invalid_files - expected_files):
        issues.append(
            Issue(
                "invalid-expectations-incomplete",
                f"invalid fixture {filename} has no explicit expected failure codes",
            )
        )
    for filename in sorted(expected_files - invalid_files):
        issues.append(
            Issue(
                "invalid-expectations-incomplete",
                f"invalid expectation {filename} has no fixture file",
            )
        )

    for valid_event_path in sorted(VALID_EVENTS_DIR.glob("*.json")):
        payload_path = PAYLOAD_FIXTURES_DIR / valid_event_path.name
        if not payload_path.is_file():
            issues.append(
                Issue(
                    "fixture-payload-missing",
                    f"valid fixture event {valid_event_path.name} has no companion payload fixture {payload_path.name}",
                )
            )

    if issues:
        raise ArtifactLoadFailure(issues)

    return ContractArtifacts(
        envelope_schema=envelope_schema,
        envelope_validator=Draft202012Validator(envelope_schema),
        type_pattern=type_pattern,
        dataschema_pattern=dataschema_pattern,
        uuid_pattern=uuid_pattern,
        source_pattern=source_pattern,
        actor_pattern=actor_pattern,
        registry_entries=entries,
        invalid_expectations=invalid_expectations,
    )


def add_required_and_format_issues(event: dict[str, Any], artifacts: ContractArtifacts, issues: list[Issue]) -> None:
    for attribute in REQUIRED_ATTRIBUTES:
        if attribute not in event:
            issues.append(
                Issue(
                    f"required-{attribute}-missing",
                    f"required envelope attribute {attribute} is missing",
                )
            )

    if "specversion" in event and event["specversion"] != "1.0":
        issues.append(
            Issue("specversion-invalid", "specversion must be exactly '1.0'")
        )

    if "id" in event and not valid_uuid_syntax(event["id"], artifacts.uuid_pattern):
        issues.append(Issue("id-malformed", "id must have UUID syntax"))

    if "source" in event and (
        not isinstance(event["source"], str)
        or artifacts.source_pattern.fullmatch(event["source"]) is None
    ):
        issues.append(
            Issue(
                "source-malformed",
                "source must start with urn:ai-factory:producer: and end in a non-empty lowercase ASCII identity suffix using letters, digits, and . _ - : separators without whitespace",
            )
        )

    if "actor" in event and (
        not isinstance(event["actor"], str)
        or artifacts.actor_pattern.fullmatch(event["actor"]) is None
    ):
        issues.append(
            Issue(
                "actor-malformed",
                "actor must start with urn:ai-factory:actor: and end in a non-empty lowercase ASCII identity suffix using letters, digits, and . _ - : separators without whitespace",
            )
        )

    if "type" in event and (
        not isinstance(event["type"], str)
        or artifacts.type_pattern.fullmatch(event["type"]) is None
    ):
        issues.append(
            Issue(
                "type-malformed",
                "type must match ai_factory.<domain>.<fact>.v<major>",
            )
        )

    if "time" in event:
        failure_code, detail = valid_rfc3339_canonical_utc(event["time"])
        if failure_code is not None:
            issues.append(Issue(failure_code, detail))

    if "datacontenttype" in event and event["datacontenttype"] != "application/json":
        issues.append(
            Issue(
                "datacontenttype-invalid",
                "datacontenttype must be exactly application/json",
            )
        )

    if "dataschema" in event and (
        not isinstance(event["dataschema"], str)
        or artifacts.dataschema_pattern.fullmatch(event["dataschema"]) is None
    ):
        issues.append(
            Issue(
                "dataschema-malformed",
                "dataschema must match urn:ai-factory:schema:<domain>.<fact>.v<major>",
            )
        )

    if "correlationid" in event and not valid_uuid_syntax(
        event["correlationid"], artifacts.uuid_pattern
    ):
        issues.append(Issue("correlationid-malformed", "correlationid must have UUID syntax"))

    if "causationid" in event:
        if not valid_uuid_syntax(event["causationid"], artifacts.uuid_pattern):
            issues.append(Issue("causationid-malformed", "causationid must have UUID syntax"))
        elif valid_uuid_syntax(event.get("id"), artifacts.uuid_pattern) and same_uuid(
            event["causationid"], event["id"]
        ):
            issues.append(
                Issue("causationid-equals-id", "causationid must not equal the event id")
            )

    if "subject" in event:
        if not isinstance(event["subject"], str):
            issues.append(Issue("subject-invalid", "subject must be a string when present"))
        elif event["subject"] == "":
            issues.append(Issue("subject-empty", "subject must be non-empty when present"))
        elif not extension_string_is_valid(event["subject"]):
            issues.append(
                Issue(
                    "subject-invalid-characters",
                    "subject contains characters disallowed for CloudEvents String-typed context attributes: control characters U+0000-U+001F or U+007F-U+009F, Unicode noncharacters, or unpaired surrogate code points",
                )
            )

    if "data" in event and not isinstance(event["data"], dict):
        issues.append(Issue("data-not-object", "data must be a JSON object"))


def add_extension_issues(event: dict[str, Any], issues: list[Issue]) -> None:
    if "data_base64" in event:
        issues.append(
            Issue(
                "data-base64-forbidden",
                "data_base64 is invalid because factory events require data as a JSON object",
            )
        )

    for name, value in event.items():
        if name in KNOWN_ENVELOPE_PROPERTIES or name == "data_base64":
            continue
        if EXTENSION_NAME_RE.fullmatch(name) is None:
            issues.append(
                Issue(
                    "extension-name-malformed",
                    f"extension attribute name {name!r} must contain only lowercase ASCII letters or digits",
                )
            )
        if not extension_value_is_valid(value):
            issues.append(
                Issue(
                    "extension-value-unsupported",
                    f"extension attribute {name!r} has an unsupported value; extension values must be valid CloudEvents strings, booleans, or signed 32-bit integers, not objects, arrays, null, or non-integral numbers",
                )
            )


def add_causality_issues(event: dict[str, Any], artifacts: ContractArtifacts, issues: list[Issue]) -> None:
    if not valid_uuid_syntax(event.get("id"), artifacts.uuid_pattern):
        return
    if not valid_uuid_syntax(event.get("correlationid"), artifacts.uuid_pattern):
        return

    if "causationid" not in event:
        if not same_uuid(event["correlationid"], event["id"]):
            issues.append(
                Issue(
                    "correlationid-not-root-id",
                    "a root event without causationid must use its own id as correlationid",
                )
            )
        return

    if valid_uuid_syntax(event["causationid"], artifacts.uuid_pattern) and same_uuid(
        event["correlationid"], event["id"]
    ):
        issues.append(
            Issue(
                "caused-correlationid-is-self",
                "a caused event cannot use its own id as correlationid because correlationid must identify the root event",
            )
        )


def add_type_registry_and_payload_issues(
    event: dict[str, Any], artifacts: ContractArtifacts, issues: list[Issue]
) -> None:
    event_type = event.get("type")
    dataschema = event.get("dataschema")
    type_is_valid = isinstance(event_type, str) and artifacts.type_pattern.fullmatch(event_type) is not None
    dataschema_is_valid = isinstance(dataschema, str) and artifacts.dataschema_pattern.fullmatch(dataschema) is not None

    entry: RegistryEntry | None = None
    if type_is_valid:
        entry = artifacts.registry_entries.get(event_type)
        if entry is None:
            issues.append(
                Issue(
                    "unregistered-event-type",
                    f"event type {event_type} is not registered in the local event-type registry",
                )
            )

    if type_is_valid and dataschema_is_valid:
        expected_dataschema = derived_dataschema(event_type)
        if dataschema != expected_dataschema:
            issues.append(
                Issue(
                    "type-dataschema-mismatch",
                    f"dataschema {dataschema} does not exactly match {expected_dataschema} derived from type {event_type}",
                )
            )
        elif entry is not None and entry.dataschema != dataschema:
            issues.append(
                Issue(
                    "registry-dataschema-mismatch",
                    f"registered dataschema {entry.dataschema} does not match event dataschema {dataschema}",
                )
            )

    if entry is None or not isinstance(event.get("data"), dict):
        return

    payload_errors = sorted(
        entry.payload_validator.iter_errors(event["data"]),
        key=lambda error: list(error.absolute_path),
    )
    for error in payload_errors:
        code = (
            "payload-unknown-field"
            if error.validator == "additionalProperties"
            else "payload-schema-violation"
        )
        issues.append(
            Issue(
                code,
                f"payload for {event_type} violates {entry.dataschema} at {schema_error_message(error)}",
            )
        )


def add_envelope_schema_backstop_issues(
    event: dict[str, Any], artifacts: ContractArtifacts, issues: list[Issue]
) -> None:
    schema_errors = sorted(
        artifacts.envelope_validator.iter_errors(event),
        key=lambda error: list(error.absolute_path),
    )
    for error in schema_errors:
        issues.append(
            Issue(
                "envelope-schema-violation",
                f"base envelope schema violation at {schema_error_message(error)}",
            )
        )


def validate_fixture_event(event: Any, artifacts: ContractArtifacts) -> list[Issue]:
    if not isinstance(event, dict):
        return [Issue("event-not-object", "fixture event JSON must be an object")]

    issues: list[Issue] = []
    issues.extend(duplicate_member_issues(event))
    issues.extend(unpaired_surrogate_issues(event))
    add_extension_issues(event, issues)
    add_required_and_format_issues(event, artifacts, issues)
    add_causality_issues(event, artifacts, issues)
    add_type_registry_and_payload_issues(event, artifacts, issues)
    add_envelope_schema_backstop_issues(event, artifacts, issues)
    return issues


def load_fixture_event(path: Path) -> tuple[Any | None, list[Issue]]:
    try:
        return json.loads(
            path.read_text(encoding="utf-8"),
            parse_constant=reject_nonstandard_json_constant,
            object_pairs_hook=DuplicateTrackingDict,
        ), []
    except json.JSONDecodeError as exc:
        return None, [
            Issue(
                "fixture-json-malformed",
                f"fixture is not valid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}",
            )
        ]
    except ValueError as exc:
        return None, [Issue("fixture-json-malformed", f"fixture is not valid strict JSON: {exc}")]
    except OSError as exc:
        return None, [Issue("fixture-unreadable", f"cannot read fixture: {exc}")]


def validate_companion_payload(event: Any, event_path: Path) -> list[Issue]:
    if not isinstance(event, dict) or not isinstance(event.get("data"), dict):
        return []
    payload_path = PAYLOAD_FIXTURES_DIR / event_path.name
    payload, load_issue = load_json_file(payload_path)
    if load_issue is not None:
        return [load_issue]
    if payload != event["data"]:
        return [
            Issue(
                "fixture-payload-diverged",
                f"companion payload fixture {payload_path.name} is not exactly equal to the event data",
            )
        ]
    return []


def print_issues(issues: list[Issue], indent: str = "    ") -> None:
    for issue in issues:
        print(f"{indent}- {issue.code}: {issue.message}")


def main() -> int:
    print("Event contract fixture validation")
    print(f"Contract root: {CONTRACT_ROOT}")
    print("Kafka/network use: none (local files only)")

    try:
        artifacts = load_contract_artifacts()
    except ArtifactLoadFailure as failure:
        print("Contract artifact loading: FAIL")
        print_issues(failure.issues)
        print("RESULT: FAIL")
        return 1

    print("Contract artifacts: OK")
    overall_ok = True
    valid_passed = 0
    valid_total = 0

    valid_paths = sorted(VALID_EVENTS_DIR.glob("*.json"))
    if not valid_paths:
        print("Valid fixtures: FAIL (no valid fixture events found)")
        overall_ok = False
    for event_path in valid_paths:
        valid_total += 1
        event, load_issues = load_fixture_event(event_path)
        issues = list(load_issues)
        if event is not None:
            issues.extend(validate_fixture_event(event, artifacts))
            issues.extend(validate_companion_payload(event, event_path))
        if issues:
            overall_ok = False
            print(f"[FAIL] valid/{event_path.name} must pass but produced failures:")
            print_issues(issues)
        else:
            valid_passed += 1
            print(f"[PASS] valid/{event_path.name}")

    invalid_passed = 0
    invalid_total = 0
    invalid_paths = sorted(INVALID_EVENTS_DIR.glob("*.json"))
    if not invalid_paths:
        print("Invalid fixtures: FAIL (no invalid fixture events found)")
        overall_ok = False
    for event_path in invalid_paths:
        invalid_total += 1
        event, load_issues = load_fixture_event(event_path)
        issues = list(load_issues)
        if event is not None:
            issues.extend(validate_fixture_event(event, artifacts))

        expectation = artifacts.invalid_expectations[event_path.name]
        required_codes = expectation["required_codes"]
        actual_codes = {issue.code for issue in issues}
        missing_codes = [code for code in required_codes if code not in actual_codes]

        if not issues:
            overall_ok = False
            print(f"[FAIL] invalid/{event_path.name} was accepted; expected rejection covering {expectation['covers']}")
        elif missing_codes:
            overall_ok = False
            print(
                f"[FAIL] invalid/{event_path.name} was rejected but missed expected failure codes: {', '.join(missing_codes)}"
            )
            print_issues(issues)
        else:
            invalid_passed += 1
            primary_code = required_codes[0]
            primary_issue = next(issue for issue in issues if issue.code == primary_code)
            print(
                f"[PASS] invalid/{event_path.name} rejected as expected ({primary_issue.code}: {primary_issue.message})"
            )

    print(f"Valid fixtures passed: {valid_passed}/{valid_total}")
    print(f"Invalid fixtures rejected as expected: {invalid_passed}/{invalid_total}")
    if overall_ok and valid_passed == valid_total and invalid_passed == invalid_total:
        print("RESULT: PASS")
        return 0

    print("RESULT: FAIL")
    return 1


if __name__ == "__main__":
    sys.exit(main())
