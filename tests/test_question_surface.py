"""Offline tests for the question-driven operator surface.

Covers, without a broker:

- the stable dashboard section keys pinned by the pitch
  (exceptions / in_flight / recent_completed / actor_health);
- the four operator questions answered correctly against fixture bus facts;
- point lookup by PR number, correlation prefix, and title fragment;
- instructional ambiguity errors carrying a candidate list — never a guess;
- negative case: a merged work item correctly reports terminal with merge fact;
- stall detection excluding terminal verdicts and honoring the silence threshold.
"""

from __future__ import annotations

import io
import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from contextlib import redirect_stdout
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

from ai_factory_ops import ops  # noqa: E402

STABLE_SECTION_KEYS = ("exceptions", "in_flight", "recent_completed", "actor_health")

CHAIN_ACTIVE = "aaaaaaaa-1111-1111-1111-111111111111"
CHAIN_MERGED = "bbbbbbbb-2222-2222-2222-222222222222"
CHAIN_STALLED = "aaaaaaaa-3333-3333-3333-333333333333"
CHAIN_NOT_BUILDABLE = "dddddddd-4444-4444-4444-444444444444"
INTERVENTION_ID = "eeeeeeee-5555-5555-5555-555555555555"


def _iso_seconds_ago(seconds: float) -> str:
    """Fixture timestamps are always relative to the real current time.

    The runtime computes silence against the wall clock; hardcoding absolute
    timestamps makes these tests rot into false failures as time passes.
    """
    moment = datetime.now(timezone.utc) - timedelta(seconds=seconds)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def fixture_facts() -> list[dict]:
    return [
        # In-flight chain, recent evidence: NOT stalled.
        {
            "id": "f0000000-0000-0000-0000-000000000001",
            "correlationid": CHAIN_ACTIVE,
            "type": "ai_factory.intake.submitted.v1",
            "time": _iso_seconds_ago(300),
            "actor": "urn:ai-factory:actor:operator.human",
            "data": {"title": "Active work on the frobnicator", "work_text": "x", "target_repository": "o/r", "base_branch": "main"},
        },
        {
            "id": "f0000000-0000-0000-0000-000000000002",
            "correlationid": CHAIN_ACTIVE,
            "type": "ai_factory.intake.verdict_recorded.v1",
            "time": _iso_seconds_ago(120),
            "actor": "urn:ai-factory:actor:gatekeeper",
            "causationid": "f0000000-0000-0000-0000-000000000001",
            "data": {"verdict": "buildable", "summary": "fine"},
        },
        # In-flight chain, silent for hours: stalled.
        {
            "id": "f0000000-0000-0000-0000-000000000010",
            "correlationid": CHAIN_STALLED,
            "type": "ai_factory.intake.submitted.v1",
            "time": _iso_seconds_ago(3 * 86400),
            "actor": "urn:ai-factory:actor:operator.human",
            "data": {"title": "Stalled rewiring of the flux capacitor", "work_text": "x", "target_repository": "o/r", "base_branch": "main"},
        },
        {
            "id": "f0000000-0000-0000-0000-000000000011",
            "correlationid": CHAIN_STALLED,
            "type": "ai_factory.intake.verdict_recorded.v1",
            "time": _iso_seconds_ago(3 * 86400 - 600),
            "actor": "urn:ai-factory:actor:gatekeeper",
            "causationid": "f0000000-0000-0000-0000-000000000010",
            "data": {"verdict": "buildable", "summary": "ok"},
        },
        # Escalation on the stalled chain.
        {
            "id": INTERVENTION_ID,
            "correlationid": CHAIN_STALLED,
            "type": "ai_factory.human_intervention.requested.v1",
            "time": _iso_seconds_ago(2 * 86400),
            "actor": "urn:ai-factory:actor:dispatcher",
            "data": {"summary": "retry exhaustion", "options": ["re-dispatch", "abandon"]},
        },
        # Merged chain — terminal. Negative case target.
        {
            "id": "f0000000-0000-0000-0000-000000000020",
            "correlationid": CHAIN_MERGED,
            "type": "ai_factory.pitch.approved.v1",
            "time": _iso_seconds_ago(4 * 86400),
            "actor": "urn:ai-factory:actor:shaper.human",
            "data": {"title": "Unified operator CLI over SDK", "pitch_text": "x"},
        },
        {
            "id": "f0000000-0000-0000-0000-000000000021",
            "correlationid": CHAIN_MERGED,
            "type": "ai_factory.merge.completed.v2",
            "time": _iso_seconds_ago(3.5 * 86400),
            "actor": "urn:ai-factory:actor:merger",
            "data": {"repository": "o/r", "summary": "merged PR 27", "pr_number": 27, "commit": "abc"},
        },
        # Not-buildable chain — terminal verdict, must not appear in-flight or stalled.
        {
            "id": "f0000000-0000-0000-0000-000000000030",
            "correlationid": CHAIN_NOT_BUILDABLE,
            "type": "ai_factory.intake.submitted.v1",
            "time": _iso_seconds_ago(86400),
            "actor": "urn:ai-factory:actor:operator.human",
            "data": {"title": "Hollow contradictory impossible pitch", "work_text": "x", "target_repository": "o/r", "base_branch": "main"},
        },
        {
            "id": "f0000000-0000-0000-0000-000000000031",
            "correlationid": CHAIN_NOT_BUILDABLE,
            "type": "ai_factory.intake.verdict_recorded.v1",
            "time": _iso_seconds_ago(86400 - 300),
            "actor": "urn:ai-factory:actor:gatekeeper",
            "causationid": "f0000000-0000-0000-0000-000000000030",
            "data": {"verdict": "not-buildable", "feedback": "hollow"},
        },
        # Liveness heartbeat — actor health telemetry, not a work chain.
        {
            "id": "f0000000-0000-0000-0000-000000000040",
            "correlationid": "f0000000-0000-0000-0000-000000000040",
            "type": "ai_factory.liveness.heartbeat.v1",
            "time": _iso_seconds_ago(60),
            "actor": "urn:ai-factory:actor:dispatcher",
            "data": {"component": "actor-dispatcher", "emitted_at_unix": datetime.now(timezone.utc).timestamp(), "active_job_id": None, "jobs_completed": 42},
        },
    ]


