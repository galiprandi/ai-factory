"""Offline tests for the MP-06 CLI ``ingest`` command.

These tests exercise the real CLI entry point in-process with the single HTTP
seam (``post_ingestion_request``) replaced by test doubles. No test creates a
socket, a Kafka client, or any network access. Success output, machine-readable
API failure surfacing, unreachable-API failure, actor resolution, and pitch
file handling are all proven offline.
"""

from __future__ import annotations

import http.client
import io
import json
import os
import sys
import tempfile
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPOSITORY_ROOT / "scripts" / "events"))

import event_cli  # noqa: E402

PITCH_TEXT = "# Approved pitch: offline ingest test\n\nThis pitch text is offline test content.\n"
PITCH_TITLE = "MP-06 offline ingest test pitch"


def invoke_cli(argv: list[str], environ: dict[str, str] | None = None):
    stdout = io.StringIO()
    stderr = io.StringIO()
    with mock.patch.dict(os.environ, environ or {}, clear=True):
        with redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                code = event_cli.main(argv)
            except SystemExit as error:
                code = error.code if isinstance(error.code, int) else 2
    return code, stdout.getvalue(), stderr.getvalue()


def write_pitch_file(directory: str, content: str | bytes = PITCH_TEXT) -> str:
    path = Path(directory) / "pitch.md"
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")
    return str(path)


SUCCESS_EVENT_ID = str(uuid.uuid4())


def success_response_body() -> bytes:
    event_id = SUCCESS_EVENT_ID
    return json.dumps(
        {
            "status": "published",
            "published": True,
            "event": {
                "id": event_id,
                "correlationid": event_id,
                "type": "ai_factory.pitch.approved.v1",
                "source": "urn:ai-factory:producer:ingestion-api",
                "actor": "urn:ai-factory:actor:human.tester",
            },
            "delivery": {"topic": "ai-factory.smoke.v1", "partition": 0, "offset": 5},
        }
    ).encode("utf-8")


def base_argv(pitch_file: str) -> list[str]:
    return [
        "ingest",
        "--pitch-file",
        pitch_file,
        "--title",
        PITCH_TITLE,
        "--actor",
        "human.tester",
    ]


class IngestHappyPathOfflineTest(unittest.TestCase):
    def test_success_posts_exact_request_and_prints_event_id_and_correlationid(self):
        with tempfile.TemporaryDirectory() as directory:
            pitch_file = write_pitch_file(directory)
            captured = {}

            def fake_post(api_url, body, *, timeout_seconds):
                captured["api_url"] = api_url
                captured["body"] = body
                captured["timeout"] = timeout_seconds
                return 201, success_response_body()

            with mock.patch.object(event_cli, "post_ingestion_request", fake_post):
                code, stdout, stderr = invoke_cli(base_argv(pitch_file))

        self.assertEqual(code, 0, stderr)
        self.assertEqual(stderr, "")
        request = json.loads(captured["body"].decode("utf-8"))
        self.assertEqual(
            request,
            {"actor": "human.tester", "title": PITCH_TITLE, "pitch_text": PITCH_TEXT},
        )
        self.assertTrue(captured["api_url"].endswith("/v1/pitch-approvals"))
        self.assertTrue(captured["api_url"].startswith("http://127.0.0.1:18080"))
        report = json.loads(stdout)
        self.assertEqual(report["command"], "ingest")
        self.assertEqual(report["status"], "published")
        self.assertTrue(report["published"])
        event = json.loads(success_response_body())["event"]
        self.assertEqual(report["event"]["id"], event["id"])
        self.assertEqual(report["event"]["correlationid"], event["correlationid"])
        self.assertEqual(report["delivery"]["offset"], 5)

    def test_api_url_flag_is_respected_and_trailing_slash_collapsed(self):
        with tempfile.TemporaryDirectory() as directory:
            pitch_file = write_pitch_file(directory)
            captured = {}

            def fake_post(api_url, body, *, timeout_seconds):
                captured["api_url"] = api_url
                return 201, success_response_body()

            with mock.patch.object(event_cli, "post_ingestion_request", fake_post):
                code, _stdout, stderr = invoke_cli(
                    base_argv(pitch_file) + ["--api-url", "http://127.0.0.1:9999/"]
                )
        self.assertEqual(code, 0, stderr)
        self.assertEqual(captured["api_url"], "http://127.0.0.1:9999/v1/pitch-approvals")

    def test_actor_environment_fallback_is_used(self):
        with tempfile.TemporaryDirectory() as directory:
            pitch_file = write_pitch_file(directory)
            captured = {}

            def fake_post(api_url, body, *, timeout_seconds):
                captured["body"] = body
                return 201, success_response_body()

            argv = [
                "ingest",
                "--pitch-file",
                pitch_file,
                "--title",
                PITCH_TITLE,
            ]
            with mock.patch.object(event_cli, "post_ingestion_request", fake_post):
                code, _stdout, stderr = invoke_cli(
                    argv, environ={event_cli.ACTOR_ENV: "human.envtester"}
                )
        self.assertEqual(code, 0, stderr)
        request = json.loads(captured["body"].decode("utf-8"))
        self.assertEqual(request["actor"], "human.envtester")


