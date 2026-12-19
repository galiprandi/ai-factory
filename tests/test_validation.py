"""Offline unit tests for SDK validation behaviors beyond the fixture corpus.

No broker or network access is required or used by any test in this module.
"""

from __future__ import annotations

import json
import unittest

from ai_factory_events import construct_event, validate_event

FIXTURE_TYPE = "ai_factory.contract_fixture.recorded.v1"


def valid_event_dict() -> dict:
    return construct_event(
        type=FIXTURE_TYPE,
        source="urn:ai-factory:producer:sdk.test",
        actor="urn:ai-factory:actor:sdk.tester",
        data={"fixture_label": "fixture-validation", "sequence_number": 1},
    )


def codes_of(document) -> list[str]:
    return [issue.code for issue in validate_event(document)]


class YearZeroTest(unittest.TestCase):
    def test_year_zero_is_rejected_as_malformed_time(self):
        event = valid_event_dict()
        event["time"] = "0000-01-15T03:04:05Z"
        issues = validate_event(event)
        self.assertIn("time-malformed", [issue.code for issue in issues])

    def test_year_zero_rejection_reason_is_explicit(self):
        event = valid_event_dict()
        event["time"] = "0000-01-15T03:04:05Z"
        issue = next(
            issue for issue in validate_event(event) if issue.code == "time-malformed"
        )
        self.assertIn("year 0000", issue.message)
        self.assertIn("0001", issue.message)

    def test_year_0001_is_accepted(self):
        event = valid_event_dict()
        event["time"] = "0001-01-15T03:04:05Z"
        self.assertNotIn("time-malformed", codes_of(event))

    def test_year_9999_is_accepted(self):
        event = valid_event_dict()
        event["time"] = "9999-12-31T23:59:59Z"
        self.assertNotIn("time-malformed", codes_of(event))


class LeapSecondTest(unittest.TestCase):
    def test_actual_leap_second_is_valid(self):
        event = valid_event_dict()
        event["time"] = "2016-12-31T23:59:60Z"
        self.assertEqual(validate_event(event), [])

    def test_second_60_on_non_leap_date_rejected(self):
        event = valid_event_dict()
        event["time"] = "2016-12-30T23:59:60Z"
        self.assertIn("time-invalid-leap-second", codes_of(event))

    def test_second_60_not_at_end_of_minute_rejected(self):
        event = valid_event_dict()
        event["time"] = "2016-12-31T23:58:60Z"
        self.assertIn("time-invalid-leap-second", codes_of(event))


class CanonicalTimeTest(unittest.TestCase):
    def test_numeric_offset_rejected(self):
        event = valid_event_dict()
        event["time"] = "2026-01-02T03:04:05+00:00"
        self.assertIn("time-not-canonical-utc", codes_of(event))

    def test_lowercase_z_rejected(self):
        event = valid_event_dict()
        event["time"] = "2026-01-02T03:04:05z"
        self.assertIn("time-not-canonical-utc", codes_of(event))

    def test_fractional_seconds_accepted(self):
        event = valid_event_dict()
        event["time"] = "2026-01-02T03:04:05.123Z"
        self.assertNotIn("time-malformed", codes_of(event))
        self.assertNotIn("time-not-canonical-utc", codes_of(event))

    def test_nonexistent_calendar_date_rejected(self):
        event = valid_event_dict()
        event["time"] = "2026-02-30T03:04:05Z"
        self.assertIn("time-malformed", codes_of(event))


