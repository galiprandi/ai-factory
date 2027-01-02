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
            pitch.write_text(
                "---\ntarget_repository: example/repo\nbase_branch: main\n---\n\n"
                "# Approved pitch\n\nDo the thing.\n",
                encoding="utf-8",
            )
            with mock.patch("ai_factory_ops.ops.EventPublisher") as publisher:
                code, document, _ = run_cli(["pitch", "submit", str(pitch), "--dry-run"])
            self.assertEqual(code, 0)
            publisher.assert_not_called()
            # Registration is the single enforced intake path: submit must never
            # bypass the reactor with a direct pitch.approved publication.
            self.assertEqual(document["data"]["event"]["type"], "ai_factory.reactor.work_registered.v1")
        finally:
            pitch.unlink(missing_ok=True)

    def test_pitch_submit_rejects_missing_routing_block_before_any_publish(self):
        pitch = Path(self.id().replace(".", "_") + ".md")
        try:
            pitch.write_text("# Approved pitch\n\nDo the thing.\n", encoding="utf-8")
            with mock.patch("ai_factory_ops.ops.EventPublisher") as publisher:
                code, document, _ = run_cli(["pitch", "submit", str(pitch), "--dry-run"])
            self.assertNotEqual(code, 0)
            publisher.assert_not_called()
            self.assertEqual(document["error"]["code"], "usage-error")
            self.assertIn("routing block", document["error"]["message"])
        finally:
            pitch.unlink(missing_ok=True)

    def test_pitch_submit_dry_run_with_dependencies(self):
        pitch = Path(self.id().replace(".", "_") + ".md")
        try:
            pitch.write_text(
                "---\ntarget_repository: example/repo\nbase_branch: main\n---\n\n"
                "# Approved pitch\n\nDo the thing.\n",
                encoding="utf-8",
            )
            with mock.patch("ai_factory_ops.ops.EventPublisher") as publisher:
                code, document, _ = run_cli([
                    "pitch", "submit", str(pitch), "--dry-run",
                    "--dependency", "11111111-2222-4333-8444-555555555555",
                ])
            self.assertEqual(code, 0)
            publisher.assert_not_called()
            self.assertEqual(document["data"]["event"]["type"], "ai_factory.reactor.work_registered.v1")
        finally:
            pitch.unlink(missing_ok=True)

    def test_pitch_submit_rejects_malformed_dependency_before_any_publish(self):
        pitch = Path(self.id().replace(".", "_") + ".md")
        try:
            pitch.write_text(
                "---\ntarget_repository: example/repo\nbase_branch: main\n---\n\ntext\n",
                encoding="utf-8",
            )
            with mock.patch("ai_factory_ops.ops.EventPublisher") as publisher:
                code, document, _ = run_cli([
                    "pitch", "submit", str(pitch), "--dry-run", "--dependency", "not-a-uuid",
                ])
            self.assertNotEqual(code, 0)
            publisher.assert_not_called()
            self.assertEqual(document["error"]["code"], "usage-error")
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


