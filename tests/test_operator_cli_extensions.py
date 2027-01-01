"""Offline tests for the resolve-intervention and lint-intake CLI subcommands.

These tests exercise the real CLI entry point in-process. Bus replay is
replaced at the operational-projection boundary, the publisher boundary is
mocked exactly as in the publish tests, and intake lint cloning is replaced
with a local fixture checkout. No test requires a broker, a network, or
GitHub.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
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
from ai_factory_events.operator_tools import (  # noqa: E402
    REDISPATCH_RESOLUTION,
    compose_intervention_resolution,
    find_open_interventions,
)

RESOLVED_TYPE = "ai_factory.human_intervention.resolved.v1"
REQUESTED_TYPE = "ai_factory.human_intervention.requested.v1"
SMOKE_TOPIC = "ai-factory.smoke.v1"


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


def request_event(
    request_id: str,
    correlation_id: str,
    *,
    summary: str = "Fix the stuck job",
    context: str = "The job exhausted retries.",
    time: str = "2026-01-01T10:00:00Z",
) -> dict:
    return {
        "id": request_id,
        "type": REQUESTED_TYPE,
        "correlationid": correlation_id,
        "time": time,
        "actor": "urn:ai-factory:actor:dispatcher",
        "data": {"summary": summary, "context": context, "options": ["retry", "abandon"]},
    }


def resolution_event(resolution_id: str, request_id: str, correlation_id: str) -> dict:
    return {
        "id": resolution_id,
        "type": RESOLVED_TYPE,
        "correlationid": correlation_id,
        "causationid": request_id,
        "time": "2026-01-01T11:00:00Z",
        "data": {"resolution": "resolved in test"},
    }


def arrange_publisher(publisher_class: mock.MagicMock) -> mock.MagicMock:
    publisher = mock.MagicMock(name="publisher")
    publisher.publish.return_value = SimpleNamespace(
        topic=SMOKE_TOPIC, partition=0, offset=42
    )
    publisher_class.return_value.__enter__.return_value = publisher
    return publisher


class FindOpenInterventionsTest(unittest.TestCase):
    def test_unresolved_request_is_open_with_chain_correlation(self):
        correlation = str(uuid.uuid4())
        request_id = str(uuid.uuid4())
        events = [request_event(request_id, correlation)]
        open_list = find_open_interventions(events)
        self.assertEqual(len(open_list), 1)
        entry = open_list[0]
        self.assertEqual(entry["request_id"], request_id)
        self.assertEqual(entry["correlation_id"], correlation)
        self.assertEqual(entry["title"], "Fix the stuck job")
        self.assertEqual(entry["reason"], "The job exhausted retries.")
        self.assertEqual(entry["time"], "2026-01-01T10:00:00Z")

    def test_resolved_request_is_not_open(self):
        correlation = str(uuid.uuid4())
        request_id = str(uuid.uuid4())
        events = [
            request_event(request_id, correlation),
            resolution_event(str(uuid.uuid4()), request_id, correlation),
        ]
        self.assertEqual(find_open_interventions(events), [])

    def test_second_request_stays_open_when_first_is_resolved(self):
        correlation = str(uuid.uuid4())
        first = str(uuid.uuid4())
        second = str(uuid.uuid4())
        events = [
            request_event(first, correlation),
            resolution_event(str(uuid.uuid4()), first, correlation),
            request_event(second, correlation, time="2026-01-01T12:00:00Z"),
        ]
        open_list = find_open_interventions(events)
        self.assertEqual([entry["request_id"] for entry in open_list], [second])


class ComposeResolutionTest(unittest.TestCase):
    def test_resolution_has_correct_correlation_and_causation(self):
        correlation = str(uuid.uuid4())
        request_id = str(uuid.uuid4())
        request = find_open_interventions([request_event(request_id, correlation)])[0]
        event = compose_intervention_resolution(
            request,
            resolution="Operator fixed it.",
            actor="urn:ai-factory:actor:operator.test",
            source="urn:ai-factory:producer:event-cli",
        )
        self.assertEqual(event["type"], RESOLVED_TYPE)
        self.assertEqual(event["correlationid"], correlation)
        self.assertEqual(event["causationid"], request_id)
        self.assertEqual(event["data"], {"resolution": "Operator fixed it."})
        self.assertEqual(event["subject"], f"intervention/{request_id}")

    def test_empty_resolution_is_rejected(self):
        correlation = str(uuid.uuid4())
        request_id = str(uuid.uuid4())
        request = find_open_interventions([request_event(request_id, correlation)])[0]
        with self.assertRaises(Exception):
            compose_intervention_resolution(
                request,
                resolution="   ",
                actor="urn:ai-factory:actor:operator.test",
                source="urn:ai-factory:producer:event-cli",
            )


def patched_projection(events: list[dict]):
    return mock.patch.object(event_cli, "load_projection_events", return_value=events)


class ResolveInterventionCommandTest(unittest.TestCase):
    def test_listing_open_interventions_needs_no_actor(self):
        correlation = str(uuid.uuid4())
        request_id = str(uuid.uuid4())
        events = [request_event(request_id, correlation)]
        with patched_projection(events):
            code, stdout, stderr = invoke_cli(
                ["resolve-intervention", "--database", "/tmp/x.sqlite"]
            )
        self.assertEqual(code, 0, stderr)
        report = json.loads(stdout)
        self.assertEqual(report["status"], "listed")
        self.assertEqual(report["openInterventionCount"], 1)
        entry = report["openInterventions"][0]
        self.assertEqual(entry["request_id"], request_id)
        self.assertEqual(entry["correlation_id"], correlation)
        self.assertEqual(entry["title"], "Fix the stuck job")
        self.assertEqual(entry["reason"], "The job exhausted retries.")
        self.assertEqual(entry["time"], "2026-01-01T10:00:00Z")

    def test_empty_listing_reports_zero_open(self):
        with patched_projection([]):
            code, stdout, stderr = invoke_cli(["resolve-intervention"])
        self.assertEqual(code, 0, stderr)
        report = json.loads(stdout)
        self.assertEqual(report["openInterventionCount"], 0)
        self.assertEqual(report["openInterventions"], [])

    def test_resolve_publishes_correct_resolution_with_redispatch(self):
        correlation = str(uuid.uuid4())
        request_id = str(uuid.uuid4())
        events = [request_event(request_id, correlation)]
        with patched_projection(events), \
             mock.patch.object(event_cli, "EventPublisher") as publisher_class:
            publisher = arrange_publisher(publisher_class)
            code, stdout, stderr = invoke_cli(
                [
                    "resolve-intervention",
                    "--resolve",
                    request_id,
                    "--redispatch",
                    "--actor",
                    "operator.test",
                    "--topic",
                    SMOKE_TOPIC,
                ],
                environ={event_cli.BOOTSTRAP_SERVERS_ENV: "lenovo.local:9092"},
            )
        self.assertEqual(code, 0, stderr)
        published_event = publisher.publish.call_args.args[0]
        self.assertEqual(published_event["type"], RESOLVED_TYPE)
        self.assertEqual(published_event["correlationid"], correlation)
        self.assertEqual(published_event["causationid"], request_id)
        self.assertEqual(published_event["data"]["resolution"], REDISPATCH_RESOLUTION)
        self.assertEqual(published_event["actor"], "urn:ai-factory:actor:operator.test")
        report = json.loads(stdout)
        self.assertEqual(report["status"], "published")
        self.assertEqual(report["requestId"], request_id)

    def test_resolve_with_custom_resolution_text(self):
        correlation = str(uuid.uuid4())
        request_id = str(uuid.uuid4())
        events = [request_event(request_id, correlation)]
        with patched_projection(events), \
             mock.patch.object(event_cli, "EventPublisher") as publisher_class:
            publisher = arrange_publisher(publisher_class)
            code, stdout, stderr = invoke_cli(
                [
                    "resolve-intervention",
                    "--resolve",
                    request_id,
                    "--resolution",
                    "Abandon this work item.",
                    "--actor",
                    "operator.test",
                    "--topic",
                    SMOKE_TOPIC,
                ],
                environ={event_cli.BOOTSTRAP_SERVERS_ENV: "lenovo.local:9092"},
            )
        self.assertEqual(code, 0, stderr)
        published_event = publisher.publish.call_args.args[0]
        self.assertEqual(published_event["data"]["resolution"], "Abandon this work item.")

    def test_resolve_unknown_request_id_fails_clearly_and_publishes_nothing(self):
        with patched_projection([]), \
             mock.patch.object(event_cli, "EventPublisher") as publisher_class:
            publisher = arrange_publisher(publisher_class)
            code, stdout, stderr = invoke_cli(
                [
                    "resolve-intervention",
                    "--resolve",
                    str(uuid.uuid4()),
                    "--redispatch",
                    "--actor",
                    "operator.test",
                    "--topic",
                    SMOKE_TOPIC,
                ],
                environ={event_cli.BOOTSTRAP_SERVERS_ENV: "lenovo.local:9092"},
            )
        self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
        self.assertIn("no open human intervention request", stderr)
        publisher.publish.assert_not_called()

    def test_resolve_without_resolution_or_redispatch_is_usage_error(self):
        correlation = str(uuid.uuid4())
        request_id = str(uuid.uuid4())
        with patched_projection([request_event(request_id, correlation)]):
            code, stdout, stderr = invoke_cli(
                [
                    "resolve-intervention",
                    "--resolve",
                    request_id,
                    "--actor",
                    "operator.test",
                    "--topic",
                    SMOKE_TOPIC,
                ],
                environ={event_cli.BOOTSTRAP_SERVERS_ENV: "lenovo.local:9092"},
            )
        self.assertEqual(code, event_cli.EXIT_USAGE_ERROR)
        self.assertIn("--resolution", stderr)


def make_fixture_repo(root: Path) -> Path:
    """Create a local git fixture repository with README.md and src/app.js."""

    repo = root / "fixture-repo"
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@test"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=repo, check=True)
    (repo / "README.md").write_text("# fixture\n", encoding="utf-8")
    (repo / "src").mkdir()
    (repo / "src" / "app.js").write_text("// fixture\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "initial"], cwd=repo, check=True)
    return repo


def intake_payload(work_text: str, repository: str) -> dict:
    return {
        "title": "Test intake",
        "work_text": work_text,
        "target_repository": repository,
        "base_branch": "main",
    }


def write_json(path: Path, document: dict) -> str:
    path.write_text(json.dumps(document), encoding="utf-8")
    return str(path)


class LintIntakeCommandTest(unittest.TestCase):
    def invoke_lint(self, data_file: str, extra: list[str] | None = None):
        argv = ["lint-intake", "--data-file", data_file]
        argv.extend(extra or [])
        return invoke_cli(argv)

    def test_lint_passes_on_valid_existing_references(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = make_fixture_repo(Path(directory))
            payload = intake_payload(
                "Modify the existing src/app.js entry point and update README.md.",
                str(repo),
            )
            data_file = write_json(Path(directory) / "intake.json", payload)
            code, stdout, stderr = self.invoke_lint(
                data_file, ["--repo-root", str(repo)]
            )
        self.assertEqual(code, 0, stderr)
        report = json.loads(stdout)
        self.assertEqual(report["status"], "pass")
        self.assertTrue(report["schema_valid"])
        self.assertEqual(report["hard_failures"], [])
        references = report["mechanical_report"]["explicit_references"]
        by_path = {ref["path"]: ref for ref in references}
        self.assertTrue(by_path["src/app.js"]["exists"])

    def test_lint_fails_on_missing_referenced_existing_path(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = make_fixture_repo(Path(directory))
            payload = intake_payload(
                "Modify the existing src/missing.js module.", str(repo)
            )
            data_file = write_json(Path(directory) / "intake.json", payload)
            code, stdout, stderr = self.invoke_lint(
                data_file, ["--repo-root", str(repo)]
            )
        self.assertEqual(code, event_cli.EXIT_VALIDATION_FAILED)
        report = json.loads(stdout)
        self.assertEqual(report["status"], "fail")
        self.assertIn("existing-reference-missing:src/missing.js", report["hard_failures"])
        self.assertIn("existing-reference-missing", stderr)

    def test_lint_clone_func_path_with_local_remote(self):
        """Without --repo-root, lint clones shallowly from the target URL."""

        with tempfile.TemporaryDirectory() as directory:
            repo = make_fixture_repo(Path(directory))
            payload = intake_payload(
                "Modify the existing src/app.js entry point.", str(repo)
            )
            data_file = write_json(Path(directory) / "intake.json", payload)
            code, stdout, stderr = self.invoke_lint(data_file)
        self.assertEqual(code, 0, stderr)
        report = json.loads(stdout)
        self.assertEqual(report["status"], "pass")
        self.assertIsNone(report["clone_error"])

    def test_lint_fails_on_schema_invalid_payload_missing_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            payload = {"title": "incomplete"}
            data_file = write_json(Path(directory) / "intake.json", payload)
            code, stdout, stderr = self.invoke_lint(data_file)
        self.assertEqual(code, event_cli.EXIT_VALIDATION_FAILED)
        report = json.loads(stdout)
        self.assertEqual(report["status"], "fail")
        self.assertFalse(report["schema_valid"])
        self.assertTrue(report["schema_issues"])
        self.assertIn("payload-schema-invalid", report["hard_failures"])

    def test_lint_fails_on_schema_invalid_payload_extra_field(self):
        with tempfile.TemporaryDirectory() as directory:
            payload = intake_payload("Modify the existing src/app.js.", "owner/repo")
            payload["unexpected"] = "not allowed"
            data_file = write_json(Path(directory) / "intake.json", payload)
            code, stdout, stderr = self.invoke_lint(data_file)
        self.assertEqual(code, event_cli.EXIT_VALIDATION_FAILED)
        report = json.loads(stdout)
        self.assertFalse(report["schema_valid"])

    def test_lint_creation_language_does_not_fail_for_new_files(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = make_fixture_repo(Path(directory))
            payload = intake_payload(
                "Create a new file src/feature.js implementing the feature.",
                str(repo),
            )
            data_file = write_json(Path(directory) / "intake.json", payload)
            code, stdout, stderr = self.invoke_lint(
                data_file, ["--repo-root", str(repo)]
            )
        self.assertEqual(code, 0, stderr)


if __name__ == "__main__":
    unittest.main()
