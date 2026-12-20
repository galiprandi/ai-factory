"""Offline tests for the MP-07 finite replay substrate."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from uuid import UUID

from confluent_kafka import KafkaError

from ai_factory_events import (
    FACTORY_EVENTS_TOPIC,
    annotate_message,
    construct_event,
    replay_events,
    serialize_event,
)
from ai_factory_events.errors import ConfigurationError


def fixed_uuid(number: int) -> str:
    return str(UUID(int=number))


def valid_fixture_event() -> dict:
    return construct_event(
        type="ai_factory.contract_fixture.recorded.v1",
        source="urn:ai-factory:producer:test",
        actor="urn:ai-factory:actor:test.actor",
        data={"fixture_label": "fixture-consumption-offline", "sequence_number": 1},
        id=fixed_uuid(101),
        time="2026-01-02T03:04:05Z",
    )


class FakeMessage:
    def __init__(self, topic: str, partition: int, offset: int, value: bytes | None):
        self._topic = topic
        self._partition = partition
        self._offset = offset
        self._value = value

    def error(self):
        return None

    def topic(self):
        return self._topic

    def partition(self):
        return self._partition

    def offset(self):
        return self._offset

    def key(self):
        return None

    def value(self):
        return self._value

    def headers(self):
        return []

    def timestamp(self):
        return (1, 1767227045000)


class FakePartitionEof:
    def __init__(self, partition: int):
        self._partition = partition

    def code(self):
        return KafkaError._PARTITION_EOF


class FakeEofMessage:
    def __init__(self, partition: int):
        self._error = FakePartitionEof(partition)

    def error(self):
        return self._error

    def partition(self):
        return self._partition

    def offset(self):
        return -1


class FakeConsumer:
    """Minimal manually assigned consumer double; deliberately no subscribe/commit API."""

    instances = []

    def __init__(self, bootstrap_servers, messages):
        self.bootstrap_servers = bootstrap_servers
        self.messages = list(messages)
        self.assignments = None
        self.closed = False
        self.forbidden_calls = []
        FakeConsumer.instances.append(self)

    def list_topics(self, topic, timeout):
        return SimpleNamespace(
            topics={
                topic: SimpleNamespace(error=None, partitions={0: object()})
            }
        )

    def get_watermark_offsets(self, handle, timeout):
        return (0, len(self.messages))

    def assign(self, assignments):
        self.assignments = list(assignments)

    def poll(self, timeout):
        if self.messages:
            return self.messages.pop(0)
        return FakeEofMessage(0)

    def subscribe(self, *args, **kwargs):
        self.forbidden_calls.append("subscribe")
        raise AssertionError("replay must never subscribe")

    def commit(self, *args, **kwargs):
        self.forbidden_calls.append("commit")
        raise AssertionError("replay must never commit offsets")

    def store_offsets(self, *args, **kwargs):
        self.forbidden_calls.append("store_offsets")
        raise AssertionError("replay must never store offsets")

    def close(self):
        self.closed = True


class AnnotationTest(unittest.TestCase):
    def test_valid_message_is_decoded_and_annotated_valid(self):
        event = valid_fixture_event()
        message = annotate_message(
            topic=FACTORY_EVENTS_TOPIC,
            partition=0,
            offset=7,
            key=None,
            value=serialize_event(event),
        )
        self.assertTrue(message.is_valid)
        self.assertEqual(message.validation.status, "valid")
        self.assertEqual(message.validation.issues, ())
        self.assertEqual(message.document, event)
        self.assertIsNone(message.decode_error)

    def test_raw_non_json_message_is_annotated_invalid_without_crashing(self):
        raw = b"MP-01 raw smoke bytes, definitely not JSON"
        message = annotate_message(
            topic=FACTORY_EVENTS_TOPIC,
            partition=0,
            offset=8,
            key=None,
            value=raw,
        )
        self.assertFalse(message.is_valid)
        self.assertEqual(message.validation.status, "invalid")
        self.assertIn("event-json-malformed", message.validation.failure_codes)
        self.assertIsNotNone(message.decode_error)
        self.assertIsNone(message.document)

    def test_missing_value_is_annotated_invalid_without_crashing(self):
        message = annotate_message(
            topic=FACTORY_EVENTS_TOPIC,
            partition=0,
            offset=9,
            key=None,
            value=None,
        )
        self.assertFalse(message.is_valid)
        self.assertIn("message-value-missing", message.validation.failure_codes)
        self.assertEqual(message.decode_error, "Kafka message has no value to decode")


class ReplayTopicAdmissionTest(unittest.TestCase):
    def test_unapproved_topic_fails_closed_before_consumer_creation(self):
        def forbidden_factory(_bootstrap_servers):
            raise AssertionError("consumer factory must not be called")

        with self.assertRaises(ConfigurationError):
            list(
                replay_events(
                    "unrelated-topic",
                    bootstrap_servers=["offline.invalid:9092"],
                    consumer_factory=forbidden_factory,
                )
            )


class ReplayIterationTest(unittest.TestCase):
    def setUp(self):
        FakeConsumer.instances = []

    def test_manual_assignment_replays_from_beginning_in_log_order(self):
        first = serialize_event(valid_fixture_event())
        second = b"not json"
        raw_messages = [
            FakeMessage(FACTORY_EVENTS_TOPIC, 0, 0, first),
            FakeMessage(FACTORY_EVENTS_TOPIC, 0, 1, second),
        ]
        created = []

        def factory(bootstrap_servers):
            consumer = FakeConsumer(bootstrap_servers, raw_messages)
            created.append(consumer)
            return consumer

        replayed = list(
            replay_events(
                FACTORY_EVENTS_TOPIC,
                bootstrap_servers=["offline.invalid:9092"],
                consumer_factory=factory,
            )
        )

        self.assertEqual([message.offset for message in replayed], [0, 1])
        self.assertEqual(
            [message.validation.status for message in replayed], ["valid", "invalid"]
        )
        self.assertIn("event-json-malformed", replayed[1].validation.failure_codes)
        consumer = created[0]
        self.assertEqual(len(consumer.assignments), 1)
        self.assertEqual(consumer.assignments[0].offset, 0)
        self.assertTrue(consumer.closed)
        self.assertEqual(consumer.forbidden_calls, [])


if __name__ == "__main__":
    unittest.main()
