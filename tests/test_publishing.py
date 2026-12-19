"""Offline tests for the SDK publish capability group.

Every test in this module replaces the Kafka producer with a standard-library
``unittest.mock`` test double. No real Kafka client is ever created, so no
network access is required or used: these tests prove publish plumbing,
configuration explicitness, and failure semantics without a broker.
"""

from __future__ import annotations

import json
import os
import unittest
from unittest import mock

import ai_factory_events.publishing as publishing
from ai_factory_events import (
    CONTENT_TYPE_VALUE,
    EventPublisher,
    EventPublishError,
    EventValidationError,
    construct_event,
    serialize_event,
)
from ai_factory_events.errors import ConfigurationError

BOOTSTRAP_ENV = publishing.BOOTSTRAP_SERVERS_ENV
VALID_BOOTSTRAP = "lenovo.local:9092"


def valid_event() -> dict:
    return construct_event(
        type="ai_factory.contract_fixture.recorded.v1",
        source="urn:ai-factory:producer:sdk.test",
        actor="urn:ai-factory:actor:sdk.tester",
        data={"fixture_label": "fixture-publishing", "sequence_number": 1},
    )


def make_publisher(**kwargs) -> tuple[EventPublisher, mock.MagicMock]:
    """Build a publisher with a mocked Kafka producer, returning (publisher, producer_class_mock)."""
    with mock.patch.object(publishing, "Producer") as producer_class:
        publisher = EventPublisher(**kwargs)
    return publisher, producer_class


def instance_producer(producer_class: mock.MagicMock) -> mock.MagicMock:
    return producer_class.return_value


class BootstrapConfigurationTest(unittest.TestCase):
    def test_missing_bootstrap_servers_env_fails_clearly(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            os.environ.pop(BOOTSTRAP_ENV, None)
            with self.assertRaises(ConfigurationError) as context:
                EventPublisher()
        self.assertIn(BOOTSTRAP_ENV, str(context.exception))
        self.assertIn("No default bootstrap URL", str(context.exception))

    def test_empty_bootstrap_servers_env_fails_clearly(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: "   "}):
            with self.assertRaises(ConfigurationError):
                EventPublisher()

    def test_url_scheme_rejected(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: "kafka://lenovo.local:9092"}):
            with self.assertRaises(ConfigurationError) as context:
                EventPublisher()
        self.assertIn("without a URL scheme", str(context.exception))

    def test_whitespace_rejected(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: "lenovo.local:90 92"}):
            with self.assertRaises(ConfigurationError):
                EventPublisher()

    def test_missing_port_rejected(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: "lenovo.local"}):
            with self.assertRaises(ConfigurationError):
                EventPublisher()

    def test_port_out_of_range_rejected(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: "lenovo.local:70000"}):
            with self.assertRaises(ConfigurationError):
                EventPublisher()

    def test_empty_comma_entry_rejected(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: "lenovo.local:9092,,lenovo.local:9093"}):
            with self.assertRaises(ConfigurationError):
                EventPublisher()

    def test_comma_separated_list_accepted(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: "lenovo.local:9092,lenovo.local:9093"}):
            with mock.patch.object(publishing, "Producer"):
                publisher = EventPublisher()
        self.assertEqual(publisher.bootstrap_servers, ["lenovo.local:9092", "lenovo.local:9093"])


class TopicRestrictionTest(unittest.TestCase):
    def test_default_topic_is_operational_events(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: VALID_BOOTSTRAP}):
            with mock.patch.object(publishing, "Producer"):
                publisher = EventPublisher()
        self.assertEqual(publisher.topic, "ai-factory.events.v1")

    def test_smoke_topic_accepted_for_integration_evidence(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: VALID_BOOTSTRAP}):
            with mock.patch.object(publishing, "Producer"):
                publisher = EventPublisher(topic="ai-factory.smoke.v1")
        self.assertEqual(publisher.topic, "ai-factory.smoke.v1")

    def test_deadletter_topic_rejected(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: VALID_BOOTSTRAP}):
            with self.assertRaises(ConfigurationError):
                EventPublisher(topic="ai-factory.deadletter.v1")

    def test_unrelated_topic_rejected(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: VALID_BOOTSTRAP}):
            with self.assertRaises(ConfigurationError):
                EventPublisher(topic="ar.arcus.users.updated.v1")