class DuplicateMemberTest(unittest.TestCase):
    def test_duplicate_envelope_member_detected_from_raw_text(self):
        text = json.dumps(valid_event_dict())
        # inject a duplicate top-level member into the raw document
        injected = text.replace(
            '"specversion": "1.0"',
            '"specversion": "1.0", "specversion": "1.0"',
            1,
        )
        self.assertIn("duplicate-envelope-member", codes_of(injected))

    def test_duplicate_payload_member_detected_from_raw_text(self):
        text = json.dumps(valid_event_dict())
        injected = text.replace(
            '"sequence_number": 1',
            '"sequence_number": 1, "sequence_number": 2',
            1,
        )
        self.assertIn("duplicate-payload-member", codes_of(injected))

    def test_bytes_input_is_validated_like_text(self):
        text = json.dumps(valid_event_dict()).encode("utf-8")
        self.assertEqual(validate_event(text), [])

    def test_duplicate_with_equal_value_still_invalid(self):
        text = json.dumps(valid_event_dict())
        injected = text.replace(
            '"sequence_number": 1',
            '"sequence_number": 1, "sequence_number": 1',
            1,
        )
        self.assertIn("duplicate-payload-member", codes_of(injected))


class DocumentShapeTest(unittest.TestCase):
    def test_non_object_json_text_rejected(self):
        self.assertIn("event-not-object", codes_of("[1, 2, 3]"))

    def test_scalar_json_text_rejected(self):
        self.assertIn("event-not-object", codes_of("42"))

    def test_malformed_json_text_rejected(self):
        self.assertIn("event-json-malformed", codes_of("{not json"))

    def test_nonstandard_constants_rejected(self):
        event = valid_event_dict()
        text = json.dumps(event).replace('"sequence_number": 1', '"sequence_number": NaN')
        self.assertIn("event-json-malformed", codes_of(text))

    def test_non_string_non_mapping_input_rejected_not_raised(self):
        self.assertIn("event-not-object", codes_of([1, 2, 3]))
        self.assertIn("event-not-object", codes_of(None))


class ExtensionValueTest(unittest.TestCase):
    def test_valid_extension_scalar_values_accepted(self):
        event = valid_event_dict()
        event["extstring"] = "value"
        event["extbool"] = True
        event["extint"] = 2147483647
        event["extneg"] = -2147483648
        event["extzero"] = 0
        event["ext9digit"] = 1
        self.assertEqual(validate_event(event), [])

    def test_int32_overflow_rejected(self):
        event = valid_event_dict()
        event["extint"] = 2147483648
        self.assertIn("extension-value-unsupported", codes_of(event))

    def test_int32_underflow_rejected(self):
        event = valid_event_dict()
        event["extint"] = -2147483649
        self.assertIn("extension-value-unsupported", codes_of(event))

    def test_non_integral_number_rejected(self):
        event = valid_event_dict()
        event["extfloat"] = 1.5
        self.assertIn("extension-value-unsupported", codes_of(event))

    def test_integral_float_rejected(self):
        event = valid_event_dict()
        event["extfloat"] = 1.0
        self.assertIn("extension-value-unsupported", codes_of(event))

    def test_control_characters_in_extension_string_rejected(self):
        event = valid_event_dict()
        event["extstring"] = "bad\x07string"
        self.assertIn("extension-value-unsupported", codes_of(event))

    def test_extension_name_with_uppercase_rejected(self):
        event = valid_event_dict()
        event["BadName"] = "value"
        self.assertIn("extension-name-malformed", codes_of(event))

    def test_data_base64_always_forbidden(self):
        event = valid_event_dict()
        event["data_base64"] = "AAAA"
        self.assertIn("data-base64-forbidden", codes_of(event))