class StatusTerminalFoldingTest(unittest.TestCase):
    """Regression: factory status folds terminal chains out of the live board.

    Fixture chains cover merge.completed, cancellation.applied, and the
    not-buildable intake verdict — all must be terminal, never reported as
    in-flight — while genuinely in-flight chains stay on the concise board.
    """

    MERGED_CHAIN = "aaaaaaaa-0000-0000-0000-000000000001"
    CANCELLED_CHAIN = "aaaaaaaa-0000-0000-0000-000000000002"
    REJECTED_CHAIN = "aaaaaaaa-0000-0000-0000-000000000003"
    LIVE_CHAIN = "aaaaaaaa-0000-0000-0000-000000000004"

    def _fixture_facts(self):
        return [
            {
                "id": self.MERGED_CHAIN,
                "correlationid": self.MERGED_CHAIN,
                "type": "ai_factory.pitch.approved.v1",
                "time": "2026-12-31T09:00:00Z",
                "data": {"title": "merged work", "pitch_text": "x"},
            },
            {
                "id": "bbbbbbbb-0000-0000-0000-000000000001",
                "correlationid": self.MERGED_CHAIN,
                "type": "ai_factory.merge.completed.v2",
                "time": "2026-12-31T10:00:00Z",
                "data": {"repository": "o/r", "summary": "merged", "commit": "abc", "pr_number": 1},
            },
            {
                "id": self.CANCELLED_CHAIN,
                "correlationid": self.CANCELLED_CHAIN,
                "type": "ai_factory.pitch.approved.v1",
                "time": "2026-12-31T09:00:00Z",
                "data": {"title": "cancelled work", "pitch_text": "x"},
            },
            {
                "id": "bbbbbbbb-0000-0000-0000-000000000002",
                "correlationid": self.CANCELLED_CHAIN,
                "type": "ai_factory.work_cancellation.applied.v2",
                "time": "2026-12-31T10:00:00Z",
                "data": {"work_id": self.CANCELLED_CHAIN, "boundary": "pre-launch"},
            },
            {
                "id": self.REJECTED_CHAIN,
                "correlationid": self.REJECTED_CHAIN,
                "type": "ai_factory.intake.submitted.v1",
                "time": "2026-12-31T09:00:00Z",
                "data": {"title": "rejected intake"},
            },
            {
                "id": "bbbbbbbb-0000-0000-0000-000000000003",
                "correlationid": self.REJECTED_CHAIN,
                "type": "ai_factory.intake.verdict_recorded.v1",
                "time": "2026-12-31T10:00:00Z",
                "data": {"verdict": "not-buildable", "submission_title": "rejected intake"},
            },
            {
                "id": self.LIVE_CHAIN,
                "correlationid": self.LIVE_CHAIN,
                "type": "ai_factory.pitch.approved.v1",
                "time": "2027-01-01T09:00:00Z",
                "data": {"title": "live work", "pitch_text": "x"},
            },
        ]

    def _status(self, **kwargs):
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=list(self._fixture_facts())):
            return ops.factory_status(database=":memory:", **kwargs)

    def test_terminal_chains_are_folded_out_of_the_default_board(self):
        result = self._status()
        chains = result["chains"]
        self.assertNotIn(self.MERGED_CHAIN, chains)
        self.assertNotIn(self.CANCELLED_CHAIN, chains)
        self.assertNotIn(self.REJECTED_CHAIN, chains)
        self.assertNotIn("terminal_chains", result)
        self.assertEqual(result["in_flight_chain_count"], 1)

    def test_in_flight_chain_remains_concise_on_the_default_board(self):
        result = self._status()
        row = result["chains"][self.LIVE_CHAIN]
        self.assertEqual(row["correlation_id"], self.LIVE_CHAIN)
        self.assertEqual(row["state"], "in-flight")
        self.assertEqual(row["title"], "live work")
        self.assertEqual(row["phase"], "pitch-approved")
        self.assertEqual(row["last_time"], "2027-01-01T09:00:00Z")
        # concise: no event payloads, no jobs/actors/roles detail
        self.assertNotIn("events", row)
        self.assertNotIn("jobs", row)

    def test_include_terminal_exposes_history(self):
        result = self._status(include_terminal=True)
        terminal = result["terminal_chains"]
        self.assertEqual(terminal[self.MERGED_CHAIN]["state"], "completed")
        self.assertEqual(terminal[self.CANCELLED_CHAIN]["state"], "cancelled")
        self.assertEqual(terminal[self.REJECTED_CHAIN]["state"], "rejected")
        self.assertEqual(result["terminal_chain_count"], 3)
        # live chain is not duplicated into history
        self.assertNotIn(self.LIVE_CHAIN, terminal)

    def test_full_flag_restores_detail_for_live_chains(self):
        result = self._status(full=True)
        row = result["chains"][self.LIVE_CHAIN]
        self.assertIn("event_count", row)
        self.assertIn("phase", row)
        self.assertEqual(row["state"], "in-flight")

    def test_cli_status_accepts_new_flags(self):
        fixture = self._fixture_facts()
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=fixture):
            code, document, _ = run_cli(["status", "--include-terminal", "--database", ":memory:"])
        self.assertEqual(code, 0)
        self.assertEqual(document["status"], "ok")
        self.assertIn("terminal_chains", document["data"])


