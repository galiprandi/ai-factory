"""Offline tests for deterministic SDK serialization.

No broker or network access is required or used by any test in this module.
"""

from __future__ import annotations

import json
import unittest

from ai_factory_events import construct_event, serialize_event


def sample_event() -> dict:
    return construct_event(
        type="ai_factory.contract_fixture.recorded.v1",
        source="urn:ai-factory:producer:sdk.test",
        actor="urn:ai-factory:actor:sdk.tester",
        data={"fixture_label": "fixture-serialization", "sequence_number": 7},
    )


class DeterministicSerializationTest(unittest.TestCase):
    def test_same_input_produces_identical_bytes(self):
        event = sample_event()
        self.assertEqual(serialize_event(event), serialize_event(event))

    def test_member_ordering_is_stable_regardless_of_insertion_order(self):
        first = {"b": 1, "a": 2, "c": {"z": 1, "y": 2}}
        second = {"c": {"y": 2, "z": 1}, "a": 2, "b": 1}
        self.assertEqual(serialize_event(first), serialize_event(second))

    def test_members_sorted_lexicographically(self):
        serialized = serialize_event({"b": 1, "a": 2})
        self.assertEqual(serialized, b'{"a":2,"b":1}')

    def test_compact_form_has_no_whitespace_separators(self):
        serialized = serialize_event({"a": 1, "b": [1, 2], "c": {"d": 3}})
        self.assertEqual(serialized, b'{"a":1,"b":[1,2],"c":{"d":3}}')

    def test_nested_object_members_sorted(self):
        serialized = serialize_event({"outer": {"zz": 1, "aa": 2}})
        self.assertEqual(serialized, b'{"outer":{"aa":2,"zz":1}}')

    def test_utf8_output_without_ascii_escaping(self):
        serialized = serialize_event({"text": "café—naïve"})
        self.assertIn("café—naïve".encode("utf-8"), serialized)
        self.assertNotIn(b"\\u", serialized)

    def test_output_is_valid_utf8_json_round_trip(self):
        event = sample_event()
        serialized = serialize_event(event)
        decoded = json.loads(serialized.decode("utf-8"))
        self.assertEqual(decoded, json.loads(json.dumps(event)))

    def test_constructed_event_serializes_to_canonical_key_order(self):
        event = sample_event()
        serialized = serialize_event(event).decode("utf-8")
        # envelope keys must appear in sorted order in the serialized document
        positions = [
            serialized.index('"actor"'),
            serialized.index('"correlationid"'),
            serialized.index('"data"'),
            serialized.index('"datacontenttype"'),
            serialized.index('"dataschema"'),
            serialized.index('"id"'),
            serialized.index('"source"'),
            serialized.index('"specversion"'),
            serialized.index('"time"'),
            serialized.index('"type"'),
        ]
        self.assertEqual(positions, sorted(positions))


if __name__ == "__main__":
    unittest.main()
