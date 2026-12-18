"""Contract validation for AI factory events.

This module implements the MP-02 event contract (`contracts/events/README.md`)
as the reusable runtime validation layer. Validation semantics intentionally
match the MP-02 fixture validation harness exactly: same failure codes, same
cross-field checks, same leap-second table, same duplicate-member rejection,
same extension rules. Where JSON Schema cannot express a rule (exact
`type`/`dataschema` derivation, causality relationships, canonical UTC form,
leap seconds, duplicate JSON object members, extension value typing), the rule
is implemented directly in Python.

Factory time profile: year ``0000`` is rejected explicitly. Valid factory
timestamps use years ``0001`` through ``9999`` in canonical UTC ``Z`` form.
This is a deliberate contract profile narrowing, not an accident of the Python
implementation.

Duplicate JSON object members can only be detected when validating raw JSON
text (``str`` or ``bytes`` input), because an already-parsed Python mapping
cannot physically retain duplicates. Validation of mapping input is otherwise
identical.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from ai_factory_events.contract import Contract, derived_dataschema, RegistryEntry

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


@dataclass(frozen=True)
class ValidationIssue:
    """One machine-readable validation failure with a human-readable reason."""

    code: str
    message: str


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


def _reject_nonstandard_json_constant(constant: str) -> None:
    raise ValueError(f"non-standard JSON numeric constant {constant} is not valid JSON")


def parse_event_document(document: str | bytes) -> tuple[Any | None, ValidationIssue | None]:
    """Parse raw JSON event text strictly, preserving duplicate-member evidence.

    Non-standard JSON numeric constants (NaN, Infinity, -Infinity) are
    rejected as malformed JSON. Returns ``(parsed, None)`` or
    ``(None, issue)``.
    """
    if isinstance(document, bytes):
        try:
            document = document.decode("utf-8")
        except UnicodeDecodeError as exc:
            return None, ValidationIssue(
                "event-json-malformed",
                f"event document is not valid UTF-8: {exc}",
            )
    try:
        return json.loads(
            document,
            parse_constant=_reject_nonstandard_json_constant,
            object_pairs_hook=DuplicateTrackingDict,
        ), None
    except json.JSONDecodeError as exc:
        return None, ValidationIssue(
            "event-json-malformed",
            f"event document is not valid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}",
        )
    except ValueError as exc:
        return None, ValidationIssue(
            "event-json-malformed",
            f"event document is not valid strict JSON: {exc}",
        )


def duplicate_member_issues(document: Any) -> list[ValidationIssue]:
    """Return duplicate-member failures for every object in a parsed event document."""
    issues: list[ValidationIssue] = []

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
                    ValidationIssue(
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


def _valid_uuid_syntax(value: Any, pattern: re.Pattern[str]) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _same_uuid(left: str, right: str) -> bool:
    return uuid.UUID(left) == uuid.UUID(right)


def valid_rfc3339_canonical_utc(value: Any) -> tuple[str | None, str]:
    """Return (failure-code-or-None, detail) for the factory time contract.

    The factory profile explicitly rejects year ``0000`` as malformed time:
    valid factory timestamps use years ``0001`` through ``9999``.
    """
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
    if year == 0:
        return (
            "time-malformed",
            "time uses year 0000, which the factory time profile rejects; valid factory timestamps use years 0001 through 9999",
        )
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


def _extension_string_is_valid(value: str) -> bool:
    for character in value:
        codepoint = ord(character)
        if 0x0000 <= codepoint <= 0x001F or 0x007F <= codepoint <= 0x009F:
            return False
        if 0xD800 <= codepoint <= 0xDFFF:
            return False
        if 0xFDD0 <= codepoint <= 0xFDEF or (codepoint & 0xFFFE) == 0xFFFE:
            return False
    return True


def _first_unpaired_surrogate_index(value: str) -> int | None:
    """Return the index of the first unpaired surrogate code point, or None.

    Properly paired JSON escape sequences decode to the astral scalar
    character itself in Python strings, so surrogate code points in parsed
    JSON strings are always unpaired. A programmatically constructed Python
    string can nevertheless contain a high surrogate immediately followed by
    the matching low surrogate; that pair encodes a legitimate astral scalar
    value and is not an unpaired surrogate. Every other surrogate code point
    occurrence is unpaired and invalid anywhere in a factory event document.
    """

    index = 0
    length = len(value)
    while index < length:
        codepoint = ord(value[index])
        if 0xD800 <= codepoint <= 0xDBFF:
            if (
                index + 1 < length
                and 0xDC00 <= ord(value[index + 1]) <= 0xDFFF
            ):
                index += 2
                continue
            return index
        if 0xDC00 <= codepoint <= 0xDFFF:
            return index
        index += 1
    return None


def unpaired_surrogate_issues(document: Any) -> list[ValidationIssue]:
    """Return a coded failure for every unpaired surrogate in the document.

    Unpaired surrogate code points (U+D800-U+DFFF not properly paired) are
    invalid anywhere in a factory event document: in every string value at
    any depth, including payload strings, and in every string object member
    name. Control characters and Unicode noncharacters remain valid in
    payload data strings — this scan covers only surrogates.
    """

    issues: list[ValidationIssue] = []

    def child_path(parent_path: str, key: str) -> str:
        return f"{parent_path}[{json.dumps(key, ensure_ascii=True)}]"

    def report(object_path: str, index: int, role: str) -> None:
        issues.append(
            ValidationIssue(
                "document-string-unpaired-surrogate",
                f"{role} at object path {object_path} contains an unpaired surrogate code point at character index {index}; unpaired surrogates are invalid anywhere in a factory event document",
            )
        )

    def scan_string(value: str, object_path: str, role: str) -> None:
        index = _first_unpaired_surrogate_index(value)
        if index is not None:
            report(object_path, index, role)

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


def _extension_value_is_valid(value: Any) -> bool:
    if isinstance(value, bool):
        return True
    if isinstance(value, str):
        return _extension_string_is_valid(value)
    if isinstance(value, int):
        return INT32_MIN <= value <= INT32_MAX
    return False


def _json_path(path: list[Any] | tuple[Any, ...]) -> str:
    if not path:
        return "<root>"
    rendered = ""
    for part in path:
        if isinstance(part, int):
            rendered += f"[{part}]"
        else:
            rendered += f".{part}" if rendered else str(part)
    return rendered


def _schema_error_message(error: Any) -> str:
    return f"{_json_path(list(error.absolute_path))}: {error.message}"


def _add_required_and_format_issues(
    event: Mapping[str, Any], contract: Contract, issues: list[ValidationIssue]
) -> None:
    for attribute in REQUIRED_ATTRIBUTES:
        if attribute not in event:
            issues.append(
                ValidationIssue(
                    f"required-{attribute}-missing",
                    f"required envelope attribute {attribute} is missing",
                )
            )

    if "specversion" in event and event["specversion"] != "1.0":
        issues.append(
            ValidationIssue("specversion-invalid", "specversion must be exactly '1.0'")
        )

    if "id" in event and not _valid_uuid_syntax(event["id"], contract.uuid_pattern):
        issues.append(ValidationIssue("id-malformed", "id must have UUID syntax"))

    if "source" in event and (
        not isinstance(event["source"], str)
        or contract.source_pattern.fullmatch(event["source"]) is None
    ):
        issues.append(
            ValidationIssue(
                "source-malformed",
                "source must start with urn:ai-factory:producer: and end in a non-empty lowercase ASCII identity suffix using letters, digits, and . _ - : separators without whitespace",
            )
        )

    if "actor" in event and (
        not isinstance(event["actor"], str)
        or contract.actor_pattern.fullmatch(event["actor"]) is None
    ):
        issues.append(
            ValidationIssue(
                "actor-malformed",
                "actor must start with urn:ai-factory:actor: and end in a non-empty lowercase ASCII identity suffix using letters, digits, and . _ - : separators without whitespace",
            )
        )

    if "type" in event and (
        not isinstance(event["type"], str)
        or contract.type_pattern.fullmatch(event["type"]) is None
    ):
        issues.append(
            ValidationIssue(
                "type-malformed",
                "type must match ai_factory.<domain>.<fact>.v<major>",
            )
        )

    if "time" in event:
        failure_code, detail = valid_rfc3339_canonical_utc(event["time"])
        if failure_code is not None:
            issues.append(ValidationIssue(failure_code, detail))

    if "datacontenttype" in event and event["datacontenttype"] != "application/json":
        issues.append(
            ValidationIssue(
                "datacontenttype-invalid",
                "datacontenttype must be exactly application/json",
            )
        )

    if "dataschema" in event and (
        not isinstance(event["dataschema"], str)
        or contract.dataschema_pattern.fullmatch(event["dataschema"]) is None
    ):
        issues.append(
            ValidationIssue(
                "dataschema-malformed",
                "dataschema must match urn:ai-factory:schema:<domain>.<fact>.v<major>",
            )
        )

    if "correlationid" in event and not _valid_uuid_syntax(
        event["correlationid"], contract.uuid_pattern
    ):
        issues.append(
            ValidationIssue("correlationid-malformed", "correlationid must have UUID syntax")
        )

    if "causationid" in event:
        if not _valid_uuid_syntax(event["causationid"], contract.uuid_pattern):
            issues.append(
                ValidationIssue("causationid-malformed", "causationid must have UUID syntax")
            )
        elif _valid_uuid_syntax(event.get("id"), contract.uuid_pattern) and _same_uuid(
            event["causationid"], event["id"]
        ):
            issues.append(
                ValidationIssue(
                    "causationid-equals-id", "causationid must not equal the event id"
                )
            )

    if "subject" in event:
        if not isinstance(event["subject"], str):
            issues.append(
                ValidationIssue("subject-invalid", "subject must be a string when present")
            )
        elif event["subject"] == "":
            issues.append(
                ValidationIssue("subject-empty", "subject must be non-empty when present")
            )
        elif not _extension_string_is_valid(event["subject"]):
            issues.append(
                ValidationIssue(
                    "subject-invalid-characters",
                    "subject contains characters disallowed for CloudEvents String-typed context attributes: control characters U+0000-U+001F or U+007F-U+009F, Unicode noncharacters, or unpaired surrogate code points",
                )
            )

    if "data" in event and not isinstance(event["data"], dict):
        issues.append(ValidationIssue("data-not-object", "data must be a JSON object"))


def _add_extension_issues(event: Mapping[str, Any], issues: list[ValidationIssue]) -> None:
    if "data_base64" in event:
        issues.append(
            ValidationIssue(
                "data-base64-forbidden",
                "data_base64 is invalid because factory events require data as a JSON object",
            )
        )

    for name, value in event.items():
        if name in KNOWN_ENVELOPE_PROPERTIES or name == "data_base64":
            continue
        if EXTENSION_NAME_RE.fullmatch(name) is None:
            issues.append(
                ValidationIssue(
                    "extension-name-malformed",
                    f"extension attribute name {name!r} must contain only lowercase ASCII letters or digits",
                )
            )
        if not _extension_value_is_valid(value):
            issues.append(
                ValidationIssue(
                    "extension-value-unsupported",
                    f"extension attribute {name!r} has an unsupported value; extension values must be valid CloudEvents strings, booleans, or signed 32-bit integers, not objects, arrays, null, or non-integral numbers",
                )
            )


def _add_causality_issues(
    event: Mapping[str, Any], contract: Contract, issues: list[ValidationIssue]
) -> None:
    if not _valid_uuid_syntax(event.get("id"), contract.uuid_pattern):
        return
    if not _valid_uuid_syntax(event.get("correlationid"), contract.uuid_pattern):
        return

    if "causationid" not in event:
        if not _same_uuid(event["correlationid"], event["id"]):
            issues.append(
                ValidationIssue(
                    "correlationid-not-root-id",
                    "a root event without causationid must use its own id as correlationid",
                )
            )
        return

    if _valid_uuid_syntax(event["causationid"], contract.uuid_pattern) and _same_uuid(
        event["correlationid"], event["id"]
    ):
        issues.append(
            ValidationIssue(
                "caused-correlationid-is-self",
                "a caused event cannot use its own id as correlationid because correlationid must identify the root event",
            )
        )


def _add_type_registry_and_payload_issues(
    event: Mapping[str, Any], contract: Contract, issues: list[ValidationIssue]
) -> None:
    event_type = event.get("type")
    dataschema = event.get("dataschema")
    type_is_valid = (
        isinstance(event_type, str) and contract.type_pattern.fullmatch(event_type) is not None
    )
    dataschema_is_valid = (
        isinstance(dataschema, str)
        and contract.dataschema_pattern.fullmatch(dataschema) is not None
    )

    entry: RegistryEntry | None = None
    if type_is_valid:
        entry = contract.registry_entries.get(event_type)
        if entry is None:
            issues.append(
                ValidationIssue(
                    "unregistered-event-type",
                    f"event type {event_type} is not registered in the event-type registry",
                )
            )

    if type_is_valid and dataschema_is_valid:
        expected_dataschema = derived_dataschema(event_type)
        if dataschema != expected_dataschema:
            issues.append(
                ValidationIssue(
                    "type-dataschema-mismatch",
                    f"dataschema {dataschema} does not exactly match {expected_dataschema} derived from type {event_type}",
                )
            )
        elif entry is not None and entry.dataschema != dataschema:
            issues.append(
                ValidationIssue(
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
            ValidationIssue(
                code,
                f"payload for {event_type} violates {entry.dataschema} at {_schema_error_message(error)}",
            )
        )


def _add_envelope_schema_backstop_issues(
    event: Mapping[str, Any], contract: Contract, issues: list[ValidationIssue]
) -> None:
    schema_errors = sorted(
        contract.envelope_validator.iter_errors(event),
        key=lambda error: list(error.absolute_path),
    )
    for error in schema_errors:
        issues.append(
            ValidationIssue(
                "envelope-schema-violation",
                f"base envelope schema violation at {_schema_error_message(error)}",
            )
        )


def non_string_member_name_issues(document: Any) -> list[ValidationIssue]:
    """Return a coded failure for every non-string object member name in the document.

    JSON object member names are always strings. A Python dict handed to
    validation programmatically may nevertheless carry non-string keys (ints,
    None, ...), in which case the document is not a JSON object graph at all.
    Validation reports these machine-readable failures instead of crashing
    inside downstream name or schema checks.
    """
    issues: list[ValidationIssue] = []

    def child_path(parent_path: str, key: str) -> str:
        return f"{parent_path}[{json.dumps(key, ensure_ascii=False)}]"

    def visit(value: Any, object_path: str) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if not isinstance(key, str):
                    issues.append(
                        ValidationIssue(
                            "non-string-object-member-name",
                            f"object member name {key!r} at object path {object_path} is not a string; JSON object member names are always strings",
                        )
                    )
                    visit(child, f"{object_path}[<non-string-name>]")
                else:
                    visit(child, child_path(object_path, key))
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, f"{object_path}[{index}]")

    visit(document, "$")
    return issues


def validate_event_document(document: Any, contract: Contract) -> list[ValidationIssue]:
    """Validate an already-parsed event document against the loaded contract."""
    if not isinstance(document, dict):
        return [
            ValidationIssue("event-not-object", "event JSON document must be an object")
        ]

    non_string_names = non_string_member_name_issues(document)
    if non_string_names:
        return non_string_names

    issues: list[ValidationIssue] = []
    issues.extend(duplicate_member_issues(document))
    issues.extend(unpaired_surrogate_issues(document))
    _add_extension_issues(document, issues)
    _add_required_and_format_issues(document, contract, issues)
    _add_causality_issues(document, contract, issues)
    _add_type_registry_and_payload_issues(document, contract, issues)
    _add_envelope_schema_backstop_issues(document, contract, issues)
    return issues


def validate_event(
    document: Any, *, contract: Contract | None = None
) -> list[ValidationIssue]:
    """Validate an event against the factory event contract.

    `document` may be raw JSON text (``str`` or ``bytes``) or an
    already-parsed ``dict``. Raw text input enables duplicate JSON object
    member detection anywhere in the document; an already-parsed ``dict``
    cannot carry duplicates because Python dictionaries cannot retain them.
    Any input that does not represent a JSON object produces the
    machine-readable ``event-not-object`` failure rather than an exception.

    Returns the list of validation issues. An empty list means the event is
    valid. Every failure is explicit and machine-readable through
    ``ValidationIssue.code`` with a human-readable ``ValidationIssue.message``;
    validation never silently passes.

    When `contract` is omitted, the cached default contract is loaded from the
    repository copy of `contracts/events/`.
    """
    if contract is None:
        contract = Contract.load()

    if isinstance(document, (str, bytes)):
        parsed, parse_issue = parse_event_document(document)
        if parse_issue is not None:
            return [parse_issue]
        document = parsed

    return validate_event_document(document, contract)