class ChainStateProjectionTest(unittest.TestCase):
    """Unit-level regression for the shared lifecycle fold."""

    def test_terminal_states_folded_from_bus_facts(self):
        from ai_factory_events.operational import TERMINAL_STATES, chain_state

        self.assertEqual(
            chain_state([{"type": "ai_factory.merge.completed.v2", "data": {}}]),
            "completed",
        )
        self.assertEqual(
            chain_state([{"type": "ai_factory.work_cancellation.applied.v1", "data": {}}]),
            "cancelled",
        )
        self.assertEqual(
            chain_state([{"type": "ai_factory.work_cancellation.applied.v2", "data": {}}]),
            "cancelled",
        )
        self.assertEqual(
            chain_state([{"type": "ai_factory.intake.verdict_recorded.v1", "data": {"verdict": "not-buildable"}}]),
            "rejected",
        )
        self.assertEqual(
            chain_state([{"type": "ai_factory.intake.verdict_recorded.v1", "data": {"verdict": "buildable"}}]),
            "in-flight",
        )
        self.assertIn("cancelled", TERMINAL_STATES)
        self.assertIn("rejected", TERMINAL_STATES)

    def test_escalation_requires_unresolved_intervention(self):
        from ai_factory_events.operational import chain_state

        open_chain = [{"type": "ai_factory.human_intervention.requested.v1", "id": "x", "data": {}}]
        self.assertEqual(chain_state(open_chain), "escalated")
        resolved_chain = open_chain + [
            {"type": "ai_factory.human_intervention.resolved.v1", "causationid": "x", "data": {}}
        ]
        self.assertEqual(chain_state(resolved_chain), "in-flight")

    def test_per_job_completion_facts_are_mid_chain_not_terminal(self):
        """Regression for audit correction cycle 1: implementation.completed and
        audit.completed close one actor job, not the chain. The pipeline
        continues (dispatcher triggers audit on implementation.completed and
        merger on audit.completed), so these chains are genuinely in-flight."""

        from ai_factory_events.operational import chain_state

        awaiting_audit = [
            {"type": "ai_factory.pitch.approved.v1", "data": {}},
            {"type": "ai_factory.reactor.work_released.v1", "data": {}},
            {
                "type": "ai_factory.implementation.completed.v2",
                "data": {"outcome": "completed", "summary": "done", "repository": "o/r"},
            },
        ]
        self.assertEqual(chain_state(awaiting_audit), "in-flight")
        awaiting_merge = awaiting_audit + [
            {"type": "ai_factory.audit.completed.v2", "data": {"verdict": "pass"}},
        ]
        self.assertEqual(chain_state(awaiting_merge), "in-flight")
        # outcome/verdict payload values never terminate a chain on their own
        self.assertEqual(
            chain_state([
                {"type": "ai_factory.implementation.completed.v1", "data": {"outcome": "failed"}}
            ]),
            "in-flight",
        )
        self.assertEqual(
            chain_state([{"type": "ai_factory.audit.completed.v1", "data": {"verdict": "pass"}}]),
            "in-flight",
        )
        # only merge.completed terminates the chain as completed
        self.assertEqual(chain_state(awaiting_merge + [
            {"type": "ai_factory.merge.completed.v2", "data": {"repository": "o/r", "summary": "m"}}
        ]), "completed")

    def test_pure_reconcile_pass_chain_is_terminal(self):
        """A pure provisioner reconcile pass (started+completed) is a closed
        control-plane chain: nothing follows it. Chains mixing reconcile facts
        with other work evidence are not affected."""

        from ai_factory_events.operational import chain_state

        reconcile_pass = [
            {"type": "ai_factory.provisioner.reconcile_started.v1", "data": {}},
            {"type": "ai_factory.provisioner.reconcile_completed.v1", "data": {}},
        ]
        self.assertEqual(chain_state(reconcile_pass), "completed")
        # a reconcile pass the operator cancelled is cancelled, not completed
        self.assertEqual(
            chain_state(reconcile_pass + [
                {"type": "ai_factory.work_cancellation.applied.v1", "data": {}}
            ]),
            "cancelled",
        )
        # a chain with work evidence beyond reconcile facts is not folded by them
        mixed = [
            {"type": "ai_factory.pitch.approved.v1", "data": {}},
            {"type": "ai_factory.provisioner.reconcile_completed.v1", "data": {}},
        ]
        self.assertEqual(chain_state(mixed), "in-flight")
        # an in-progress reconcile pass (started only) is in-flight
        self.assertEqual(
            chain_state([{"type": "ai_factory.provisioner.reconcile_started.v1", "data": {}}]),
            "in-flight",
        )