class SubjectCharacterTest(unittest.TestCase):
    def test_clean_subject_accepted(self):
        event = valid_event_dict()
        event["subject"] = "contract-fixture/clean-subject"
        self.assertEqual(validate_event(event), [])

    def test_control_character_rejected(self):
        event = valid_event_dict()
        event["subject"] = "bad\x07subject"
        self.assertIn("subject-invalid-characters", codes_of(event))

    def test_control_character_boundaries(self):
        event = valid_event_dict()
        for disallowed in ("\x00", "\x1f", "\x7f", "\x85"):
            with self.subTest(codepoint=hex(ord(disallowed))):
                event["subject"] = f"a{disallowed}b"
                self.assertIn("subject-invalid-characters", codes_of(event))

    def test_space_and_tab_like_boundary(self):
        event = valid_event_dict()
        event["subject"] = "a b"  # U+0020 space is fine
        self.assertNotIn("subject-invalid-characters", codes_of(event))
        event["subject"] = "a\tb"  # U+0009 tab is a control character
        self.assertIn("subject-invalid-characters", codes_of(event))

    def test_unpaired_surrogate_rejected(self):
        event = valid_event_dict()
        event["subject"] = "bad\ud800subject"
        self.assertIn("subject-invalid-characters", codes_of(event))

    def test_low_unpaired_surrogate_rejected(self):
        event = valid_event_dict()
        event["subject"] = "bad\udfffsubject"
        self.assertIn("subject-invalid-characters", codes_of(event))

    def test_astral_character_from_properly_paired_json_escape_accepted(self):
        # Python's JSON parser combines properly paired surrogate escapes into
        # the astral character itself, which is not a surrogate code point.
        event = valid_event_dict()
        event["subject"] = "fixture \U0001f600 subject"
        self.assertNotIn("subject-invalid-characters", codes_of(event))

    def test_noncharacter_rejected(self):
        event = valid_event_dict()
        for noncharacter in ("\ufdd0", "\ufffe", "\uffff", "\U0001fffe", "\U0001ffff"):
            with self.subTest(codepoint=hex(ord(noncharacter))):
                event["subject"] = f"a{noncharacter}b"
                self.assertIn("subject-invalid-characters", codes_of(event))

    def test_non_string_subject_still_subject_invalid(self):
        event = valid_event_dict()
        event["subject"] = 42
        self.assertIn("subject-invalid", codes_of(event))
        self.assertNotIn("subject-invalid-characters", codes_of(event))

    def test_empty_subject_still_subject_empty(self):
        event = valid_event_dict()
        event["subject"] = ""
        self.assertIn("subject-empty", codes_of(event))
        self.assertNotIn("subject-invalid-characters", codes_of(event))


class NonStringMemberNameTest(unittest.TestCase):
    def test_int_envelope_key_produces_coded_failure_not_crash(self):
        event = valid_event_dict()
        event[1] = "x"
        issues = validate_event(event)
        self.assertIn("non-string-object-member-name", [issue.code for issue in issues])

    def test_none_envelope_key_produces_coded_failure_not_crash(self):
        event = valid_event_dict()
        event[None] = "x"
        issues = validate_event(event)
        self.assertIn("non-string-object-member-name", [issue.code for issue in issues])

    def test_non_string_key_in_payload_detected(self):
        event = valid_event_dict()
        event["data"] = {7: "nested"}
        issues = validate_event(event)
        self.assertIn("non-string-object-member-name", [issue.code for issue in issues])

    def test_non_string_key_in_nested_array_object_detected(self):
        event = valid_event_dict()
        event["data"]["nested"] = [{None: 1}]
        issues = validate_event(event)
        self.assertIn("non-string-object-member-name", [issue.code for issue in issues])

    def test_non_string_key_failure_is_machine_readable(self):
        event = valid_event_dict()
        event[1] = "x"
        issues = validate_event(event)
        issue = next(i for i in issues if i.code == "non-string-object-member-name")
        self.assertIn("not a string", issue.message)

    def test_valid_event_has_no_non_string_key_issues(self):
        self.assertEqual(validate_event(valid_event_dict()), [])


