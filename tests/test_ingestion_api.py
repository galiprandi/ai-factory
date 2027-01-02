"""Offline tests for the MP-05 pitch.approved ingestion API core.

These tests exercise request parsing, endpoint-specific shape checks, SDK
construction/validation wiring, response shapes, and publisher configuration
without creating sockets or Kafka clients. The publisher boundary is a
standard-library test double. No network access is required or used.
"""

from __future__ import annotations

import json
import os
import sys
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPOSITORY_ROOT / "scripts" / "events"))

import ingestion_api  # noqa: E402
from ai_factory_events import Contract  # noqa: E402
from ai_factory_events.errors import ConfigurationError  # noqa: E402
from ai_factory_events.publishing import BOOTSTRAP_SERVERS_ENV  # noqa: E402

SMOKE_TOPIC = "ai-factory.smoke.v1"
EVENTS_TOPIC = "ai-factory.events.v1"


ROUTED_PITCH_TEXT = (
    "---\ntarget_repository: example/repo\nbase_branch: main\n---\n\n"
    "# Approved pitch: offline test\n\nThis is offline test payload text.\n"
)


def valid_request() -> dict:
    return {
        "actor": "human.german",
        "title": "MP-05 offline test pitch",
        "pitch_text": ROUTED_PITCH_TEXT,
    }


class FakePublisher:
    def __init__(self, delivery_topic: str = SMOKE_TOPIC):
        self.delivery_topic = delivery_topic
        self.published_events = []
        self.close_calls = 0

    def publish(self, event):
        self.published_events.append(event)
        return SimpleNamespace(topic=self.delivery_topic, partition=0, offset=123)

    def close(self):
        self.close_calls += 1


class FakePublisherFactory:
    def __init__(self, publisher: FakePublisher | None = None):
        self.publisher = publisher or FakePublisher()
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return self.publisher


def ingest(document: dict, factory: FakePublisherFactory | None = None, **overrides):
    return ingestion_api.ingest_pitch_approved(
        document,
        publish_topic=overrides.pop("publish_topic", SMOKE_TOPIC),
        delivery_timeout_ms=overrides.pop("delivery_timeout_ms", 250),
        publisher_factory=(factory or FakePublisherFactory()),
        **overrides,
    )


class SuccessfulIngestionTest(unittest.TestCase):
    def test_valid_request_constructs_root_pitch_event_and_publishes_through_sdk_boundary(self):
        factory = FakePublisherFactory()
        outcome = ingest(valid_request(), factory)

        self.assertEqual(len(factory.publisher.published_events), 1)
        event = factory.publisher.published_events[0]
        self.assertIs(event, outcome.event)
        # The ingestion API registers work with the reactor — the single
        # enforced intake path — never publishing bypassing pitch.approved facts.
        self.assertEqual(event["type"], ingestion_api.WORK_REGISTERED_TYPE)
        self.assertEqual(event["source"], ingestion_api.API_SOURCE)
        self.assertEqual(event["actor"], "urn:ai-factory:actor:human.german")
        self.assertEqual(uuid.UUID(event["id"]).hex, uuid.UUID(event["correlationid"]).hex)
        self.assertEqual(event["correlationid"], event["id"])
        self.assertNotIn("causationid", event)
        self.assertEqual(
            event["data"],
            {
                "title": valid_request()["title"],
                "work_text": valid_request()["pitch_text"],
                "target_repository": "example/repo",
                "base_branch": "main",
                "dependencies": [],
            },
        )

        self.assertEqual(len(factory.calls), 1)
        self.assertEqual(factory.calls[0]["topic"], SMOKE_TOPIC)
        self.assertEqual(factory.calls[0]["delivery_timeout_ms"], 250)
        self.assertIsInstance(factory.calls[0]["contract"], Contract)
        self.assertEqual(factory.publisher.close_calls, 1)
        self.assertEqual(outcome.delivery.offset, 123)

    def test_success_response_contains_required_event_and_delivery_metadata(self):
        outcome = ingest(valid_request(), FakePublisherFactory())
        document = ingestion_api.success_document(outcome)
        self.assertTrue(document["published"])
        self.assertEqual(document["status"], "published")
        self.assertEqual(document["event"]["id"], outcome.event["id"])
        self.assertEqual(document["event"]["correlationid"], outcome.event["correlationid"])
        self.assertEqual(document["event"]["type"], ingestion_api.WORK_REGISTERED_TYPE)
        self.assertEqual(document["delivery"]["topic"], SMOKE_TOPIC)
        self.assertEqual(document["delivery"]["partition"], 0)
        self.assertEqual(document["delivery"]["offset"], 123)

    def test_default_publish_topic_is_operational_events_topic(self):
        factory = FakePublisherFactory()
        ingestion_api.ingest_pitch_approved(
            valid_request(),
            delivery_timeout_ms=250,
            publisher_factory=factory,
        )
        self.assertEqual(factory.calls[0]["topic"], EVENTS_TOPIC)


