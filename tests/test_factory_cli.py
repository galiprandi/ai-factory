"""Offline tests for the unified ``factory`` operator CLI and the ai_factory_ops SDK.

Covers the pitch acceptance criteria that are verifiable offline:

- the discover manifest is mechanically complete: every registered command
  appears with parameters and at least one example (drift fails here);
- every verb output envelope is valid JSON with a schema version;
- instructional-error behavior for unknown-verb, missing-param, invalid-enum,
  and SDK-level usage errors;
- write verbs validate without publishing in dry-run mode (no broker touched);
- the resolve verb's live enum discovery surface against a fixture projection.
"""

from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPOSITORY_ROOT))
sys.path.insert(0, str(REPOSITORY_ROOT / "scripts"))

import importlib.util  # noqa: E402
from importlib.machinery import SourceFileLoader  # noqa: E402

_spec = importlib.util.spec_from_loader(
    "factory_cli", SourceFileLoader("factory_cli", str(REPOSITORY_ROOT / "scripts" / "factory"))
)
factory_cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(factory_cli)  # noqa: E402
from ai_factory_ops.commands import COMMANDS, command_index  # noqa: E402
from ai_factory_ops.manifest import build_manifest  # noqa: E402
from ai_factory_ops import ops  # noqa: E402


def run_cli(argv: list[str]) -> tuple[int, dict, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = factory_cli.main(argv)
    out = stdout.getvalue().strip()
    document = json.loads(out.splitlines()[0] if out.count("\n") else out) if out.startswith("{") is False else json.loads(out)
    return code, document, stderr.getvalue()


class ManifestCompletenessTest(unittest.TestCase):
    """The manifest-vs-registry drift guard required by the pitch."""

    def test_every_registered_command_appears_in_manifest(self):
        manifest = build_manifest()
        names = {command["name"] for command in manifest["commands"]}
        registered = {command["name"] for command in COMMANDS}
        self.assertEqual(names, registered, "manifest and registry diverged")

    def test_every_manifest_command_has_params_and_examples(self):
        manifest = build_manifest()
        for command in manifest["commands"]:
            with self.subTest(command=command["name"]):
                self.assertIn("parameters", command)
                self.assertTrue(command["examples"], f"{command['name']} lacks examples")
                self.assertTrue(command["synopsis"].strip())
                self.assertTrue(command["output_schema"].startswith("urn:ai-factory:cli:"))
                self.assertEqual(command["invocation"], f"factory {command['name']}")

    def test_manifest_parameters_carry_type_required_default(self):
        manifest = build_manifest()
        for command in manifest["commands"]:
            for param in command["parameters"]:
                with self.subTest(command=command["name"], param=param["name"]):
                    for key in ("name", "type", "required", "default", "description"):
                        self.assertIn(key, param)
                    if param["type"] == "enum":
                        self.assertIn("enum", param)
                        self.assertTrue(param["enum"])

    def test_manifest_carries_schema_version(self):
        manifest = build_manifest()
        self.assertIsInstance(manifest["manifest_schema_version"], int)
        self.assertIsInstance(manifest["envelope"]["schema_version"], int)

    def test_every_write_command_has_dry_run_param(self):
        for command in COMMANDS:
            if not command.get("write"):
                continue
            with self.subTest(command=command["name"]):
                names = [p["name"] for p in command["params"]]
                self.assertIn("--dry-run", names, f"write verb {command['name']} lacks --dry-run")

    def test_every_example_parses_as_invocable_shape(self):
        """Examples must reference real commands — no example may drift to a phantom verb."""
        index = command_index()
        manifest = build_manifest()
        for command in manifest["commands"]:
            for example in command["examples"]:
                tokens = example.split()
                self.assertEqual(tokens[0], "factory")
                # longest-match command reconstruction
                candidate2 = " ".join(tokens[1:3])
                candidate1 = tokens[1]
                self.assertTrue(
                    candidate2 in index or candidate1 in index,
                    f"example {example!r} references an unknown command",
                )

    def test_discover_cli_output_is_valid_versioned_json(self):
        code, document, _ = run_cli(["discover"])
        self.assertEqual(code, 0)
        self.assertEqual(document["status"], "ok")
        self.assertIsInstance(document["schema_version"], int)
        self.assertEqual(document["command"], "discover")
        self.assertIn("commands", document["data"])


class InstructionalErrorTest(unittest.TestCase):
    def test_unknown_verb_exits_nonzero_with_corrective_content(self):
        code, document, stderr = run_cli(["frobulate"])
        self.assertNotEqual(code, 0)
        self.assertEqual(document["status"], "error")
        self.assertEqual(document["error"]["code"], "usage-error")
        self.assertIn("factory discover", json.dumps(document["error"]))

    def test_missing_required_param_reports_correct_usage(self):
        code, document, _ = run_cli(["cancel", "3fa85f64-5717-4562-b3fc-2c963f66afa6"])
        self.assertNotEqual(code, 0)
        self.assertEqual(document["error"]["code"], "usage-error")
        self.assertIn("factory discover", document["error"]["hint"])

    def test_invalid_enum_exits_nonzero_with_discover_pointer(self):
        code, document, _ = run_cli(["chains", "list", "--state", "bogus"])
        self.assertNotEqual(code, 0)
        self.assertEqual(document["error"]["code"], "usage-error")
        self.assertIn("factory discover", document["error"]["hint"])

    def test_non_uuid_cancellation_target_is_instructional(self):
        code, document, _ = run_cli(["cancel", "not-a-uuid", "--reason", "x"])
        self.assertNotEqual(code, 0)
        self.assertEqual(document["error"]["code"], "usage-error")
        self.assertIn("factory chains list", document["error"]["message"])
        self.assertEqual(document["error"]["correct_usage"], "factory cancel correlation_id --reason <string>")

    def test_resolve_without_resolution_points_at_show(self):
        code, document, _ = run_cli(["resolve", "3fa85f64-5717-4562-b3fc-2c963f66afa6"])
        self.assertNotEqual(code, 0)
        self.assertIn("--show", document["error"]["message"])

    def test_no_command_lists_available_commands(self):
        code, document, _ = run_cli([])
        self.assertNotEqual(code, 0)
        self.assertIn("discover", document["error"]["message"])


class DryRunPublicationTest(unittest.TestCase):
    """Write verbs validate fully without ever constructing a publisher."""

    def test_cancel_dry_run_validates_and_publishes_nothing(self):
        with mock.patch("ai_factory_ops.ops.EventPublisher") as publisher:
            code, document, _ = run_cli([
                "cancel", "3fa85f64-5717-4562-b3fc-2c963f66afa6",
                "--reason", "superseded", "--dry-run",
            ])
        self.assertEqual(code, 0)
        publisher.assert_not_called()
        data = document["data"]
        self.assertTrue(data["dry_run"])
        self.assertFalse(data["published"])
        self.assertEqual(data["validation"]["status"], "valid")
        self.assertEqual(data["event"]["type"], "ai_factory.work_cancellation.requested.v1")

    def test_merge_declare_dry_run(self):
        with mock.patch("ai_factory_ops.ops.EventPublisher") as publisher:
            code, document, _ = run_cli([
                "merge", "declare", "--pr", "27",
                "--commit", "0123456789abcdef0123456789abcdef01234567", "--dry-run",
            ])
        self.assertEqual(code, 0)
        publisher.assert_not_called()
        self.assertEqual(document["data"]["event"]["type"], "ai_factory.merge.completed.v2")

    def test_pitch_submit_dry_run(self):
        pitch = Path(self.id().replace(".", "_") + ".md")
        try:
            pitch.write_text("# Approved pitch\n\nDo the thing.\n", encoding="utf-8")
            with mock.patch("ai_factory_ops.ops.EventPublisher") as publisher:
                code, document, _ = run_cli(["pitch", "submit", str(pitch), "--dry-run"])
            self.assertEqual(code, 0)
            publisher.assert_not_called()
            self.assertEqual(document["data"]["event"]["type"], "ai_factory.pitch.approved.v1")
        finally:
            pitch.unlink(missing_ok=True)

    def test_pitch_submit_rejects_empty_file_before_any_publish(self):
        pitch = Path(self.id().replace(".", "_") + ".md")
        try:
            pitch.write_text("   \n", encoding="utf-8")
            with mock.patch("ai_factory_ops.ops.EventPublisher") as publisher:
                code, document, _ = run_cli(["pitch", "submit", str(pitch), "--dry-run"])
            self.assertNotEqual(code, 0)
            publisher.assert_not_called()
            self.assertEqual(document["error"]["code"], "usage-error")
        finally:
            pitch.unlink(missing_ok=True)

    def test_merge_declare_rejects_nonpositive_pr(self):
        code, document, _ = run_cli([
            "merge", "declare", "--pr", "0",
            "--commit", "0123456789abcdef0123456789abcdef01234567", "--dry-run",
        ])
        self.assertNotEqual(code, 0)
        self.assertEqual(document["error"]["code"], "usage-error")


class ResolveEnumDiscoveryTest(unittest.TestCase):
    """Live enum discovery: `resolve --show` describes what one intervention expects."""

    REQUEST_ID = "11111111-2222-3333-4444-555555555555"

    def _fixture_facts(self):
        return (
            {
                "id": self.REQUEST_ID,
                "correlationid": self.REQUEST_ID,
                "type": "ai_factory.human_intervention.requested.v1",
                "time": "2027-01-01T00:00:00Z",
                "actor": "urn:ai-factory:actor:liveness-supervisor",
                "data": {
                    "summary": "dispatcher heartbeat stale",
                    "context": "silent beyond window",
                    "options": ["restart the dispatcher process", "accept the silence"],
                },
            },
        )

    def test_show_describes_options_and_resolution_contract(self):
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=list(self._fixture_facts())):
            result = ops.show_intervention(self.REQUEST_ID, database=":memory:")
        self.assertEqual(result["options"], ["restart the dispatcher process", "accept the silence"])
        self.assertFalse(result["already_resolved"])
        self.assertIn("factory resolve", result["how_to_resolve"])
        self.assertIn("--option", result["how_to_resolve"])

    def test_show_unknown_intervention_is_instructional(self):
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=[]):
            with self.assertRaises(ops.OpsUsageError) as ctx:
                ops.show_intervention(self.REQUEST_ID, database=":memory:")
        self.assertIn("factory status", str(ctx.exception))

    def test_resolve_rejects_option_outside_declared_choices(self):
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=list(self._fixture_facts())):
            with self.assertRaises(ops.OpsUsageError) as ctx:
                ops.resolve_intervention(
                    self.REQUEST_ID,
                    resolution="done",
                    option="invented option",
                    dry_run=True,
                    database=":memory:",
                )
        message = str(ctx.exception)
        self.assertIn("invented option", message)
        self.assertIn("restart the dispatcher process", message)

    def test_resolve_dry_run_is_caused_by_request(self):
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=list(self._fixture_facts())), \
             mock.patch("ai_factory_ops.ops.EventPublisher") as publisher:
            result = ops.resolve_intervention(
                self.REQUEST_ID,
                resolution="restarted dispatcher",
                option="restart the dispatcher process",
                guidance="watch the heartbeat",
                dry_run=True,
                database=":memory:",
            )
        publisher.assert_not_called()
        self.assertTrue(result["dry_run"])
        self.assertFalse(result["published"])
        self.assertEqual(result["event"]["type"], "ai_factory.human_intervention.resolved.v1")
        self.assertEqual(result["event"]["correlationid"], self.REQUEST_ID)
        self.assertIsNotNone(result["event"]["causationid"])

    def test_resolve_unknown_intervention_refuses_to_publish(self):
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=[]):
            with self.assertRaises(ops.OpsUsageError):
                ops.resolve_intervention(
                    self.REQUEST_ID, resolution="done", dry_run=True, database=":memory:"
                )


class SdkNoPrintTest(unittest.TestCase):
    """The SDK is the reusable core: it must never print."""

    def test_sdk_write_verbs_never_print(self):
        stdout = io.StringIO()
        with redirect_stdout(stdout), mock.patch("ai_factory_ops.ops.EventPublisher"):
            ops.cancel_work("3fa85f64-5717-4562-b3fc-2c963f66afa6", reason="x", dry_run=True)
            ops.declare_merge(pr_number=1, commit="abc", repository="o/r", dry_run=True)
        self.assertEqual(stdout.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
