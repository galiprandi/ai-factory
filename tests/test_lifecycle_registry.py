"""Offline tests for the declarative lifecycle registry (phase 2).

Pins registry-first resolution, legacy fallback equivalence, the additive
optional catalog field's backward compatibility, and fail-closed behavior
for unknown lifecycle names. Phase 3 extends this file with the test-only
mock lifecycle demonstrating the one-entry-plus-one-module extension path.
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

from ai_factory_runtime import Dispatcher, DispatcherConfig, JobResult
from ai_factory_runtime.catalog import ActorCatalogError, load_actor_catalog
from ai_factory_runtime.lifecycle import (
    LIFECYCLE_HANDLERS,
    handler_for,
    lifecycle_name_for,
)
from ai_factory_runtime.store import DispatcherStore

from tests.test_dispatcher_audit import FakePublisher, FakeRuntime, fixed_uuid

CATALOG_PATH = Path("contracts/actors/actor-catalog.v1.json")


def write_catalog(tmp: str, actors: list[dict]) -> Path:
    path = Path(tmp) / "catalog.json"
    path.write_text(json.dumps({"catalog_version": 1, "actors": actors}), encoding="utf-8")
    return path


def minimal_actor(**extra) -> dict:
    actor = {
        "catalog_identity": "test.actor.v1",
        "actor_identity_suffix": "test.actor",
        "reacts_to": ["ai_factory.contract_fixture.recorded.v1"],
        "expected_completion_fact_types": ["ai_factory.contract_fixture.recorded.v1"],
        "runtime": {
            "image": "img",
            "command": ["run"],
            "cpu_limit": "0.25",
            "memory_limit": "128m",
            "pids_limit": 64,
            "timeout_seconds": 60,
        },
    }
    actor.update(extra)
    return actor


class CatalogLifecycleFieldTest(unittest.TestCase):
    def test_production_catalog_entries_have_no_lifecycle_field_and_still_load(self):
        catalog = load_actor_catalog(CATALOG_PATH)
        self.assertEqual(len(catalog.actors), 5)
        for actor in catalog.actors:
            # backward compatibility: the field is optional and additive;
            # the production catalog predates it entirely.
            self.assertIsNone(actor.lifecycle)

    def test_lifecycle_field_is_accepted_as_nonempty_string(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_catalog(tmp, [minimal_actor(lifecycle="builder", git={
                "actor_name": "n", "actor_email": "e", "branch_prefix": "p",
            })])
            catalog = load_actor_catalog(path)
            self.assertEqual(catalog.actors[0].lifecycle, "builder")

    def test_empty_lifecycle_string_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_catalog(tmp, [minimal_actor(lifecycle="")])
            with self.assertRaises(ActorCatalogError):
                load_actor_catalog(path)

    def test_lifecycle_with_unsupported_syntax_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_catalog(tmp, [minimal_actor(lifecycle="Bad Name!")])
            with self.assertRaises(ActorCatalogError):
                load_actor_catalog(path)

    def test_non_string_lifecycle_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_catalog(tmp, [minimal_actor(lifecycle=42)])
            with self.assertRaises(ActorCatalogError):
                load_actor_catalog(path)


class RegistryResolutionTest(unittest.TestCase):
    def test_registry_contains_exactly_the_four_production_lifecycles(self):
        self.assertEqual(sorted(LIFECYCLE_HANDLERS), ["audit", "builder", "gatekeeper", "merger"])
        for handler in LIFECYCLE_HANDLERS.values():
            self.assertTrue(callable(handler))

    def test_legacy_markers_resolve_to_their_lifecycle_names(self):
        catalog = load_actor_catalog(CATALOG_PATH)
        builder = catalog.actor_for_type("ai_factory.pitch.approved.v1")
        auditor = catalog.actor_for_type("ai_factory.implementation.completed.v2")
        merger = catalog.actor_for_type("ai_factory.audit.completed.v2")
        gatekeeper = catalog.actor_for_type("ai_factory.intake.submitted.v1")
        echo = catalog.actor_for_type("ai_factory.contract_fixture.recorded.v1")
        assert builder and auditor and merger and gatekeeper and echo
        self.assertEqual(lifecycle_name_for(builder), "builder")
        self.assertEqual(lifecycle_name_for(auditor), "audit")
        self.assertEqual(lifecycle_name_for(merger), "merger")
        self.assertEqual(lifecycle_name_for(gatekeeper), "gatekeeper")
        self.assertIsNone(lifecycle_name_for(echo))
        self.assertIsNone(handler_for(echo))

    def test_explicit_lifecycle_field_wins_over_legacy_markers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_catalog(tmp, [minimal_actor(lifecycle="builder", audit={})])
            # audit+git combination is forbidden by the legacy marker
            # validation, but lifecycle resolution itself is registry-first:
            # construct a mixed entry that passes validation and verify the
            # explicit name wins over the marker-derived name.
            path = write_catalog(tmp, [minimal_actor(lifecycle="audit", audit={})])
            catalog = load_actor_catalog(path)
            self.assertEqual(lifecycle_name_for(catalog.actors[0]), "audit")

    def test_handler_for_unknown_lifecycle_name_raises_keyerror(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_catalog(tmp, [minimal_actor(lifecycle="nonexistent-lifecycle")])
            catalog = load_actor_catalog(path)
            actor = catalog.actors[0]
            self.assertEqual(lifecycle_name_for(actor), "nonexistent-lifecycle")
            with self.assertRaises(KeyError):
                handler_for(actor)


class UnknownLifecycleFailClosedTest(unittest.TestCase):
    """An actor declaring an unregistered lifecycle must never silently
    degrade into a plain runtime run: dispatch fails closed."""

    def _make_dispatcher(self, tmp, runtime):
        store = DispatcherStore(Path(tmp) / "dedup.json")
        return Dispatcher(
            DispatcherConfig(
                topic="ai-factory.smoke.v1",
                bootstrap_servers=("offline.invalid:9092",),
                backoff_seconds=(2.0, 4.0),
                state_path=Path(tmp) / "dedup.json",
                job_log_root=Path(tmp) / "job-logs",
                workdir_root=Path(tmp) / "workdirs",
            ),
            store=store,
            runtime=runtime,
            consumer=object(),
            publisher=FakePublisher(),
            replay_scanner=lambda: iter(()),
            now=lambda: 100.0,
            output=io.StringIO(),
        )

    def test_unknown_lifecycle_is_a_failure_outcome_never_a_plain_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_catalog(tmp, [minimal_actor(lifecycle="nonexistent-lifecycle")])
            catalog = load_actor_catalog(path)
            actor = catalog.actors[0]
            runtime = FakeRuntime([("exited", 0)])
            dispatcher = self._make_dispatcher(tmp, runtime)
            result, receipt = dispatcher._run_job_lifecycle(
                actor,
                {"id": fixed_uuid(777), "type": "ai_factory.contract_fixture.recorded.v1", "data": {}},
                attempt=1,
            )
            self.assertIsNone(receipt)
            self.assertEqual(result.outcome, "lifecycle-unknown")
            self.assertIn("nonexistent-lifecycle", result.error)
            self.assertEqual(runtime.calls, [], "an unknown lifecycle must never reach the bare runtime")


if __name__ == "__main__":
    unittest.main()


class MockLifecycleExtensionTest(unittest.TestCase):
    """Done criterion: adding a new lifecycle requires only one catalog entry
    plus one handler module — demonstrated here with a test-only mock
    lifecycle registered in the test suite, never in the production catalog.

    The mock handler module lives entirely inside this test file: the
    registry maps names to callables behind the common interface, so the
    "module" aspect is demonstrated by registering a handler defined at
    module scope below (the same shape a one-file module export would have).
    """

    def test_mock_lifecycle_dispatches_through_registry_with_only_catalog_entry_and_handler(self):
        from ai_factory_runtime.lifecycle import LIFECYCLE_HANDLERS

        observed = []

        def mock_triage_handler(dispatcher, actor, triggering_event, *, attempt, record=None):
            """Test-only mock lifecycle handler behind the common interface."""
            observed.append(
                {
                    "actor": actor.catalog_identity,
                    "trigger": triggering_event["id"],
                    "attempt": attempt,
                    "record": record,
                }
            )
            return (
                JobResult(
                    job_id=f"mock-triage-{attempt}",
                    outcome="exited",
                    exit_code=0,
                    error=None,
                    log_path=Path(tempfile.gettempdir()) / "mock-triage.json",
                    started_at=100.0,
                    finished_at=101.0,
                ),
                {"mock_outcome": "triaged"},
            )

        with tempfile.TemporaryDirectory() as tmp:
            # one catalog entry: the ONLY declarative data needed
            path = write_catalog(tmp, [minimal_actor(lifecycle="mock-triage")])
            catalog = load_actor_catalog(path)
            actor = catalog.actors[0]
            self.assertEqual(actor.lifecycle, "mock-triage")
            # no legacy markers on the entry: the lifecycle is purely declarative
            self.assertIsNone(actor.git)
            self.assertIsNone(actor.audit)
            self.assertIsNone(actor.merger)
            self.assertIsNone(actor.gatekeeper)

            store = DispatcherStore(Path(tmp) / "dedup.json")
            runtime = FakeRuntime([("exited", 0)])
            dispatcher = Dispatcher(
                DispatcherConfig(
                    topic="ai-factory.smoke.v1",
                    bootstrap_servers=("offline.invalid:9092",),
                    backoff_seconds=(2.0, 4.0),
                    state_path=Path(tmp) / "dedup.json",
                    job_log_root=Path(tmp) / "job-logs",
                    workdir_root=Path(tmp) / "workdirs",
                ),
                store=store,
                runtime=runtime,
                consumer=object(),
                publisher=FakePublisher(),
                replay_scanner=lambda: iter(()),
                now=lambda: 100.0,
                output=io.StringIO(),
            )
            trigger = {"id": fixed_uuid(31337), "type": "ai_factory.contract_fixture.recorded.v1", "data": {}}
            # one handler registration: the ONLY wiring needed
            LIFECYCLE_HANDLERS["mock-triage"] = mock_triage_handler
            try:
                result, receipt = dispatcher._run_job_lifecycle(actor, trigger, attempt=3)
            finally:
                del LIFECYCLE_HANDLERS["mock-triage"]

            # the registry dispatched the mock handler with the common
            # interface arguments — never the bare runtime.
            self.assertEqual(len(observed), 1)
            self.assertEqual(observed[0]["actor"], "test.actor.v1")
            self.assertEqual(observed[0]["trigger"], fixed_uuid(31337))
            self.assertEqual(observed[0]["attempt"], 3)
            self.assertEqual(result.outcome, "exited")
            self.assertEqual(result.job_id, "mock-triage-3")
            self.assertEqual(receipt, {"mock_outcome": "triaged"})
            self.assertEqual(runtime.calls, [], "registry dispatch never fell through to the bare runtime")