class EnvelopeSemanticsTest(unittest.TestCase):
    def test_missing_required_attribute(self):
        event = valid_event_dict()
        del event["correlationid"]
        self.assertIn("required-correlationid-missing", codes_of(event))

    def test_root_event_with_foreign_correlationid_rejected(self):
        event = valid_event_dict()
        event["correlationid"] = "f47ac10b-58cc-4372-a567-0e02b2c3d479"
        self.assertIn("correlationid-not-root-id", codes_of(event))

    def test_caused_event_with_self_correlationid_rejected(self):
        root = valid_event_dict()
        caused = valid_event_dict()
        caused["causationid"] = root["id"]
        caused["correlationid"] = caused["id"]
        self.assertIn("caused-correlationid-is-self", codes_of(caused))

    def test_unregistered_type_rejected(self):
        event = valid_event_dict()
        event["type"] = "ai_factory.contract_fixture.unregistered.v1"
        event["dataschema"] = "urn:ai-factory:schema:contract_fixture.unregistered.v1"
        self.assertIn("unregistered-event-type", codes_of(event))

    def test_type_dataschema_mismatch_rejected(self):
        event = valid_event_dict()
        event["dataschema"] = "urn:ai-factory:schema:contract_fixture.recorded.v2"
        self.assertIn("type-dataschema-mismatch", codes_of(event))

    def test_unknown_payload_field_rejected(self):
        event = valid_event_dict()
        event["data"]["unexpected"] = True
        self.assertIn("payload-unknown-field", codes_of(event))

    def test_missing_payload_required_field_rejected(self):
        event = valid_event_dict()
        del event["data"]["sequence_number"]
        self.assertIn("payload-schema-violation", codes_of(event))

    def test_validation_never_silent(self):
        event = valid_event_dict()
        del event["type"]
        issues = validate_event(event)
        self.assertTrue(issues)
        for issue in issues:
            self.assertTrue(issue.code)
            self.assertTrue(issue.message)