class IngestFailClosedOfflineTest(unittest.TestCase):
    def test_missing_actor_fails_before_any_http_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            pitch_file = write_pitch_file(directory)
            argv = ["ingest", "--pitch-file", pitch_file, "--title", PITCH_TITLE]
            with mock.patch.object(event_cli, "post_ingestion_request") as post:
                code, stdout, stderr = invoke_cli(argv)
        self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
        self.assertEqual(stdout, "")
        self.assertIn("missing actor identity", stderr)
        post.assert_not_called()

    def test_unreadable_pitch_file_fails_before_any_http_attempt(self):
        argv = [
            "ingest",
            "--pitch-file",
            "/definitely/not/a/pitch.md",
            "--title",
            PITCH_TITLE,
            "--actor",
            "human.tester",
        ]
        with mock.patch.object(event_cli, "post_ingestion_request") as post:
            code, stdout, stderr = invoke_cli(argv)
        self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
        self.assertEqual(stdout, "")
        self.assertIn("cannot read pitch file", stderr)
        post.assert_not_called()

    def test_non_utf8_pitch_file_fails_before_any_http_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            pitch_file = write_pitch_file(directory, b"\xff\xfe binary garbage")
            with mock.patch.object(event_cli, "post_ingestion_request") as post:
                code, stdout, stderr = invoke_cli(base_argv(pitch_file))
        self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
        self.assertEqual(stdout, "")
        self.assertIn("not valid UTF-8", stderr)
        post.assert_not_called()

    def test_unreachable_api_is_clear_nonzero_without_fabricated_success(self):
        with tempfile.TemporaryDirectory() as directory:
            pitch_file = write_pitch_file(directory)

            def unreachable(api_url, body, *, timeout_seconds):
                raise event_cli.IngestionApiUnreachable(
                    "ingestion API at http://127.0.0.1:1 is unreachable"
                )

            with mock.patch.object(event_cli, "post_ingestion_request", unreachable):
                code, stdout, stderr = invoke_cli(base_argv(pitch_file))
        self.assertEqual(code, event_cli.EXIT_INGESTION_UNREACHABLE)
        self.assertEqual(stdout, "")
        self.assertIn("unreachable", stderr)
        self.assertNotIn("published", stdout)

    def test_validation_failure_response_surfaces_machine_codes(self):
        with tempfile.TemporaryDirectory() as directory:
            pitch_file = write_pitch_file(directory)
            failure_body = json.dumps(
                {
                    "status": "invalid",
                    "published": False,
                    "validation": {
                        "status": "invalid",
                        "failureCodes": ["payload-schema-violation"],
                        "failures": [
                            {"code": "payload-schema-violation", "message": "title is required"}
                        ],
                    },
                }
            ).encode("utf-8")

            def rejected(api_url, body, *, timeout_seconds):
                return 422, failure_body

            with mock.patch.object(event_cli, "post_ingestion_request", rejected):
                code, stdout, stderr = invoke_cli(base_argv(pitch_file))
        self.assertEqual(code, event_cli.EXIT_INGESTION_REJECTED)
        report = json.loads(stdout)
        self.assertEqual(report["status"], "rejected")
        self.assertFalse(report["published"])
        self.assertEqual(report["httpStatus"], 422)
        self.assertIn("payload-schema-violation", report["validation"]["failureCodes"])
        self.assertIn("payload-schema-violation", stderr)

    def test_request_error_response_surfaces_machine_error_code(self):
        with tempfile.TemporaryDirectory() as directory:
            pitch_file = write_pitch_file(directory)
            failure_body = json.dumps(
                {
                    "status": "error",
                    "published": False,
                    "error": {"code": "event-publish-failed", "message": "broker down"},
                }
            ).encode("utf-8")

            def rejected(api_url, body, *, timeout_seconds):
                return 503, failure_body

            with mock.patch.object(event_cli, "post_ingestion_request", rejected):
                code, stdout, stderr = invoke_cli(base_argv(pitch_file))
        self.assertEqual(code, event_cli.EXIT_INGESTION_REJECTED)
        report = json.loads(stdout)
        self.assertEqual(report["errorCode"], "event-publish-failed")
        self.assertIn("event-publish-failed", stderr)

    def test_non_machine_readable_error_response_still_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            pitch_file = write_pitch_file(directory)

            def rejected(api_url, body, *, timeout_seconds):
                return 500, b"<html>proxy exploded</html>"

            with mock.patch.object(event_cli, "post_ingestion_request", rejected):
                code, stdout, stderr = invoke_cli(base_argv(pitch_file))
        self.assertEqual(code, event_cli.EXIT_INGESTION_REJECTED)
        report = json.loads(stdout)
        self.assertEqual(report["httpStatus"], 500)
        self.assertFalse(report["published"])
        self.assertIn("not the machine-readable API failure shape", stderr)

    def test_malformed_201_response_never_reports_success(self):
        with tempfile.TemporaryDirectory() as directory:
            pitch_file = write_pitch_file(directory)

            def odd(api_url, body, *, timeout_seconds):
                return 201, b"{}"

            with mock.patch.object(event_cli, "post_ingestion_request", odd):
                code, stdout, stderr = invoke_cli(base_argv(pitch_file))
        self.assertEqual(code, event_cli.EXIT_INGESTION_REJECTED)
        self.assertEqual(stdout, "")
        self.assertIn("may or may not be ingested", stderr)

    def test_transport_malformed_response_is_ambiguous_not_internal_error(self):
        transport_failures = [
            http.client.BadStatusLine("not-a-status-line"),
            http.client.IncompleteRead(b"partial"),
            http.client.RemoteDisconnected("dropped"),
        ]
        for failure in transport_failures:
            with self.subTest(failure=type(failure).__name__):
                with tempfile.TemporaryDirectory() as directory:
                    pitch_file = write_pitch_file(directory)
                    with mock.patch.object(
                        event_cli.urllib.request, "urlopen", side_effect=failure
                    ):
                        code, stdout, stderr = invoke_cli(base_argv(pitch_file))
                self.assertEqual(code, event_cli.EXIT_INGESTION_REJECTED)
                self.assertEqual(stdout, "")
                self.assertIn("may or may not be ingested", stderr)
                self.assertIn("inspect the bus with tail before retrying", stderr)
                self.assertNotIn("unexpected internal failure", stderr)

    def test_before_send_http_client_state_failure_remains_unreachable(self):
        with tempfile.TemporaryDirectory() as directory:
            pitch_file = write_pitch_file(directory)
            failure = http.client.CannotSendRequest("request state prevents sending")
            with mock.patch.object(
                event_cli.urllib.request, "urlopen", side_effect=failure
            ):
                code, stdout, stderr = invoke_cli(base_argv(pitch_file))
        self.assertEqual(code, event_cli.EXIT_INGESTION_UNREACHABLE)
        self.assertEqual(stdout, "")
        self.assertIn("could not be sent", stderr)
        self.assertNotIn("unexpected internal failure", stderr)

    def test_surrogate_in_pitch_file_argv_is_clean_usage_error(self):
        argv = base_argv("/tmp/nonexistent-\udcff-pitch.md")
        with mock.patch.object(event_cli, "post_ingestion_request") as post:
            code, stdout, stderr = invoke_cli(argv)
        self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
        self.assertEqual(stdout, "")
        self.assertIn("surrogate code point", stderr)
        self.assertNotIn("UnicodeEncodeError", stderr)
        post.assert_not_called()

    def test_surrogate_in_title_argv_is_clean_usage_error(self):
        with tempfile.TemporaryDirectory() as directory:
            pitch_file = write_pitch_file(directory)
            argv = base_argv(pitch_file)
            argv[argv.index("--title") + 1] = "bad-\udcff-title"
            with mock.patch.object(event_cli, "post_ingestion_request") as post:
                code, stdout, stderr = invoke_cli(argv)
        self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
        self.assertEqual(stdout, "")
        self.assertIn("surrogate code point", stderr)
        self.assertNotIn("UnicodeEncodeError", stderr)
        post.assert_not_called()

    def test_surrogate_in_actor_environment_is_clean_usage_error(self):
        with tempfile.TemporaryDirectory() as directory:
            pitch_file = write_pitch_file(directory)
            argv = [
                "ingest",
                "--pitch-file",
                pitch_file,
                "--title",
                PITCH_TITLE,
            ]
            with mock.patch.object(event_cli, "post_ingestion_request") as post:
                code, stdout, stderr = invoke_cli(
                    argv, environ={event_cli.ACTOR_ENV: "human.bad\udcff"}
                )
        self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
        self.assertEqual(stdout, "")
        self.assertIn("surrogate code point", stderr)
        self.assertNotIn("UnicodeEncodeError", stderr)
        post.assert_not_called()

    def test_non_http_api_url_is_usage_error_before_any_http_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            pitch_file = write_pitch_file(directory)
            with mock.patch.object(event_cli, "post_ingestion_request") as post:
                code, stdout, stderr = invoke_cli(
                    base_argv(pitch_file) + ["--api-url", "ftp://example"]
                )
        self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
        self.assertEqual(stdout, "")
        self.assertIn("http(s) URL", stderr)
        post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