class ExplicitProducerConfigurationTest(unittest.TestCase):
    def test_producer_config_is_explicit(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: VALID_BOOTSTRAP}):
            publisher, producer_class = make_publisher()

        # the constructor must receive exactly the explicit config dict
        (config,), _ = producer_class.call_args
        self.assertEqual(config["enable.idempotence"], True)
        self.assertEqual(config["acks"], "all")
        self.assertEqual(config["allow.auto.create.topics"], False)
        self.assertIn("delivery.timeout.ms", config)
        self.assertIsInstance(config["delivery.timeout.ms"], int)
        self.assertGreater(config["delivery.timeout.ms"], 0)
        self.assertEqual(config["bootstrap.servers"], VALID_BOOTSTRAP)
        # no transaction configuration may appear
        for key in config:
            self.assertNotIn("transactional", key)

    def test_delivery_timeout_is_configurable_and_explicit(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: VALID_BOOTSTRAP}):
            publisher, producer_class = make_publisher(delivery_timeout_ms=4321)
        (config,), _ = producer_class.call_args
        self.assertEqual(config["delivery.timeout.ms"], 4321)
        self.assertEqual(publisher.producer_config["delivery.timeout.ms"], 4321)

    def test_invalid_delivery_timeout_rejected(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: VALID_BOOTSTRAP}):
            with self.assertRaises(ConfigurationError):
                EventPublisher(delivery_timeout_ms=0)


class PublishValidationFirstTest(unittest.TestCase):
    def test_invalid_event_raises_validation_error_and_writes_nothing(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: VALID_BOOTSTRAP}):
            publisher, producer_class = make_publisher(topic="ai-factory.smoke.v1")
        producer = instance_producer(producer_class)

        event = valid_event()
        event["time"] = "0000-01-15T03:04:05Z"  # year-zero: invalid per factory profile

        with self.assertRaises(EventValidationError) as context:
            publisher.publish(event)

        self.assertIn("time-malformed", context.exception.codes)
        # not a single produce attempt may happen for an invalid event
        producer.produce.assert_not_called()
        producer.flush.assert_not_called()

    def test_validation_error_is_machine_readable(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: VALID_BOOTSTRAP}):
            publisher, producer_class = make_publisher(topic="ai-factory.smoke.v1")
        event = valid_event()
        del event["correlationid"]
        with self.assertRaises(EventValidationError) as context:
            publisher.publish(event)
        self.assertIn("required-correlationid-missing", context.exception.codes)
        for issue in context.exception.issues:
            self.assertTrue(issue.code)
            self.assertTrue(issue.message)

    def test_adjacent_surrogate_pair_fails_validation_before_serialization(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: VALID_BOOTSTRAP}):
            publisher, producer_class = make_publisher(topic="ai-factory.smoke.v1")
        producer = instance_producer(producer_class)
        event = valid_event()
        event["data"]["fixture_label"] = "fixture-x\ud83d\ude00y"

        with self.assertRaises(EventValidationError) as context:
            publisher.publish(event)

        self.assertIn("document-string-unpaired-surrogate", context.exception.codes)
        self.assertNotIn("UnicodeEncodeError", str(context.exception))
        producer.produce.assert_not_called()
        producer.flush.assert_not_called()


