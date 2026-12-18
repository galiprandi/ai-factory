"""Offline tests for the SDK construction capability group.

Standard-library only: unittest is the test framework. No broker or network
access is required or used by any test in this module.
"""

from __future__ import annotations

import re
import unittest
import uuid
from datetime import datetime, timezone, timedelta

from ai_factory_events import construct_event, validate_event

FIXTURE_TYPE = "ai_factory.contract_fixture.recorded.v1"
SOURCE = "urn:ai-factory:producer:sdk.test"
ACTOR = "urn:ai-factory:actor:sdk.tester"

CANONICAL_UTC_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$"
)


def fixture_payload(sequence_number: int = 1) -> dict:
    return {"fixture_label": "fixture-construction", "sequence_number": sequence_number}


def construct_fixture_event(**overrides):
    parameters = {
        "type": FIXTURE_TYPE,
        "source": SOURCE,
        "actor": ACTOR,
        "data": fixture_payload(),
    }
    parameters.update(overrides)
    return construct_event(**parameters)


class ConstructionDefaultsTest(unittest.TestCase):
    def test_generates_uuid_id_by_default(self):
        event = construct_fixture_event()
        parsed = uuid.UUID(event["id"])
        self.assertEqual(str(parsed), event["id"])

    def test_generates_canonical_utc_time_by_default(self):
        event = construct_fixture_event()
        self.assertIsNotNone(CANONICAL_UTC_RE.fullmatch(event["time"]))

    def test_generates_specversion_1_0_by_default(self):
        event = construct_fixture_event()
        self.assertEqual(event["specversion"], "1.0")

    def test_root_event_correlationid_equals_own_id(self):
        event = construct_fixture_event()
        self.assertEqual(event["correlationid"], event["id"])
        self.assertNotIn("causationid", event)

    def test_datacontenttype_fixed_and_dataschema_derived(self):
        event = construct_fixture_event()
        self.assertEqual(event["datacontenttype"], "application/json")
        self.assertEqual(
            event["dataschema"],
            "urn:ai-factory:schema:contract_fixture.recorded.v1",
        )

    def test_constructed_event_passes_validation(self):
        event = construct_fixture_event()
        self.assertEqual(validate_event(event), [])


class ConstructionOverrideTest(unittest.TestCase):
    def test_explicit_id_override(self):
        override = "f47ac10b-58cc-4372-a567-0e02b2c3d479"
        event = construct_fixture_event(id=override)
        self.assertEqual(event["id"], override)
        self.assertEqual(event["correlationid"], override)

    def test_explicit_time_string_override(self):
        event = construct_fixture_event(time="2026-01-02T03:04:05Z")
        self.assertEqual(event["time"], "2026-01-02T03:04:05Z")

    def test_explicit_datetime_override_converts_to_canonical_utc(self):
        moment = datetime(2026, 1, 2, 5, 4, 5, tzinfo=timezone(timedelta(hours=2)))
        event = construct_fixture_event(time=moment)
        self.assertEqual(event["time"], "2026-01-02T03:04:05Z")

    def test_datetime_override_with_microseconds_keeps_fraction(self):
        moment = datetime(2026, 1, 2, 3, 4, 5, 123456, tzinfo=timezone.utc)
        event = construct_fixture_event(time=moment)
        self.assertEqual(event["time"], "2026-01-02T03:04:05.123456Z")

    def test_naive_datetime_override_rejected(self):
        with self.assertRaises(ValueError):
            construct_fixture_event(time=datetime(2026, 1, 2, 3, 4, 5))

    def test_explicit_specversion_override(self):
        event = construct_fixture_event(specversion="0.3")
        self.assertEqual(event["specversion"], "0.3")


class ConstructionCausedTest(unittest.TestCase):
    def test_caused_event_derives_correlation_from_causing_event(self):
        root = construct_fixture_event()
        caused = construct_fixture_event(caused_by=root, data=fixture_payload(2))
        self.assertEqual(caused["correlationid"], root["correlationid"])
        self.assertEqual(caused["causationid"], root["id"])
        self.assertNotEqual(caused["id"], root["id"])

    def test_caused_chain_propagates_root_correlationid(self):
        root = construct_fixture_event()
        intermediate = construct_fixture_event(caused_by=root, data=fixture_payload(2))
        leaf = construct_fixture_event(caused_by=intermediate, data=fixture_payload(3))
        self.assertEqual(leaf["correlationid"], root["correlationid"])
        self.assertEqual(leaf["causationid"], intermediate["id"])

    def test_constructed_caused_event_passes_validation(self):
        root = construct_fixture_event()
        caused = construct_fixture_event(caused_by=root, data=fixture_payload(2))
        self.assertEqual(validate_event(caused), [])

    def test_caused_by_without_identifiers_is_rejected(self):
        with self.assertRaises(ValueError):
            construct_fixture_event(caused_by={"id": "only-id"})
        with self.assertRaises(ValueError):
            construct_fixture_event(caused_by={"correlationid": "only-correlation"})


class ConstructionExtensionTest(unittest.TestCase):
    def test_extensions_are_merged(self):
        event = construct_fixture_event(extensions={"fixturetrace": "trace-1", "attempt": 3})
        self.assertEqual(event["fixturetrace"], "trace-1")
        self.assertEqual(event["attempt"], 3)
        self.assertEqual(validate_event(event), [])

    def test_extension_collision_with_managed_attribute_rejected(self):
        for managed in ("id", "correlationid", "dataschema", "data", "specversion"):
            with self.subTest(managed=managed):
                with self.assertRaises(ValueError):
                    construct_fixture_event(extensions={managed: "collision"})

    def test_data_base64_extension_rejected(self):
        with self.assertRaises(ValueError):
            construct_fixture_event(extensions={"data_base64": "AAAA"})


class ConstructionTypeDerivationTest(unittest.TestCase):
    def test_malformed_type_makes_dataschema_derivation_impossible(self):
        with self.assertRaises(ValueError):
            construct_fixture_event(type="not-a-factory-type")

    def test_subject_included_when_present(self):
        event = construct_fixture_event(subject="fixture/subject")
        self.assertEqual(event["subject"], "fixture/subject")

    def test_subject_absent_by_default(self):
        event = construct_fixture_event()
        self.assertNotIn("subject", event)


if __name__ == "__main__":
    unittest.main()