class StatusNoiseCollapsingTest(unittest.TestCase):
    """The live board is a live-work board: machinery self-observation noise
    (dispatcher heartbeats, provisioner instance/per-pass chains) must not
    crowd out work chains on the default board."""

    def test_heartbeat_and_instance_noise_folded_off_default_board(self):
        facts = [
            {
                "id": "noise-1",
                "correlationid": "noise-1",
                "type": "ai_factory.liveness.heartbeat.v1",
                "time": "2027-01-01T10:00:00Z",
                "data": {"component": "actor-dispatcher"},
            },
            {
                "id": "noise-2",
                "correlationid": "noise-2",
                "type": "ai_factory.liveness.heartbeat.v1",
                "time": "2027-01-01T10:00:30Z",
                "data": {"component": "actor-dispatcher"},
            },
            {
                "id": "noise-3",
                "correlationid": "noise-3",
                "type": "ai_factory.provisioner.instance_created.v1",
                "time": "2027-01-01T10:01:00Z",
                "data": {"actor_type": "reactor"},
            },
            {
                "id": "noise-4",
                "correlationid": "noise-4",
                "type": "ai_factory.provisioner.actor_declared.v1",
                "time": "2027-01-01T10:01:30Z",
                "data": {"actor_type": "reactor"},
            },
            {
                "id": "live-1",
                "correlationid": "live-1",
                "type": "ai_factory.pitch.approved.v1",
                "time": "2027-01-01T10:02:00Z",
                "data": {"title": "real work", "pitch_text": "x"},
            },
        ]
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=facts):
            result = ops.factory_status(database=":memory:")
        self.assertEqual(result["in_flight_chain_count"], 1)
        self.assertIn("live-1", result["chains"])
        self.assertNotIn("noise-1", result["chains"])
        # noise is visible in history when the operator asks for everything
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=facts):
            full = ops.factory_status(database=":memory:", include_terminal=True)
        self.assertIn("noise-1", full["terminal_chains"])
        self.assertEqual(full["terminal_chains"]["noise-1"]["state"], "in-flight")

    def test_chain_awaiting_audit_stays_on_default_board(self):
        """The exact state the auditor proved was folded off the board."""
        facts = [
            {
                "id": "chain-x",
                "correlationid": "chain-x",
                "type": "ai_factory.pitch.approved.v1",
                "time": "2027-01-01T09:00:00Z",
                "data": {"title": "awaiting audit work", "pitch_text": "x"},
            },
            {
                "id": "chain-x-impl",
                "correlationid": "chain-x",
                "type": "ai_factory.implementation.completed.v2",
                "time": "2027-01-01T09:30:00Z",
                "data": {"outcome": "completed", "summary": "done", "repository": "o/r"},
            },
        ]
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=facts):
            result = ops.factory_status(database=":memory:")
        self.assertIn("chain-x", result["chains"])
        self.assertEqual(result["chains"]["chain-x"]["state"], "in-flight")
        self.assertEqual(result["chains"]["chain-x"]["phase"], "implementation")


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