class PayloadValidationThroughSdkTest(unittest.TestCase):
    def assert_payload_rejected_before_publish(self, mutate, expected_code="payload-schema-violation"):
        request = valid_request()
        mutate(request)
        factory = FakePublisherFactory()
        with self.assertRaises(ingestion_api.PitchApprovalValidationError) as context:
            ingest(request, factory)
        self.assertIn(expected_code, [issue.code for issue in context.exception.issues])
        self.assertEqual(factory.calls, [])
        self.assertEqual(factory.publisher.published_events, [])

    def test_missing_title_rejected_by_sdk_payload_schema_before_publish(self):
        self.assert_payload_rejected_before_publish(lambda request: request.pop("title"))

    def test_missing_pitch_text_rejected_by_sdk_payload_schema_before_publish(self):
        self.assert_payload_rejected_before_publish(lambda request: request.pop("pitch_text"))

    def test_empty_title_rejected_by_sdk_payload_schema_before_publish(self):
        self.assert_payload_rejected_before_publish(lambda request: request.__setitem__("title", ""))

    def test_empty_pitch_text_rejected_by_sdk_payload_schema_before_publish(self):
        self.assert_payload_rejected_before_publish(lambda request: request.__setitem__("pitch_text", ""))

    def test_wrong_typed_title_rejected_by_sdk_payload_schema_before_publish(self):
        self.assert_payload_rejected_before_publish(lambda request: request.__setitem__("title", 42))

    def test_wrong_typed_pitch_text_rejected_by_sdk_payload_schema_before_publish(self):
        self.assert_payload_rejected_before_publish(lambda request: request.__setitem__("pitch_text", None))

    def test_validation_failure_document_carries_machine_readable_sdk_codes(self):
        request = valid_request()
        request["title"] = ""
        with self.assertRaises(ingestion_api.PitchApprovalValidationError) as context:
            ingest(request, FakePublisherFactory())
        document = ingestion_api.validation_failure_document(context.exception.issues)
        self.assertFalse(document["published"])
        self.assertEqual(document["validation"]["status"], "invalid")
        self.assertIn("payload-schema-violation", document["validation"]["failureCodes"])
        for failure in document["validation"]["failures"]:
            self.assertTrue(failure["code"])
            self.assertTrue(failure["message"])


class EndpointShapeTest(unittest.TestCase):
    def assert_request_input_rejected(self, request, expected_code):
        factory = FakePublisherFactory()
        with self.assertRaises(ingestion_api.RequestInputError) as context:
            ingest(request, factory)
        self.assertEqual(context.exception.code, expected_code)
        self.assertEqual(factory.calls, [])
        self.assertEqual(factory.publisher.published_events, [])

    def test_unknown_request_field_rejected_before_payload_construction(self):
        request = valid_request()
        request["unexpected"] = True
        self.assert_request_input_rejected(request, "request-unknown-field")

    def test_missing_actor_rejected_before_publish(self):
        request = valid_request()
        del request["actor"]
        self.assert_request_input_rejected(request, "request-actor-missing")

    def test_non_string_actor_rejected_before_publish(self):
        request = valid_request()
        request["actor"] = 42
        self.assert_request_input_rejected(request, "request-actor-invalid")

    def test_full_actor_urn_rejected_because_only_suffix_is_accepted(self):
        request = valid_request()
        request["actor"] = "urn:ai-factory:actor:human.german"
        self.assert_request_input_rejected(request, "request-actor-invalid")

    def test_malformed_actor_suffix_rejected_by_sdk_contract_before_publish(self):
        request = valid_request()
        request["actor"] = "Human German"
        factory = FakePublisherFactory()
        with self.assertRaises(ingestion_api.PitchApprovalValidationError) as context:
            ingest(request, factory)
        self.assertIn("actor-malformed", [issue.code for issue in context.exception.issues])
        self.assertEqual(factory.calls, [])

    def test_empty_actor_suffix_rejected_by_sdk_contract_before_publish(self):
        request = valid_request()
        request["actor"] = ""
        factory = FakePublisherFactory()
        with self.assertRaises(ingestion_api.PitchApprovalValidationError) as context:
            ingest(request, factory)
        self.assertIn("actor-malformed", [issue.code for issue in context.exception.issues])
        self.assertEqual(factory.calls, [])