class DocumentUnpairedSurrogateTest(unittest.TestCase):
    """Unpaired surrogates are invalid anywhere in the event document."""

    def test_unpaired_surrogate_in_payload_string_rejected(self):
        event = valid_event_dict()
        event["data"]["fixture_label"] = "fixture-bad\ud800label"
        self.assertIn("document-string-unpaired-surrogate", codes_of(event))

    def test_unpaired_low_surrogate_in_payload_string_rejected(self):
        event = valid_event_dict()
        event["data"]["fixture_label"] = "fixture-bad\udffflabel"
        self.assertIn("document-string-unpaired-surrogate", codes_of(event))

    def test_unpaired_surrogate_in_nested_payload_string_rejected(self):
        event = valid_event_dict()
        event["data"]["nested"] = {"deep": [{"deeper": "x\ud800y"}]}
        codes = codes_of(event)
        self.assertIn("document-string-unpaired-surrogate", codes)

    def test_unpaired_surrogate_in_payload_member_name_rejected(self):
        event = valid_event_dict()
        event["data"]["bad\ud800key"] = "value"
        self.assertIn("document-string-unpaired-surrogate", codes_of(event))

    def test_unpaired_surrogate_in_envelope_string_rejected(self):
        event = valid_event_dict()
        event["subject"] = "contract-fixture/clean"
        event["type"] = "ai_factory.contract_fixture.recorded.v1"
        event["source"] = "urn:ai-factory:producer:sdk.test\ud800"
        self.assertIn("document-string-unpaired-surrogate", codes_of(event))

    def test_failure_message_is_machine_readable_and_locates_path(self):
        event = valid_event_dict()
        event["data"]["fixture_label"] = "fixture-bad\ud800label"
        issue = next(
            issue
            for issue in validate_event(event)
            if issue.code == "document-string-unpaired-surrogate"
        )
        self.assertIn('object path', issue.message)
        self.assertIn("surrogate code point", issue.message)

    def test_properly_paired_surrogate_escape_decodes_to_valid_astral_character(self):
        # Python's JSON parser combines properly paired surrogate escapes into
        # the astral scalar character itself, which is not a surrogate code
        # point and must remain valid.
        text = json.dumps(valid_event_dict()).replace(
            "fixture-validation", "fixture-vali\U0001f600x"
        )
        # the astral character breaks the fixture_label pattern, but no
        # surrogate failure may appear
        self.assertNotIn("document-string-unpaired-surrogate", codes_of(text))

    def test_programmatically_adjacent_surrogate_pair_in_payload_rejected(self):
        # Even when adjacent high+low code units look like a UTF-16 astral
        # encoding, a Python str containing surrogate code points is not valid
        # Unicode scalar data at the programmatic API boundary.
        event = valid_event_dict()
        event["data"]["fixture_label"] = "fixture-x\ud83d\ude00y"
        self.assertIn("document-string-unpaired-surrogate", codes_of(event))

    def test_programmatically_adjacent_surrogate_pair_in_envelope_rejected(self):
        event = valid_event_dict()
        event["source"] = "urn:ai-factory:producer:sdk.test\ud83d\ude00"
        self.assertIn("document-string-unpaired-surrogate", codes_of(event))

    def test_programmatically_adjacent_surrogate_pair_in_member_name_rejected(self):
        event = valid_event_dict()
        event["data"]["bad\ud83d\ude00key"] = "value"
        self.assertIn("document-string-unpaired-surrogate", codes_of(event))

    def test_high_surrogate_followed_by_non_low_surrogate_is_unpaired(self):
        event = valid_event_dict()
        event["data"]["fixture_label"] = "fixture-x\ud83dAy"
        self.assertIn("document-string-unpaired-surrogate", codes_of(event))

    def test_control_characters_valid_in_payload_strings(self):
        # Control characters and noncharacters remain valid in payload data
        # strings, unlike CloudEvents String-typed context attributes. Newlines
        # in markdown pitch text are legitimate content.
        event = construct_event(
            type="ai_factory.pitch.approved.v1",
            source="urn:ai-factory:producer:sdk.test",
            actor="urn:ai-factory:actor:sdk.tester",
            data={
                "title": "pitch with control characters",
                "pitch_text": "# markdown\n\nline two\twith tab and \x07 bell\n",
            },
        )
        self.assertEqual(validate_event(event), [])

    def test_noncharacters_valid_in_payload_strings(self):
        event = construct_event(
            type="ai_factory.pitch.approved.v1",
            source="urn:ai-factory:producer:sdk.test",
            actor="urn:ai-factory:actor:sdk.tester",
            data={
                "title": "pitch with noncharacters",
                "pitch_text": "noncharacters \ufdd0 \ufffe \U0001fffe are valid payload data",
            },
        )
        self.assertEqual(validate_event(event), [])

    def test_unpaired_surrogate_in_pitch_text_rejected_as_validation_failure(self):
        event = construct_event(
            type="ai_factory.pitch.approved.v1",
            source="urn:ai-factory:producer:sdk.test",
            actor="urn:ai-factory:actor:sdk.tester",
            data={"title": "valid title", "pitch_text": "bad \ud800 text"},
        )
        self.assertIn("document-string-unpaired-surrogate", codes_of(event))

    def test_astral_pitch_text_from_paired_json_escape_valid(self):
        document = (
            '{"specversion":"1.0","id":"9f1c4a2e-6b7d-4e8f-9a0c-1d2e3f4a5b6c",'
            '"source":"urn:ai-factory:producer:sdk.test",'
            '"type":"ai_factory.pitch.approved.v1","time":"2026-01-02T03:04:05Z",'
            '"datacontenttype":"application/json",'
            '"dataschema":"urn:ai-factory:schema:pitch.approved.v1",'
            '"actor":"urn:ai-factory:actor:sdk.tester",'
            '"correlationid":"9f1c4a2e-6b7d-4e8f-9a0c-1d2e3f4a5b6c",'
            '"data":{"title":"astral pitch","pitch_text":"emoji \\ud83d\\ude00 here"}}'
        )
        self.assertEqual(validate_event(document), [])

    def test_valid_event_has_no_surrogate_issues(self):
        self.assertEqual(validate_event(valid_event_dict()), [])


if __name__ == "__main__":
    unittest.main()