def patched_sdk(facts):
    status_stub = type(
        "Status",
        (),
        {
            "mode": "incremental",
            "fact_count": len(facts),
            "new_message_count": 0,
            "rebuilt": False,
            "rebuild_reason": None,
            "checkpoints": ((0, 100),),
        },
    )()
    return (
        mock.patch.object(ops, "update_projection", return_value=status_stub),
        mock.patch.object(ops, "load_facts", return_value=list(facts)),
    )


class StableSectionKeysTest(unittest.TestCase):
    """The pitch pins the stable section keys; a test must pin them."""

    def test_board_document_carries_stable_section_keys(self):
        facts = fixture_facts()
        patcher, loader = patched_sdk(facts)
        with patcher, loader:
            document = ops.factory_status(database=":memory:")
        for key in STABLE_SECTION_KEYS:
            self.assertIn(key, document, f"board lacks stable section key {key!r}")
        self.assertIsInstance(document["exceptions"], list)
        self.assertIsInstance(document["in_flight"], list)
        self.assertIsInstance(document["recent_completed"], list)
        self.assertIsInstance(document["actor_health"], dict)
        self.assertIsInstance(document["board_schema_version"], int)

    def test_projection_provenance_is_present(self):
        facts = fixture_facts()
        patcher, loader = patched_sdk(facts)
        with patcher, loader:
            document = ops.factory_status(database=":memory:")
        self.assertIn("projection", document)
        self.assertEqual(document["projection"]["mode"], "incremental")
        self.assertIn("checkpoints", document["projection"])