class PublishPlumbingTest(unittest.TestCase):
    def _publish_with_fake_delivery(self, delivery_error=None):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: VALID_BOOTSTRAP}):
            publisher, producer_class = make_publisher(
                topic="ai-factory.smoke.v1", delivery_timeout_ms=1000
            )
        producer = instance_producer(producer_class)

        fake_message = mock.MagicMock()
        fake_message.topic.return_value = "ai-factory.smoke.v1"
        fake_message.partition.return_value = 0
        fake_message.offset.return_value = 42

        def fake_produce(*args, **kwargs):
            callback = kwargs["on_delivery"]
            callback(delivery_error, fake_message)

        producer.produce.side_effect = fake_produce
        producer.flush.return_value = 0
        return publisher, producer

    def test_successful_publish_uses_exact_kafka_mapping(self):
        publisher, producer = self._publish_with_fake_delivery()
        event = valid_event()
        metadata = publisher.publish(event)

        self.assertEqual(metadata.topic, "ai-factory.smoke.v1")
        self.assertEqual(metadata.partition, 0)
        self.assertEqual(metadata.offset, 42)

        (_, kwargs) = producer.produce.call_args
        self.assertEqual(kwargs["topic"], "ai-factory.smoke.v1")
        self.assertEqual(kwargs["key"], event["correlationid"].encode("utf-8"))
        self.assertEqual(kwargs["value"], serialize_event(event))
        self.assertEqual(kwargs["headers"], {"content-type": CONTENT_TYPE_VALUE})
        self.assertEqual(
            kwargs["headers"]["content-type"],
            "application/cloudevents+json; charset=UTF-8",
        )

    def test_broker_delivery_error_produces_clear_failure(self):
        publisher, _producer = self._publish_with_fake_delivery(delivery_error="BROKER_ERROR")
        with self.assertRaises(EventPublishError) as context:
            publisher.publish(valid_event())
        self.assertIn("BROKER_ERROR", str(context.exception))

    def test_missing_acknowledgment_produces_clear_failure(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: VALID_BOOTSTRAP}):
            publisher, producer_class = make_publisher(
                topic="ai-factory.smoke.v1", delivery_timeout_ms=1000
            )
        producer = instance_producer(producer_class)
        producer.flush.return_value = 1  # message never acknowledged, still queued

        with self.assertRaises(EventPublishError) as context:
            publisher.publish(valid_event())
        self.assertIn("Timed out", str(context.exception))
        self.assertIn("must be treated as a failure", str(context.exception))

    def test_local_produce_error_produces_clear_failure(self):
        with mock.patch.dict(os.environ, {BOOTSTRAP_ENV: VALID_BOOTSTRAP}):
            publisher, producer_class = make_publisher(topic="ai-factory.smoke.v1")
        producer = instance_producer(producer_class)
        producer.produce.side_effect = BufferError("queue full")

        with self.assertRaises(EventPublishError) as context:
            publisher.publish(valid_event())
        self.assertIn("queue full", str(context.exception))

    def test_publish_accepts_raw_json_text(self):
        publisher, producer = self._publish_with_fake_delivery()
        event = valid_event()
        metadata = publisher.publish(json.dumps(event))
        self.assertEqual(metadata.offset, 42)
        (_, kwargs) = producer.produce.call_args
        self.assertEqual(kwargs["value"], serialize_event(event))

    def test_publish_of_malformed_json_text_raises_validation_error(self):
        publisher, producer = self._publish_with_fake_delivery()
        with self.assertRaises(EventValidationError) as context:
            publisher.publish("{not json")
        self.assertIn("event-json-malformed", context.exception.codes)
        producer.produce.assert_not_called()

    def test_publish_of_non_object_input_raises_validation_error_not_typeerror(self):
        publisher, producer = self._publish_with_fake_delivery()
        with self.assertRaises(EventValidationError) as context:
            publisher.publish([1, 2, 3])
        self.assertIn("event-not-object", context.exception.codes)
        producer.produce.assert_not_called()

    def test_publish_raw_text_with_duplicate_member_writes_nothing(self):
        publisher, producer = self._publish_with_fake_delivery()
        text = json.dumps(valid_event()).replace(
            '"sequence_number": 1', '"sequence_number": 1, "sequence_number": 2', 1
        )
        with self.assertRaises(EventValidationError) as context:
            publisher.publish(text)
        self.assertIn("duplicate-payload-member", context.exception.codes)
        producer.produce.assert_not_called()


if __name__ == "__main__":
    unittest.main()
