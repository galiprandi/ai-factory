"""Offline tests for the MP-04 event CLI.

These tests exercise the real CLI entry point in-process. Broker-producing
success paths replace the SDK ``EventPublisher`` boundary with a mock, while
validation, actor resolution, argument errors, payload parsing, and display
rendering run exactly as the CLI runs them. No test creates a real Kafka
client connection or requires broker configuration.
"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPOSITORY_ROOT / "scripts" / "events"))

import event_cli  # noqa: E402

FIXTURES_ROOT = REPOSITORY_ROOT / "contracts" / "events" / "fixtures"
VALID_FIXTURES = FIXTURES_ROOT / "events" / "valid"
INVALID_FIXTURES = FIXTURES_ROOT / "events" / "invalid"
VALID_TYPE = "ai_factory.contract_fixture.recorded.v1"
SMOKE_TOPIC = "ai-factory.smoke.v1"


def invoke_cli(argv: list[str], environ: dict[str, str] | None = None):
    """Invoke the CLI entry point in-process and capture stdout/stderr/exit code."""

    stdout = io.StringIO()
    stderr = io.StringIO()
    with mock.patch.dict(os.environ, environ or {}, clear=True):
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                code = event_cli.main(argv)
            except SystemExit as error:
                code = error.code if isinstance(error.code, int) else 2
    return code, stdout.getvalue(), stderr.getvalue()


def write_temp_file(directory: str, name: str, content: str | bytes) -> str:
    path = Path(directory) / name
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return str(path)


def valid_payload_text(sequence_number: int = 1) -> str:
    return json.dumps(
        {
            "fixture_label": "fixture-cli-offline-test",
            "sequence_number": sequence_number,
        }
    )


class ValidateCommandFixtureCorpusTest(unittest.TestCase):
    def test_every_valid_fixture_exits_zero_offline(self):
        fixture_paths = sorted(VALID_FIXTURES.glob("*.json"))
        self.assertGreaterEqual(len(fixture_paths), 2)
        for fixture_path in fixture_paths:
            with self.subTest(fixture=fixture_path.name):
                code, stdout, stderr = invoke_cli(["validate", str(fixture_path)])
                self.assertEqual(code, 0, stderr)
                report = json.loads(stdout)
                self.assertEqual(report["status"], "valid")
                self.assertEqual(report["validation"]["status"], "valid")
                self.assertEqual(report["validation"]["failureCodes"], [])
                self.assertEqual(stderr, "")

    def test_every_invalid_fixture_exits_nonzero_with_expected_machine_codes(self):
        expectations = json.loads(
            (FIXTURES_ROOT / "invalid-expectations.json").read_text(encoding="utf-8")
        )["expectations"]
        self.assertGreaterEqual(len(expectations), 20)
        for fixture_name, expectation in sorted(expectations.items()):
            fixture_path = INVALID_FIXTURES / fixture_name
            with self.subTest(fixture=fixture_name):
                code, stdout, stderr = invoke_cli(["validate", str(fixture_path)])
                self.assertEqual(code, event_cli.EXIT_VALIDATION_FAILED)
                report = json.loads(stdout)
                self.assertEqual(report["status"], "invalid")
                self.assertEqual(report["validation"]["status"], "invalid")
                actual_codes = report["validation"]["failureCodes"]
                for required_code in expectation["required_codes"]:
                    self.assertIn(required_code, actual_codes)
                for failure in report["validation"]["failures"]:
                    self.assertTrue(failure["code"])
                    self.assertTrue(failure["message"])
                self.assertIn("event validation failed", stderr)

    def test_validate_malformed_json_is_machine_readable_and_nonzero(self):
        with tempfile.TemporaryDirectory() as directory:
            malformed = write_temp_file(directory, "malformed.json", "{not json")
            code, stdout, stderr = invoke_cli(["validate", malformed])
        self.assertEqual(code, event_cli.EXIT_VALIDATION_FAILED)
        report = json.loads(stdout)
        self.assertIn("event-json-malformed", report["validation"]["failureCodes"])
        self.assertIn("event-json-malformed", stderr)

    def test_validate_unreadable_file_fails_clearly(self):
        code, stdout, stderr = invoke_cli(["validate", "/definitely/not/a/file.json"])
        self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
        self.assertEqual(stdout, "")
        self.assertIn("cannot read event file", stderr)


class ActorResolutionTest(unittest.TestCase):
    def test_missing_actor_fails_before_any_broker_configuration_is_needed(self):
        with tempfile.TemporaryDirectory() as directory:
            data_file = write_temp_file(directory, "data.json", valid_payload_text())
            code, stdout, stderr = invoke_cli(
                [
                    "publish",
                    "--type",
                    VALID_TYPE,
                    "--data-file",
                    data_file,
                    "--topic",
                    SMOKE_TOPIC,
                ]
            )
        self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
        self.assertEqual(stdout, "")
        self.assertIn("missing actor identity", stderr)
        self.assertIn("--actor", stderr)
        self.assertIn(event_cli.ACTOR_ENV, stderr)

    def test_actor_flag_wins_over_environment(self):
        with mock.patch.dict(
            os.environ, {event_cli.ACTOR_ENV: "environment.actor"}, clear=True
        ):
            suffix, origin = event_cli.resolve_actor_suffix("flag.actor")
        self.assertEqual((suffix, origin), ("flag.actor", "--actor"))

    def test_actor_environment_is_fallback(self):
        with mock.patch.dict(
            os.environ, {event_cli.ACTOR_ENV: "environment.actor"}, clear=True
        ):
            suffix, origin = event_cli.resolve_actor_suffix(None)
        self.assertEqual((suffix, origin), ("environment.actor", event_cli.ACTOR_ENV))

    def test_full_actor_urn_is_rejected_because_users_supply_only_suffix(self):
        with self.assertRaises(event_cli.CliUsageFailure):
            event_cli.resolve_actor_suffix("urn:ai-factory:actor:manual.operator")


def configured_publisher_mock():
    publisher_class = mock.patch.object(event_cli, "EventPublisher")
    return publisher_class


def arrange_publisher(publisher_class: mock.MagicMock) -> mock.MagicMock:
    publisher = mock.MagicMock(name="publisher")
    publisher.publish.return_value = SimpleNamespace(
        topic=SMOKE_TOPIC,
        partition=0,
        offset=123,
    )
    publisher_class.return_value.__enter__.return_value = publisher
    return publisher


class PublishCommandOfflineTest(unittest.TestCase):
    def invoke_valid_publish(
        self,
        data_file: str,
        extra_args: list[str] | None = None,
        environ: dict[str, str] | None = None,
    ):
        argv = [
            "publish",
            "--type",
            VALID_TYPE,
            "--data-file",
            data_file,
            "--topic",
            SMOKE_TOPIC,
        ]
        argv.extend(extra_args or [])
        return invoke_cli(
            argv,
            environ={event_cli.BOOTSTRAP_SERVERS_ENV: "lenovo.local:9092", **(environ or {})},
        )

    def test_constructed_publish_uses_sdk_parts_and_composed_actor(self):
        event_id = str(uuid.uuid4())
        with tempfile.TemporaryDirectory() as directory:
            data_file = write_temp_file(directory, "data.json", valid_payload_text())
            with configured_publisher_mock() as publisher_class:
                publisher = arrange_publisher(publisher_class)
                code, stdout, stderr = invoke_cli(
                    [
                        "publish",
                        "--type",
                        VALID_TYPE,
                        "--data-file",
                        data_file,
                        "--actor",
                        "manual.operator",
                        "--id",
                        event_id,
                        "--time",
                        "2026-01-02T03:04:05Z",
                        "--subject",
                        "contract-fixture/offline-test",
                        "--topic",
                        SMOKE_TOPIC,
                    ],
                    environ={event_cli.BOOTSTRAP_SERVERS_ENV: "lenovo.local:9092"},
                )

        self.assertEqual(code, 0, stderr)
        published_event = publisher.publish.call_args.args[0]
        self.assertEqual(published_event["id"], event_id)
        self.assertEqual(published_event["type"], VALID_TYPE)
        self.assertEqual(published_event["source"], event_cli.CLI_SOURCE)
        self.assertEqual(published_event["actor"], "urn:ai-factory:actor:manual.operator")
        self.assertEqual(published_event["correlationid"], event_id)
        self.assertNotIn("causationid", published_event)
        self.assertEqual(published_event["subject"], "contract-fixture/offline-test")
        self.assertEqual(published_event["time"], "2026-01-02T03:04:05Z")
        self.assertEqual(
            published_event["data"],
            {"fixture_label": "fixture-cli-offline-test", "sequence_number": 1},
        )
        constructor_kwargs = publisher_class.call_args.kwargs
        self.assertEqual(constructor_kwargs["topic"], SMOKE_TOPIC)
        self.assertEqual(constructor_kwargs["delivery_timeout_ms"], 5000)
        report = json.loads(stdout)
        self.assertEqual(report["status"], "published")
        self.assertEqual(report["delivery"]["offset"], 123)

    def test_actor_environment_fallback_is_used_in_constructed_event(self):
        with tempfile.TemporaryDirectory() as directory:
            data_file = write_temp_file(directory, "data.json", valid_payload_text())
            with configured_publisher_mock() as publisher_class:
                publisher = arrange_publisher(publisher_class)
                code, _stdout, stderr = self.invoke_valid_publish(
                    data_file,
                    environ={event_cli.ACTOR_ENV: "environment.operator"},
                )
        self.assertEqual(code, 0, stderr)
        published_event = publisher.publish.call_args.args[0]
        self.assertEqual(
            published_event["actor"], "urn:ai-factory:actor:environment.operator"
        )

    def test_paired_causality_flags_are_derived_through_sdk_construction(self):
        root_id = str(uuid.uuid4())
        direct_cause_id = str(uuid.uuid4())
        new_event_id = str(uuid.uuid4())
        with tempfile.TemporaryDirectory() as directory:
            data_file = write_temp_file(directory, "data.json", valid_payload_text())
            with configured_publisher_mock() as publisher_class:
                publisher = arrange_publisher(publisher_class)
                code, _stdout, stderr = self.invoke_valid_publish(
                    data_file,
                    extra_args=[
                        "--actor",
                        "manual.operator",
                        "--id",
                        new_event_id,
                        "--correlation-id",
                        root_id,
                        "--causation-id",
                        direct_cause_id,
                    ],
                )
        self.assertEqual(code, 0, stderr)
        published_event = publisher.publish.call_args.args[0]
        self.assertEqual(published_event["id"], new_event_id)
        self.assertEqual(published_event["correlationid"], root_id)
        self.assertEqual(published_event["causationid"], direct_cause_id)

    def test_unpaired_causality_flags_are_clear_usage_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            data_file = write_temp_file(directory, "data.json", valid_payload_text())
            for extra in (
                ["--correlation-id", str(uuid.uuid4())],
                ["--causation-id", str(uuid.uuid4())],
            ):
                with self.subTest(extra=extra):
                    code, stdout, stderr = self.invoke_valid_publish(
                        data_file,
                        extra_args=["--actor", "manual.operator", *extra],
                    )
                    self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
                    self.assertEqual(stdout, "")
                    self.assertIn("must be supplied together", stderr)

    def test_invalid_constructed_event_is_not_handed_to_publisher(self):
        with tempfile.TemporaryDirectory() as directory:
            data_file = write_temp_file(
                directory,
                "data.json",
                json.dumps(
                    {
                        "fixture_label": "fixture-cli-offline-test",
                        "sequence_number": 1,
                        "unexpected": True,
                    }
                ),
            )
            with configured_publisher_mock() as publisher_class:
                code, stdout, stderr = self.invoke_valid_publish(
                    data_file,
                    extra_args=["--actor", "manual.operator"],
                )
        self.assertEqual(code, event_cli.EXIT_VALIDATION_FAILED)
        publisher_class.assert_not_called()
        report = json.loads(stdout)
        self.assertFalse(report["published"])
        self.assertIn("payload-unknown-field", report["validation"]["failureCodes"])
        self.assertIn("payload-unknown-field", stderr)

    def test_duplicate_payload_member_is_rejected_before_publishing(self):
        with tempfile.TemporaryDirectory() as directory:
            data_file = write_temp_file(
                directory,
                "data.json",
                '{"fixture_label":"fixture-cli-offline-test","sequence_number":1,"sequence_number":2}',
            )
            with configured_publisher_mock() as publisher_class:
                code, stdout, _stderr = self.invoke_valid_publish(
                    data_file,
                    extra_args=["--actor", "manual.operator"],
                )
        self.assertEqual(code, event_cli.EXIT_VALIDATION_FAILED)
        publisher_class.assert_not_called()
        report = json.loads(stdout)
        self.assertIn("duplicate-payload-member", report["validation"]["failureCodes"])

    def test_non_object_payload_is_rejected_before_publishing(self):
        with tempfile.TemporaryDirectory() as directory:
            data_file = write_temp_file(directory, "data.json", '[{"not":"an-object"}]')
            with configured_publisher_mock() as publisher_class:
                code, stdout, _stderr = self.invoke_valid_publish(
                    data_file,
                    extra_args=["--actor", "manual.operator"],
                )
        self.assertEqual(code, event_cli.EXIT_VALIDATION_FAILED)
        publisher_class.assert_not_called()
        report = json.loads(stdout)
        self.assertIn("data-not-object", report["validation"]["failureCodes"])

    def test_missing_broker_configuration_is_clear_after_offline_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            data_file = write_temp_file(directory, "data.json", valid_payload_text())
            code, stdout, stderr = invoke_cli(
                [
                    "publish",
                    "--type",
                    VALID_TYPE,
                    "--data-file",
                    data_file,
                    "--actor",
                    "manual.operator",
                    "--topic",
                    SMOKE_TOPIC,
                ],
                environ={},
            )
        self.assertEqual(code, event_cli.EXIT_CONFIGURATION_ERROR)
        self.assertEqual(stdout, "")
        self.assertIn(event_cli.BOOTSTRAP_SERVERS_ENV, stderr)
        self.assertIn("No default bootstrap URL", stderr)

    def test_unreadable_payload_file_fails_clearly(self):
        code, stdout, stderr = invoke_cli(
            [
                "publish",
                "--type",
                VALID_TYPE,
                "--data-file",
                "/definitely/not/a/payload.json",
                "--actor",
                "manual.operator",
                "--topic",
                SMOKE_TOPIC,
            ]
        )
        self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
        self.assertEqual(stdout, "")
        self.assertIn("cannot read payload data file", stderr)

    def test_deadletter_publish_topic_is_unreachable(self):
        with tempfile.TemporaryDirectory() as directory:
            data_file = write_temp_file(directory, "data.json", valid_payload_text())
            code, stdout, stderr = invoke_cli(
                [
                    "publish",
                    "--type",
                    VALID_TYPE,
                    "--data-file",
                    data_file,
                    "--actor",
                    "manual.operator",
                    "--topic",
                    "ai-factory.deadletter.v1",
                ]
            )
        self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
        self.assertEqual(stdout, "")
        self.assertIn("invalid choice", stderr)


class PublishFileCommandOfflineTest(unittest.TestCase):
    def test_publish_file_passes_complete_raw_document_to_sdk_without_actor_resolution(self):
        fixture = VALID_FIXTURES / "extension.json"
        with configured_publisher_mock() as publisher_class:
            publisher = arrange_publisher(publisher_class)
            code, stdout, stderr = invoke_cli(
                [
                    "publish-file",
                    str(fixture),
                    "--topic",
                    SMOKE_TOPIC,
                ],
                environ={event_cli.BOOTSTRAP_SERVERS_ENV: "lenovo.local:9092"},
            )
        self.assertEqual(code, 0, stderr)
        published_raw = publisher.publish.call_args.args[0]
        self.assertIsInstance(published_raw, bytes)
        self.assertEqual(published_raw, fixture.read_bytes())
        report = json.loads(stdout)
        self.assertEqual(report["status"], "published")
        self.assertEqual(report["event"]["fixturetrace"], "fixture-trace-001")

    def test_invalid_publish_file_is_rejected_before_publisher_creation(self):
        fixture = INVALID_FIXTURES / "year-zero-time.json"
        with configured_publisher_mock() as publisher_class:
            code, stdout, stderr = invoke_cli(
                [
                    "publish-file",
                    str(fixture),
                    "--topic",
                    SMOKE_TOPIC,
                ],
                environ={event_cli.BOOTSTRAP_SERVERS_ENV: "lenovo.local:9092"},
            )
        self.assertEqual(code, event_cli.EXIT_VALIDATION_FAILED)
        publisher_class.assert_not_called()
        report = json.loads(stdout)
        self.assertFalse(report["published"])
        self.assertIn("time-malformed", report["validation"]["failureCodes"])
        self.assertIn("time-malformed", stderr)


class DirectIntakePublicationBlockedTest(unittest.TestCase):
    """Direct intake.submitted publication is not an intake path.

    The reactor is the sole legitimate intake producer, causally downstream
    of a release. Entry tools must fail loudly on the bypass instead of
    letting unenforced work onto the bus.
    """

    def test_publish_of_intake_submitted_fails_loudly_before_any_publisher(self):
        payload = json.dumps(
            {
                "title": "bypass",
                "work_text": "do things",
                "target_repository": "example/repo",
                "base_branch": "main",
            }
        )
        with tempfile.TemporaryDirectory() as directory:
            data_file = write_temp_file(directory, "data.json", payload)
            with configured_publisher_mock() as publisher_class:
                code, stdout, stderr = invoke_cli(
                    [
                        "publish",
                        "--type",
                        "ai_factory.intake.submitted.v1",
                        "--data-file",
                        data_file,
                        "--topic",
                        SMOKE_TOPIC,
                        "--actor",
                        "manual.operator",
                    ],
                    environ={event_cli.BOOTSTRAP_SERVERS_ENV: "lenovo.local:9092"},
                )
        self.assertNotEqual(code, 0)
        publisher_class.assert_not_called()
        self.assertIn("bypasses reactor registration", stderr)
        self.assertIn("registration", stderr)

    def test_publish_file_of_intake_submitted_fails_loudly_before_any_publisher(self):
        event = {
            "id": str(uuid.uuid4()),
            "type": "ai_factory.intake.submitted.v1",
            "source": "urn:ai-factory:producer:test",
            "actor": "urn:ai-factory:actor:manual.operator",
            "time": "2027-01-02T00:00:00Z",
            "data": {
                "title": "bypass",
                "work_text": "do things",
                "target_repository": "example/repo",
                "base_branch": "main",
            },
        }
        event["correlationid"] = event["id"]
        with tempfile.TemporaryDirectory() as directory:
            event_file = write_temp_file(directory, "event.json", json.dumps(event))
            with configured_publisher_mock() as publisher_class:
                code, stdout, stderr = invoke_cli(
                    ["publish-file", event_file, "--topic", SMOKE_TOPIC],
                    environ={event_cli.BOOTSTRAP_SERVERS_ENV: "lenovo.local:9092"},
                )
        self.assertNotEqual(code, 0)
        publisher_class.assert_not_called()
        self.assertIn("bypasses reactor registration", stderr)


class TailRenderingTest(unittest.TestCase):
    def setUp(self):
        self.contract = event_cli.Contract.load()

    def fetched(self, value: bytes | None) -> event_cli.FetchedMessage:
        return event_cli.FetchedMessage(
            topic=SMOKE_TOPIC,
            partition=0,
            offset=42,
            key=b"key",
            value=value,
            headers=(("content-type", b"application/cloudevents+json; charset=UTF-8"),),
            timestamp_type=1,
            timestamp_unix_ms=1760000000000,
        )

    def test_valid_event_renders_envelope_payload_and_valid_annotation(self):
        raw = (VALID_FIXTURES / "extension.json").read_bytes()
        rendered = event_cli.render_tail_record(self.fetched(raw), self.contract)
        self.assertEqual(rendered["validation"]["status"], "valid")
        self.assertEqual(rendered["validation"]["failureCodes"], [])
        self.assertEqual(rendered["decoded"]["data"]["fixture_label"], "fixture-extension")
        self.assertEqual(rendered["decoded"]["envelope"]["type"], VALID_TYPE)
        self.assertEqual(rendered["decoded"]["envelope"]["fixturetrace"], "fixture-trace-001")
        encoded = event_cli.safe_json_dumps(rendered)
        self.assertTrue(all(ord(character) < 128 for character in encoded))
        json.loads(encoded)

    def test_raw_non_json_smoke_message_renders_error_annotation_without_crashing(self):
        rendered = event_cli.render_tail_record(
            self.fetched(b"ai-factory-smoke 2026-12-17T19:39:01Z smoke-id"),
            self.contract,
        )
        self.assertEqual(rendered["validation"]["status"], "invalid")
        self.assertIn("event-json-malformed", rendered["validation"]["failureCodes"])
        self.assertIsNone(rendered["decoded"])
        self.assertIn("not valid JSON", rendered["decodeError"]["error"])
        self.assertEqual(
            rendered["decodeError"]["raw"]["value"],
            "ai-factory-smoke 2026-12-17T19:39:01Z smoke-id",
        )
        json.loads(event_cli.safe_json_dumps(rendered))

    def test_undecodable_bytes_use_hex_fallback_without_crashing(self):
        rendered = event_cli.render_tail_record(self.fetched(b"\xff\xfe\x00"), self.contract)
        self.assertEqual(rendered["validation"]["status"], "invalid")
        self.assertIn("event-json-malformed", rendered["validation"]["failureCodes"])
        self.assertEqual(rendered["decodeError"]["raw"]["encoding"], "hex")
        self.assertEqual(rendered["decodeError"]["raw"]["hex"], "fffe00")
        encoded = event_cli.safe_json_dumps(rendered)
        self.assertTrue(all(ord(character) < 128 for character in encoded))
        json.loads(encoded)

    def test_unpaired_surrogate_is_escaped_in_machine_output(self):
        document = json.loads((VALID_FIXTURES / "root.json").read_text(encoding="utf-8"))
        document["subject"] = "bad-" + chr(0xD800) + "-surrogate"
        raw = json.dumps(document, ensure_ascii=True).encode("utf-8")
        rendered = event_cli.render_tail_record(self.fetched(raw), self.contract)
        self.assertEqual(rendered["validation"]["status"], "invalid")
        self.assertIn("subject-invalid-characters", rendered["validation"]["failureCodes"])
        encoded = event_cli.safe_json_dumps(rendered)
        self.assertTrue(all(ord(character) < 128 for character in encoded))
        self.assertIn("\\ud800", encoded)
        json.loads(encoded)

    def test_missing_message_value_is_invalid_annotation_not_crash(self):
        rendered = event_cli.render_tail_record(self.fetched(None), self.contract)
        self.assertEqual(rendered["validation"]["status"], "invalid")
        self.assertIn("message-value-missing", rendered["validation"]["failureCodes"])
        self.assertIsNone(rendered["decoded"])
        self.assertIn("decodeError", rendered)
        json.loads(event_cli.safe_json_dumps(rendered))

    def test_unrelated_tail_topic_is_rejected_before_broker_configuration(self):
        code, stdout, stderr = invoke_cli(["tail", "unrelated.topic"], environ={})
        self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
        self.assertEqual(stdout, "")
        self.assertIn("disallowed topic", stderr)

    def test_tail_missing_broker_configuration_fails_before_client_creation(self):
        code, stdout, stderr = invoke_cli(["tail", SMOKE_TOPIC], environ={})
        self.assertEqual(code, event_cli.EXIT_CONFIGURATION_ERROR)
        self.assertEqual(stdout, "")
        self.assertIn(event_cli.BOOTSTRAP_SERVERS_ENV, stderr)
        self.assertIn("No default bootstrap URL", stderr)

    def test_tail_consumer_config_disables_group_offset_state_and_auto_creation(self):
        with mock.patch.object(event_cli, "Consumer") as consumer_class:
            event_cli.create_tail_consumer(["lenovo.local:9092"])
        config = consumer_class.call_args.args[0]
        self.assertEqual(config["enable.auto.commit"], False)
        self.assertEqual(config["enable.auto.offset.store"], False)
        self.assertEqual(config["allow.auto.create.topics"], False)
        self.assertTrue(config["group.id"].startswith("ai-factory-event-cli-tail-"))
        self.assertEqual(config["enable.partition.eof"], True)

    def test_tail_rejects_nonpositive_count_as_argument_error(self):
        code, stdout, stderr = invoke_cli(
            ["tail", "--count", "0", SMOKE_TOPIC], environ={}
        )
        self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
        self.assertEqual(stdout, "")
        self.assertIn("positive integer", stderr)


if __name__ == "__main__":
    unittest.main()


# MP-operator-flows: the resolve-intervention and lint-intake subcommand tests
# live in the shared offline-fixture style module and are re-exported here so
# they execute as part of the canonical event CLI test module as well.
from tests.test_operator_cli_extensions import (  # noqa: E402,F401
    ComposeResolutionTest,
    FindOpenInterventionsTest,
    LintIntakeCommandTest,
    ResolveInterventionCommandTest,
)