class QuestionOneEstadoTest(unittest.TestCase):
    def test_status_answers_what_is_happening(self):
        facts = fixture_facts()
        patcher, loader = patched_sdk(facts)
        with patcher, loader:
            document = ops.factory_status(database=":memory:")
        # exception needing attention: the open intervention
        self.assertEqual(len(document["exceptions"]), 1)
        self.assertEqual(document["exceptions"][0]["intervention_id"], INTERVENTION_ID)
        # work in flight: active + stalled chains, not merged, not not-buildable
        in_flight_ids = {row["correlation_id"] for row in document["in_flight"]}
        self.assertIn(CHAIN_ACTIVE, in_flight_ids)
        self.assertIn(CHAIN_STALLED, in_flight_ids)
        self.assertNotIn(CHAIN_MERGED, in_flight_ids)
        self.assertNotIn(CHAIN_NOT_BUILDABLE, in_flight_ids)
        # heartbeat telemetry never counts as a work chain
        self.assertNotIn("f0000000-0000-0000-0000-000000000040", in_flight_ids)
        # actor health surfaces the dispatcher heartbeat
        components = document["actor_health"]["components"]
        self.assertEqual(components[0]["component"], "actor-dispatcher")
        # recent merges present
        self.assertEqual(document["recent_merges"][0]["pr_number"], 27)


class QuestionTwoProductionTest(unittest.TestCase):
    def test_production_glanceable_unit(self):
        facts = fixture_facts()
        patcher, loader = patched_sdk(facts)
        with patcher, loader:
            document = ops.production_status(database=":memory:")
        for key in STABLE_SECTION_KEYS:
            self.assertIn(key, document)
        self.assertEqual(document["summary"]["in_flight_count"], 2)
        completed_ids = {row["correlation_id"] for row in document["recent_completed"]}
        self.assertIn(CHAIN_MERGED, completed_ids)
        self.assertIn(CHAIN_NOT_BUILDABLE, completed_ids)


class QuestionThreeWorkStatusTest(unittest.TestCase):
    def _lookup(self, handle):
        facts = fixture_facts()
        patcher, loader = patched_sdk(facts)
        with patcher, loader:
            return ops.resolve_work_handle(handle, database=":memory:")

    def test_lookup_by_pr_number_negative_case_merged(self):
        """Negative case from the pitch: asking for a merged PR reports terminal with merge fact."""
        result = self._lookup("27")
        self.assertEqual(result["matched_via"], "pr_number")
        self.assertTrue(result["is_terminal"])
        self.assertEqual(result["answer"], "yes, terminal")
        self.assertEqual(result["work"]["terminal_outcome"], "merged")
        self.assertEqual(result["work"]["correlation_id"], CHAIN_MERGED)
        merge_events = [e for e in result["timeline"] if "merge.completed" in str(e["type"])]
        self.assertTrue(merge_events, "terminal report must carry the merge fact evidence")

    def test_lookup_by_correlation_prefix(self):
        result = self._lookup("aaaaaaaa-1111")
        self.assertEqual(result["matched_via"], "correlation_prefix")
        self.assertFalse(result["is_terminal"])
        self.assertEqual(result["answer"], "not yet, still in flight")

    def test_lookup_by_title_fragment(self):
        result = self._lookup("flux capacitor")
        self.assertEqual(result["matched_via"], "title_fragment")
        self.assertEqual(result["work"]["correlation_id"], CHAIN_STALLED)

    def test_ambiguous_prefix_is_instructional_with_candidates(self):
        facts = fixture_facts()
        patcher, loader = patched_sdk(facts)
        with patcher, loader:
            with self.assertRaises(ops.OpsUsageError) as ctx:
                ops.resolve_work_handle("aaaaaaaa", database=":memory:")
        error = ctx.exception
        self.assertIn("ambiguous", str(error))
        candidates = getattr(error, "candidates", None)
        self.assertIsNotNone(candidates, "ambiguity must carry candidates, never a guess")
        self.assertGreater(len(candidates), 1)
        for candidate in candidates:
            self.assertIn("correlation_id", candidate)
            self.assertIn("title", candidate)

    def test_unknown_handle_is_instructional_not_found(self):
        with self.assertRaises(ops.OpsUsageError) as ctx:
            self._lookup("no-such-work-anywhere")
        self.assertIn("factory production", str(ctx.exception))

    def test_cli_surfaces_candidates_in_error_envelope(self):
        facts = fixture_facts()
        patcher, loader = patched_sdk(facts)
        stdout = io.StringIO()
        with patcher, loader, redirect_stdout(stdout):
            code = factory_cli.main(["work", "status", "aaaaaaaa"])
        self.assertNotEqual(code, 0)
        document = json.loads(stdout.getvalue())
        self.assertEqual(document["error"]["code"], "usage-error")
        self.assertIn("candidates", document["error"])
        self.assertGreater(len(document["error"]["candidates"]), 1)