class JsonParsingTest(unittest.TestCase):
    def test_valid_json_object_parses(self):
        self.assertEqual(ingestion_api.parse_request_json(b'{"actor":"human.german"}'), {"actor": "human.german"})

    def test_malformed_json_fails_closed(self):
        with self.assertRaises(ingestion_api.RequestInputError) as context:
            ingestion_api.parse_request_json(b"{not json")
        self.assertEqual(context.exception.code, "request-json-malformed")

    def test_invalid_utf8_fails_closed(self):
        with self.assertRaises(ingestion_api.RequestInputError) as context:
            ingestion_api.parse_request_json(b"\xff\xfe")
        self.assertEqual(context.exception.code, "request-json-malformed")

    def test_non_object_json_fails_closed(self):
        with self.assertRaises(ingestion_api.RequestInputError) as context:
            ingestion_api.parse_request_json(b"[]")
        self.assertEqual(context.exception.code, "request-json-not-object")

    def test_duplicate_member_fails_closed(self):
        with self.assertRaises(ingestion_api.RequestInputError) as context:
            ingestion_api.parse_request_json(b'{"actor":"a","actor":"b"}')
        self.assertEqual(context.exception.code, "request-duplicate-member")

    def test_nonstandard_numeric_constant_fails_closed(self):
        with self.assertRaises(ingestion_api.RequestInputError) as context:
            ingestion_api.parse_request_json(b'{"actor":"a","title":NaN}')
        self.assertEqual(context.exception.code, "request-json-malformed")


class ContentTypeTest(unittest.TestCase):
    def test_application_json_accepted(self):
        self.assertTrue(ingestion_api.content_type_is_json("application/json"))

    def test_utf8_charset_parameter_accepted(self):
        self.assertTrue(ingestion_api.content_type_is_json("application/json; charset=utf-8"))
        self.assertTrue(ingestion_api.content_type_is_json('application/json; charset="utf-8"'))

    def test_wrong_or_unknown_content_type_rejected(self):
        for value in (
            "text/plain",
            "application/octet-stream",
            "application/json; charset=utf-16",
            "application/json; garbage",
            "application/jsonx",
        ):
            with self.subTest(value=value):
                self.assertFalse(ingestion_api.content_type_is_json(value))


