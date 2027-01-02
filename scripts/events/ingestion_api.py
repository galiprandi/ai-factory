#!/usr/bin/env python3
"""Minimal MP-05 HTTP ingestion API for ``pitch.approved`` events.

The API intentionally exposes exactly one domain-specific operation:

``POST /v1/pitch-approvals``

The HTTP layer uses only the Python standard library. It parses and bounds the
request, composes the actor URN from the declared suffix, constructs the
``ai_factory.pitch.approved.v1`` event through the reusable SDK, validates the
complete event through the canonical contract artifacts loaded by the SDK, and
publishes through the validating SDK publisher. Payload and event-contract
validation are never reimplemented in this module.

This is local laboratory tooling: there is deliberately no authentication or
TLS in v1. The default bind address is localhost. The publish target is
configurable at startup and defaults to the operational events topic.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Callable

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from ai_factory_events import (  # noqa: E402
    ALLOWED_PUBLISH_TOPICS,
    DEFAULT_PUBLISH_TOPIC,
    Contract,
    EventPublishError,
    EventPublisher,
    EventValidationError,
    ValidationIssue,
    construct_event,
    validate_event,
)
from ai_factory_events.errors import ConfigurationError, ContractError  # noqa: E402

ENDPOINT_PATH = "/v1/pitch-approvals"
PITCH_APPROVED_TYPE = "ai_factory.pitch.approved.v1"
WORK_REGISTERED_TYPE = "ai_factory.reactor.work_registered.v1"
API_SOURCE = "urn:ai-factory:producer:ingestion-api"
ACTOR_URN_PREFIX = "urn:ai-factory:actor:"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 18080
DEFAULT_DELIVERY_TIMEOUT_MS = 5000
DEFAULT_MAX_REQUEST_BYTES = 1024 * 1024
OVERSIZED_DRAIN_GRACE_BYTES = 64 * 1024

REQUEST_FIELDS = frozenset({"actor", "title", "pitch_text"})
PAYLOAD_FIELDS = ("title", "pitch_text")


class RequestInputError(Exception):
    """A malformed HTTP ingestion request that must fail before publishing."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 400,
        details: dict[str, Any] | None = None,
    ):
        self.code = code
        self.message = message
        self.status = status
        self.details = details
        super().__init__(f"{code}: {message}")


class PitchApprovalValidationError(Exception):
    """The constructed pitch.approved event failed SDK contract validation."""

    def __init__(self, issues: list[ValidationIssue]):
        self.issues = list(issues)
        super().__init__(
            "pitch.approved validation failed: "
            + ", ".join(issue.code for issue in self.issues)
        )


class DuplicateRequestMember(ValueError):
    """Strict JSON parse failure for a duplicate request object member."""

    def __init__(self, key: str):
        self.key = key
        super().__init__(f"duplicate JSON object member {key!r}")


@dataclass(frozen=True)
class IngestionOutcome:
    """The exact event and broker delivery metadata for one acknowledged write."""

    event: dict[str, Any]
    delivery: Any


PublisherFactory = Callable[..., Any]


def reject_nonstandard_json_constant(constant: str) -> None:
    raise ValueError(f"non-standard JSON numeric constant {constant} is not valid JSON")