class QuestionFourStalledTest(unittest.TestCase):
    def test_stall_detection(self):
        facts = fixture_facts()
        patcher, loader = patched_sdk(facts)
        with patcher, loader:
            document = ops.stall_report(database=":memory:")
        self.assertEqual(document["answer"], "yes")
        stalled_ids = {row["correlation_id"] for row in document["stalled"]}
        self.assertIn(CHAIN_STALLED, stalled_ids)
        # recent active chain is not stalled
        self.assertNotIn(CHAIN_ACTIVE, stalled_ids)
        # terminal chains are excluded by construction
        self.assertNotIn(CHAIN_MERGED, stalled_ids)
        self.assertNotIn(CHAIN_NOT_BUILDABLE, stalled_ids)
        # lane position evidence present
        stalled_row = next(row for row in document["stalled"] if row["correlation_id"] == CHAIN_STALLED)
        self.assertIn("lane_evidence", stalled_row)
        self.assertEqual(stalled_row["lane_evidence"], "escalated-awaiting-operator")

    def test_no_stall_when_all_quiet_chains_are_terminal(self):
        facts = [
            f for f in fixture_facts()
            if f["correlationid"] != CHAIN_STALLED
        ]
        patcher, loader = patched_sdk(facts)
        with patcher, loader:
            document = ops.stall_report(database=":memory:")
        self.assertEqual(document["answer"], "no")
        self.assertEqual(document["stalled_count"], 0)

    def test_threshold_is_respected(self):
        facts = fixture_facts()
        patcher, loader = patched_sdk(facts)
        with patcher, loader:
            # Absurdly large threshold: nothing counts as stalled.
            document = ops.stall_report(database=":memory:", silence_threshold_seconds=10**9)
        self.assertEqual(document["answer"], "no")


class CliIntegrationTest(unittest.TestCase):
    def test_production_command_envelope(self):
        facts = fixture_facts()
        patcher, loader = patched_sdk(facts)
        stdout = io.StringIO()
        with patcher, loader, redirect_stdout(stdout):
            code = factory_cli.main(["production"])
        self.assertEqual(code, 0)
        document = json.loads(stdout.getvalue())
        self.assertEqual(document["status"], "ok")
        for key in STABLE_SECTION_KEYS:
            self.assertIn(key, document["data"])

    def test_stalled_command_envelope(self):
        facts = fixture_facts()
        patcher, loader = patched_sdk(facts)
        stdout = io.StringIO()
        with patcher, loader, redirect_stdout(stdout):
            code = factory_cli.main(["stalled"])
        self.assertEqual(code, 0)
        document = json.loads(stdout.getvalue())
        self.assertEqual(document["data"]["answer"], "yes")

    def test_sdk_verbs_never_print(self):
        facts = fixture_facts()
        patcher, loader = patched_sdk(facts)
        stdout = io.StringIO()
        with patcher, loader, redirect_stdout(stdout):
            ops.factory_status(database=":memory:")
            ops.production_status(database=":memory:")
            ops.stall_report(database=":memory:")
            ops.resolve_work_handle("27", database=":memory:")
        self.assertEqual(stdout.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