class ConfigurationAndFailureBoundaryTest(unittest.TestCase):
    def test_unapproved_publish_target_rejected_before_any_validation_or_publish(self):
        factory = FakePublisherFactory()
        with self.assertRaises(ConfigurationError):
            ingestion_api.ingest_pitch_approved(
                valid_request(),
                publish_topic="ai-factory.deadletter.v1",
                publisher_factory=factory,
            )
        self.assertEqual(factory.calls, [])

    def test_validation_failure_does_not_require_broker_configuration(self):
        request = valid_request()
        request["title"] = ""
        with mock.patch.dict(os.environ, {}, clear=True):
            os.environ.pop(BOOTSTRAP_SERVERS_ENV, None)
            with self.assertRaises(ingestion_api.PitchApprovalValidationError):
                ingestion_api.ingest_pitch_approved(request)

    def test_valid_request_with_missing_broker_configuration_fails_before_client_creation(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            os.environ.pop(BOOTSTRAP_SERVERS_ENV, None)
            with self.assertRaises(ConfigurationError) as context:
                ingestion_api.ingest_pitch_approved(valid_request(), delivery_timeout_ms=100)
        self.assertIn(BOOTSTRAP_SERVERS_ENV, str(context.exception))
        self.assertIn("No default bootstrap URL", str(context.exception))

    def test_error_document_is_machine_readable(self):
        document = ingestion_api.error_document(
            "example-code", "example message", details={"field": "value"}
        )
        self.assertFalse(document["published"])
        self.assertEqual(document["error"]["code"], "example-code")
        self.assertEqual(document["error"]["details"], {"field": "value"})
        json.dumps(document)  # response remains JSON serializable


class ContentLengthParsingTest(unittest.TestCase):
    """Garbage or absurd Content-Length values fail closed with 4xx, never 500."""

    def parse(self, raw):
        return ingestion_api.parse_content_length_value(raw, 1024 * 1024)

    def test_ascii_digit_value_parses(self):
        self.assertEqual(self.parse("42"), 42)
        self.assertEqual(self.parse("0"), 0)

    def test_unicode_digit_rejected_as_invalid_not_crash(self):
        # str.isdigit() is Unicode-aware: U+00B2 (superscript two) passes a
        # naive digit guard and then crashes int(). It must be a machine-
        # readable 400, never a 500.
        with self.assertRaises(ingestion_api.RequestInputError) as context:
            self.parse("\u00b2")
        self.assertEqual(context.exception.code, "content-length-invalid")
        self.assertEqual(context.exception.status, 400)

    def test_other_unicode_digits_rejected(self):
        for raw in ("\u0665", "\uff11", "12\u0665"):
            with self.subTest(raw=raw):
                with self.assertRaises(ingestion_api.RequestInputError) as context:
                    self.parse(raw)
                self.assertEqual(context.exception.code, "content-length-invalid")
                self.assertEqual(context.exception.status, 400)

    def test_non_digit_garbage_rejected(self):
        for raw in ("abc", "12x", "-5", "+5", "1.5", "", " 12"):
            with self.subTest(raw=raw):
                with self.assertRaises(ingestion_api.RequestInputError) as context:
                    self.parse(raw)
                self.assertEqual(context.exception.code, "content-length-invalid")

    def test_digit_string_beyond_int_conversion_limit_is_deterministic_413(self):
        # A 10000-digit ASCII digit string exceeds the interpreter integer-
        # string conversion digit limit (~4300 digits) and would crash int().
        # The value is astronomically beyond any usable request size limit, so
        # the deterministic outcome is the oversized-body failure, never a 500.
        with self.assertRaises(ingestion_api.RequestInputError) as context:
            self.parse("1" * 10000)
        self.assertEqual(context.exception.code, "request-body-too-large")
        self.assertEqual(context.exception.status, 413)

    def test_long_digit_string_within_conversion_limit_parses(self):
        self.assertEqual(self.parse("1" + "0" * 100), 10 ** 100)


class SurrogateSafeErrorRenderingTest(unittest.TestCase):
    def test_validation_failure_with_surrogate_input_is_machine_readable(self):
        request = valid_request()
        request["pitch_text"] = ROUTED_PITCH_TEXT.split("\n\n", 1)[0] + "\n\nbad \ud800 surrogate"
        factory = FakePublisherFactory()
        with self.assertRaises(ingestion_api.PitchApprovalValidationError) as context:
            ingest(request, factory)
        codes = [issue.code for issue in context.exception.issues]
        self.assertIn("document-string-unpaired-surrogate", codes)
        document = ingestion_api.validation_failure_document(context.exception.issues)
        self.assertIn("document-string-unpaired-surrogate", document["validation"]["failureCodes"])
        # nothing was published
        self.assertEqual(factory.publisher.published_events, [])

    def test_control_characters_and_noncharacters_in_payload_still_publish(self):
        request = valid_request()
        request["pitch_text"] = ROUTED_PITCH_TEXT.split("\n\n", 1)[0] + "\n\n# markdown\n\ntab\tbell\x07 noncharacter\uffff end\n"
        outcome = ingest(request, FakePublisherFactory())
        self.assertEqual(outcome.event["data"]["work_text"], request["pitch_text"])

    def test_paired_astral_characters_in_payload_publish(self):
        request = valid_request()
        request["pitch_text"] = ROUTED_PITCH_TEXT.split("\n\n", 1)[0] + "\n\nemoji \U0001f600 legitimate astral character"
        outcome = ingest(request, FakePublisherFactory())
        self.assertEqual(outcome.event["data"]["work_text"], request["pitch_text"])


if __name__ == "__main__":
    unittest.main()