def object_without_duplicate_members(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateRequestMember(key)
        result[key] = value
    return result


def parse_request_json(raw: bytes) -> dict[str, Any]:
    """Parse the bounded request body strictly as one duplicate-free JSON object."""

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise RequestInputError(
            "request-json-malformed",
            f"request body is not valid UTF-8: {error}",
        ) from error

    try:
        document = json.loads(
            text,
            parse_constant=reject_nonstandard_json_constant,
            object_pairs_hook=object_without_duplicate_members,
        )
    except DuplicateRequestMember as error:
        raise RequestInputError(
            "request-duplicate-member",
            f"request body contains duplicate JSON object member {error.key!r}",
        ) from error
    except json.JSONDecodeError as error:
        raise RequestInputError(
            "request-json-malformed",
            f"request body is not valid JSON at line {error.lineno}, column {error.colno}: {error.msg}",
        ) from error
    except (ValueError, RecursionError) as error:
        raise RequestInputError(
            "request-json-malformed",
            f"request body is not valid strict JSON: {error}",
        ) from error

    if not isinstance(document, dict):
        raise RequestInputError(
            "request-json-not-object",
            "request body must be exactly one JSON object",
        )
    return document


def parse_content_length_value(raw_length: str, max_request_bytes: int) -> int:
    """Parse one Content-Length header value deterministically or fail with 4xx.

    ``str.isdigit()`` is Unicode-aware, so non-ASCII digits such as U+00B2
    (superscript two) pass a naive digit guard and then crash ``int()``; ASCII
    digit strings beyond the interpreter integer-string conversion digit limit
    (~4300 digits) crash it as well. Both outcomes are garbage or absurd input
    and must produce machine-readable 4xx failures, never an HTTP 500. ASCII
    digit strings are therefore the only accepted syntax, and conversion
    failure is mapped deterministically onto the oversized-body outcome
    because a digit string that long necessarily represents a value beyond
    any usable configured request size limit.
    """

    if not raw_length.isascii() or not raw_length.isdigit():
        raise RequestInputError(
            "content-length-invalid",
            "Content-Length must be a non-negative decimal integer using ASCII digits 0-9",
        )
    try:
        return int(raw_length, 10)
    except ValueError:
        # After the ASCII digit guard, int() can only fail because the digit
        # string exceeds the interpreter conversion digit limit. Such a value
        # is astronomically larger than any usable configured request size
        # limit, so the deterministic outcome is the oversized-body failure.
        raise RequestInputError(
            "request-body-too-large",
            f"request body exceeds the configured limit of {max_request_bytes} bytes",
            status=413,
            details={"limitBytes": max_request_bytes},
        )


def content_type_is_json(content_type: str) -> bool:
    """Return whether a Content-Type value is strict JSON with optional UTF-8 charset."""

    parts = [part.strip() for part in content_type.split(";")]
    if parts[0].lower() != "application/json":
        return False
    for parameter in parts[1:]:
        if parameter.lower() not in {"charset=utf-8", 'charset="utf-8"'}:
            return False
    return True


def validate_request_shape(document: dict[str, Any]) -> str:
    """Validate endpoint-specific request shape and return the actor suffix.

    This checks only the transport-level wrapper that cannot be checked by the
    event contract: unknown request members and the presence/type of the actor
    suffix. ``title`` and ``pitch_text`` are deliberately left to SDK payload
    validation, including presence, type, and non-empty constraints.
    """

    unknown_fields = sorted(set(document) - REQUEST_FIELDS)
    if unknown_fields:
        raise RequestInputError(
            "request-unknown-field",
            "request object contains unknown field(s): " + ", ".join(unknown_fields),
            details={"unknownFields": unknown_fields},
        )

    if "actor" not in document:
        raise RequestInputError(
            "request-actor-missing",
            "request object must contain actor as the suffix after urn:ai-factory:actor:",
        )
    actor_suffix = document["actor"]
    if not isinstance(actor_suffix, str):
        raise RequestInputError(
            "request-actor-invalid",
            "actor must be a string containing only the suffix after urn:ai-factory:actor:",
        )
    if actor_suffix.startswith(ACTOR_URN_PREFIX):
        raise RequestInputError(
            "request-actor-invalid",
            "actor must be only the suffix after urn:ai-factory:actor:; do not pass the full URN",
        )
    return actor_suffix


def default_publisher_factory(
    *, topic: str, delivery_timeout_ms: int, contract: Contract
) -> EventPublisher:
    """Create the real validating SDK publisher used outside tests."""

    return EventPublisher(
        topic=topic,
        delivery_timeout_ms=delivery_timeout_ms,
        contract=contract,
        client_id="ai-factory-ingestion-api-publisher",
    )


def ingest_pitch_approved(
    document: dict[str, Any],
    *,
    publish_topic: str = DEFAULT_PUBLISH_TOPIC,
    delivery_timeout_ms: int = DEFAULT_DELIVERY_TIMEOUT_MS,
    contract: Contract | None = None,
    publisher_factory: PublisherFactory | None = None,
) -> IngestionOutcome:
    """Validate and publish exactly one pitch.approved event through the SDK.

    Payload field presence/type/non-emptiness, actor URN shape, envelope rules,
    registry lookup, and schema linkage are all validated by the canonical SDK
    contract path. Validation completes before publisher construction, so a
    validation-failing request neither requires broker configuration nor makes
    any broker write attempt.
    """

    if publish_topic not in ALLOWED_PUBLISH_TOPICS:
        raise ConfigurationError(
            f"ingestion API publish target {publish_topic!r} is not an approved factory publish topic"
        )

    actor_suffix = validate_request_shape(document)
    payload = {
        field: document[field] for field in PAYLOAD_FIELDS if field in document
    }
    # The single enforced intake path is reactor registration: direct
    # pitch.approved publication bypasses the gatekeeper chain AND all
    # dependency/concurrency enforcement. The API therefore registers the
    # work instead; the reactor publishes intake.submitted after release
    # selection. Routing is derived mechanically from the pitch text's
    # routing frontmatter — never guessed.
    from ai_factory_runtime.routing import RoutingBlockError, parse_routing_block

    pitch_text = payload.get("pitch_text")
    routing = None
    routing_error: str | None = None
    if isinstance(pitch_text, str) and pitch_text.strip():
        try:
            routing = parse_routing_block(pitch_text)
        except RoutingBlockError as error:
            routing_error = str(error)
    if routing is None and isinstance(pitch_text, str) and pitch_text.strip():
        # Loud failure: submitting unrouted text through the enforced intake
        # path is impossible — registration requires machine-readable routing
        # frontmatter, and silent fallback to an unenforced fact type is
        # exactly the bypass this API must not perform.
        raise RequestInputError(
            "request-pitch-unrouted",
            "pitch_text carries no valid routing frontmatter block "
            "(---\\ntarget_repository: owner/repo\\nbase_branch: main\\n---); "
            "registration is the single enforced intake path and requires explicit routing"
            + (f": {routing_error}" if routing_error else ""),
            status=422,
        )
    # Missing/empty/mistyped pitch_text (no routing derivable): construct the
    # registration payload shape anyway so canonical SDK payload validation
    # reports the exact field failure codes — never publish anything.
    registration_payload = {
        "title": payload.get("title"),
        "work_text": pitch_text,
        "target_repository": routing.target_repository if routing else None,
        "base_branch": routing.base_branch if routing else None,
        "dependencies": [],
    }
    payload = {
        key: value for key, value in registration_payload.items() if value is not None
    }
    event = construct_event(
        type=WORK_REGISTERED_TYPE,
        source=API_SOURCE,
        actor=ACTOR_URN_PREFIX + actor_suffix,
        data=payload,
    )

    loaded_contract = contract if contract is not None else Contract.load()
    issues = validate_event(event, contract=loaded_contract)
    if issues:
        raise PitchApprovalValidationError(issues)

    factory = publisher_factory or default_publisher_factory
    publisher = factory(
        topic=publish_topic,
        delivery_timeout_ms=delivery_timeout_ms,
        contract=loaded_contract,
    )
    try:
        delivery = publisher.publish(event)
    finally:
        close = getattr(publisher, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass
    return IngestionOutcome(event=event, delivery=delivery)


def validation_payload(issues: list[ValidationIssue] | tuple[ValidationIssue, ...]) -> dict[str, Any]:
    return {
        "status": "invalid",
        "failureCodes": [issue.code for issue in issues],
        "failures": [
            {"code": issue.code, "message": issue.message} for issue in issues
        ],
    }


def error_document(
    code: str, message: str, *, details: dict[str, Any] | None = None
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    return {"status": "error", "published": False, "error": error}


def validation_failure_document(
    issues: list[ValidationIssue] | tuple[ValidationIssue, ...]
) -> dict[str, Any]:
    return {
        "status": "invalid",
        "published": False,
        "validation": validation_payload(issues),
    }


def success_document(outcome: IngestionOutcome) -> dict[str, Any]:
    event = outcome.event
    delivery = outcome.delivery
    return {
        "status": "published",
        "published": True,
        "event": {
            "id": event["id"],
            "correlationid": event["correlationid"],
            "type": event["type"],
            "source": event["source"],
            "actor": event["actor"],
        },
        "delivery": {
            "topic": delivery.topic,
            "partition": delivery.partition,
            "offset": delivery.offset,
        },
    }


class PitchApprovalHTTPServer(HTTPServer):
    """Single-threaded HTTP server carrying explicit MP-05 startup configuration."""

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_class: type[BaseHTTPRequestHandler],
        *,
        publish_topic: str = DEFAULT_PUBLISH_TOPIC,
        delivery_timeout_ms: int = DEFAULT_DELIVERY_TIMEOUT_MS,
        contract: Contract | None = None,
        publisher_factory: PublisherFactory | None = None,
        max_request_bytes: int = DEFAULT_MAX_REQUEST_BYTES,
    ):
        if publish_topic not in ALLOWED_PUBLISH_TOPICS:
            raise ConfigurationError(
                f"ingestion API publish target {publish_topic!r} is not an approved factory publish topic"
            )
        if not isinstance(delivery_timeout_ms, int) or delivery_timeout_ms <= 0:
            raise ConfigurationError(
                f"delivery_timeout_ms must be a positive integer, got {delivery_timeout_ms!r}"
            )
        if not isinstance(max_request_bytes, int) or max_request_bytes <= 0:
            raise ConfigurationError(
                f"max_request_bytes must be a positive integer, got {max_request_bytes!r}"
            )
        self.publish_topic = publish_topic
        self.delivery_timeout_ms = delivery_timeout_ms
        self.contract = contract
        self.publisher_factory = publisher_factory
        self.max_request_bytes = max_request_bytes
        super().__init__(server_address, handler_class)


class PitchApprovalRequestHandler(BaseHTTPRequestHandler):
    """HTTP adapter for the single pitch.approved ingestion operation."""

    server_version = "AIFactoryPitchIngestion/1.0"
    protocol_version = "HTTP/1.1"

    @property
    def ingestion_server(self) -> PitchApprovalHTTPServer:
        return self.server  # type: ignore[return-value]

    def write_json(self, status: int, document: dict[str, Any]) -> None:
        body_text = json.dumps(
            document,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        try:
            body = body_text.encode("utf-8")
        except UnicodeEncodeError:
            # Failure documents can echo attacker-controlled input containing
            # unpaired surrogate code points, which UTF-8 cannot encode.
            # ASCII escaping keeps even those failure responses machine-
            # readable JSON instead of dropping the connection; validated
            # success documents never contain surrogates and always take the
            # exact UTF-8 path above.
            body = json.dumps(
                document,
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionError):
            pass

    def write_error(
        self,
        status: int,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.write_json(status, error_document(code, message, details=details))

    def write_validation_failure(
        self, issues: list[ValidationIssue] | tuple[ValidationIssue, ...]
    ) -> None:
        self.write_json(422, validation_failure_document(issues))

    def discard_body_bytes(self, length: int) -> None:
        """Best-effort discard of a small oversized body before the error response.

        Discarding is transport hygiene only: the bytes are never parsed or
        validated. It prevents a close-with-unread-data TCP reset for boundary
        oversized requests while preserving the strict processing limit.
        """

        remaining = length
        while remaining > 0:
            chunk = self.rfile.read(min(65536, remaining))
            if not chunk:
                break
            remaining -= len(chunk)

    def read_bounded_body(self) -> bytes:
        if self.headers.get("Transfer-Encoding") is not None:
            raise RequestInputError(
                "request-transfer-encoding-unsupported",
                "Transfer-Encoding is not supported; send a bounded request with exactly one Content-Length header",
            )

        content_lengths = self.headers.get_all("Content-Length") or []
        if len(content_lengths) != 1:
            raise RequestInputError(
                "content-length-invalid",
                "exactly one Content-Length header is required",
                status=411,
            )
        raw_length = content_lengths[0].strip()
        length = parse_content_length_value(
            raw_length, self.ingestion_server.max_request_bytes
        )
        if length > self.ingestion_server.max_request_bytes:
            drain_limit = (
                self.ingestion_server.max_request_bytes + OVERSIZED_DRAIN_GRACE_BYTES
            )
            if length <= drain_limit:
                try:
                    self.discard_body_bytes(length)
                except (ConnectionError, OSError):
                    pass
            raise RequestInputError(
                "request-body-too-large",
                f"request body exceeds the configured limit of {self.ingestion_server.max_request_bytes} bytes",
                status=413,
                details={"limitBytes": self.ingestion_server.max_request_bytes},
            )
        if length == 0:
            raise RequestInputError(
                "request-body-empty",
                "request body must contain one JSON object",
            )

        try:
            body = self.rfile.read(length)
        except (ConnectionError, OSError) as error:
            raise RequestInputError(
                "request-body-unreadable",
                f"request body could not be read completely: {type(error).__name__}: {error}",
            ) from error
        if len(body) != length:
            raise RequestInputError(
                "request-body-truncated",
                f"request body ended after {len(body)} byte(s), before the declared Content-Length of {length}",
            )

        # The body is consumed before content-type rejection so an error
        # response cannot be mistaken for the next pipelined request. Oversized
        # bodies are the sole exception: they are rejected before consumption
        # and the one-request-per-connection response is closed immediately.
        content_type = self.headers.get("Content-Type")
        if content_type is None:
            raise RequestInputError(
                "content-type-missing",
                "Content-Type must be application/json",
                status=415,
            )
        if not content_type_is_json(content_type):
            raise RequestInputError(
                "content-type-unsupported",
                "Content-Type must be application/json (optionally with charset=utf-8)",
                status=415,
            )
        return body

    def handle_pitch_approval_post(self) -> None:
        raw = self.read_bounded_body()
        document = parse_request_json(raw)
        outcome = ingest_pitch_approved(
            document,
            publish_topic=self.ingestion_server.publish_topic,
            delivery_timeout_ms=self.ingestion_server.delivery_timeout_ms,
            contract=self.ingestion_server.contract,
            publisher_factory=self.ingestion_server.publisher_factory,
        )
        self.write_json(201, success_document(outcome))

    def do_POST(self) -> None:  # noqa: N802 - stdlib handler API name
        if self.path != ENDPOINT_PATH:
            self.write_error(
                404,
                "endpoint-not-found",
                f"unknown endpoint; the only ingestion operation is POST {ENDPOINT_PATH}",
            )
            return
        try:
            self.handle_pitch_approval_post()
        except RequestInputError as failure:
            self.write_error(
                failure.status,
                failure.code,
                failure.message,
                details=failure.details,
            )
        except PitchApprovalValidationError as failure:
            self.write_validation_failure(failure.issues)
        except EventValidationError as failure:
            # The SDK publisher validates again internally. This branch keeps
            # even an impossible post-validation regression machine-readable.
            self.write_validation_failure(failure.issues)
        except ConfigurationError as error:
            self.write_error(500, "broker-configuration-error", str(error))
        except ContractError as error:
            self.write_error(500, "contract-configuration-error", str(error))
        except EventPublishError as error:
            self.write_error(503, "event-publish-failed", str(error))
        except Exception as error:
            self.write_error(
                500,
                "internal-error",
                f"unexpected ingestion API failure: {type(error).__name__}: {error}",
            )

    def method_not_allowed(self) -> None:
        self.write_error(
            405,
            "method-not-allowed",
            f"method not allowed; use POST {ENDPOINT_PATH}",
        )

    def do_GET(self) -> None:  # noqa: N802
        self.method_not_allowed()

    def do_PUT(self) -> None:  # noqa: N802
        self.method_not_allowed()

    def do_PATCH(self) -> None:  # noqa: N802
        self.method_not_allowed()

    def do_DELETE(self) -> None:  # noqa: N802
        self.method_not_allowed()

    def do_HEAD(self) -> None:  # noqa: N802
        self.method_not_allowed()

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.method_not_allowed()


def create_ingestion_server(
    *,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    publish_topic: str = DEFAULT_PUBLISH_TOPIC,
    delivery_timeout_ms: int = DEFAULT_DELIVERY_TIMEOUT_MS,
    contract: Contract | None = None,
    publisher_factory: PublisherFactory | None = None,
    max_request_bytes: int = DEFAULT_MAX_REQUEST_BYTES,
) -> PitchApprovalHTTPServer:
    """Construct the configured single-threaded localhost-first ingestion server."""

    if not isinstance(port, int) or port < 0 or port > 65535:
        raise ConfigurationError(f"port must be between 0 and 65535, got {port!r}")
    if not isinstance(host, str) or host == "":
        raise ConfigurationError("host must be a non-empty string")
    return PitchApprovalHTTPServer(
        (host, port),
        PitchApprovalRequestHandler,
        publish_topic=publish_topic,
        delivery_timeout_ms=delivery_timeout_ms,
        contract=contract,
        publisher_factory=publisher_factory,
        max_request_bytes=max_request_bytes,
    )


def network_port(value: str) -> int:
    try:
        parsed = int(value, 10)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"expected a TCP port number, got {value!r}") from error
    if parsed < 0 or parsed > 65535:
        raise argparse.ArgumentTypeError(f"expected a TCP port between 0 and 65535, got {value!r}")
    return parsed


def positive_integer(value: str) -> int:
    try:
        parsed = int(value, 10)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"expected a positive integer, got {value!r}") from error
    if parsed <= 0:
        raise argparse.ArgumentTypeError(f"expected a positive integer, got {value!r}")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ingestion-api",
        description=(
            "Run the minimal local MP-05 pitch.approved ingestion API. "
            "No authentication or TLS exists in the v1 laboratory posture."
        ),
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"bind host (default: {DEFAULT_HOST}, localhost-only posture)",
    )
    parser.add_argument(
        "--port",
        type=network_port,
        default=DEFAULT_PORT,
        help=f"bind port; 0 selects an ephemeral port (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--topic",
        choices=sorted(ALLOWED_PUBLISH_TOPICS),
        default=DEFAULT_PUBLISH_TOPIC,
        help=(
            "publish target topic (default: %(default)s; use ai-factory.smoke.v1 "
            "explicitly for repeatable mechanical evidence)"
        ),
    )
    parser.add_argument(
        "--delivery-timeout-ms",
        type=positive_integer,
        default=DEFAULT_DELIVERY_TIMEOUT_MS,
        help=(
            "Kafka delivery timeout in milliseconds passed to the SDK publisher "
            f"(default: {DEFAULT_DELIVERY_TIMEOUT_MS})"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        server = create_ingestion_server(
            host=args.host,
            port=args.port,
            publish_topic=args.topic,
            delivery_timeout_ms=args.delivery_timeout_ms,
        )
    except (ConfigurationError, OSError) as error:
        print(f"ingestion-api: error: cannot start server: {error}", file=sys.stderr)
        return 2

    bound_host, bound_port = server.server_address[:2]
    print(
        json.dumps(
            {
                "status": "listening",
                "endpoint": ENDPOINT_PATH,
                "host": bound_host,
                "port": bound_port,
                "publishTopic": server.publish_topic,
                "deliveryTimeoutMs": server.delivery_timeout_ms,
                "maxRequestBytes": server.max_request_bytes,
                "authentication": "none-v1-laboratory-posture",
            },
            sort_keys=True,
            separators=(",", ":"),
        ),
        flush=True,
    )
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        print("ingestion-api: interrupted by operator", file=sys.stderr)
        return 130
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
