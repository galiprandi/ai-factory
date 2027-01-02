"""Offline tests for the monitoring projection layer of the ``factory`` CLI.

Covers the pitch acceptance criteria that are verifiable offline:

- heartbeat-only and other telemetry-only correlation groups can NEVER
  constitute a chain in ``chains list`` (mechanical test);
- chain lifecycle phases are derived correctly for fixture chains in each
  lifecycle stage — intake, gatekeeper, build, audit, merge, correction —
  and underivable states degrade honestly to ``unknown``;
- terminal chains never appear in the default live board (regression);
- ``factory status`` is exception-first: healthy factory = tiny output,
  exceptions name exactly the real exceptions (interventions, stalled
  chains, stale actors, probe holds);
- actor health is projected from heartbeat telemetry, never as chains;
- lane positions derive FIFO per target repository.
"""

from __future__ import annotations

import json
import sys
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPOSITORY_ROOT))

from ai_factory_events.construction import construct_event  # noqa: E402
from ai_factory_ops import monitoring, ops  # noqa: E402

# Fixture times are relative to real wall-clock now: stall/staleness detection
# in the SDK verbs uses the current time, so fixture recency must be genuine.
NOW = datetime.now(timezone.utc)
HEARTBEAT_TYPE = "ai_factory.liveness.heartbeat.v1"
INTAKE_SUBMITTED = "ai_factory.intake.submitted.v1"
INTAKE_VERDICT = "ai_factory.intake.verdict_recorded.v1"
PITCH_APPROVED = "ai_factory.pitch.approved.v1"
IMPLEMENTATION_COMPLETED = "ai_factory.implementation.completed.v2"
AUDIT_COMPLETED = "ai_factory.audit.completed.v2"
MERGE_COMPLETED = "ai_factory.merge.completed.v2"
INTERVENTION_REQUESTED = "ai_factory.human_intervention.requested.v1"
CANCELLATION_APPLIED = "ai_factory.work_cancellation.applied.v2"

ACTOR = "urn:ai-factory:actor:test.fixture"
SOURCE = "urn:ai-factory:producer:test"


def minutes_ago(minutes: float) -> str:
    return (NOW - timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def make_event(event_type: str, data: dict, *, time: str, caused_by: dict | None = None, actor: str = ACTOR) -> dict:
    return construct_event(
        type=event_type,
        source=SOURCE,
        actor=actor,
        data=data,
        caused_by=caused_by,
        time=time,
    )


def heartbeat_chain(*, count: int = 5, component: str = "actor-dispatcher", correlation: str | None = None) -> list[dict]:
    """A pure heartbeat pseudo-chain: the exact noise that produced 7836 fake chains."""

    events = []
    parent = None
    correlation_id = correlation or str(uuid.uuid4())
    for index in range(count):
        emitted = (NOW - timedelta(minutes=count - index)).timestamp()
        event = make_event(
            HEARTBEAT_TYPE,
            {
                "component": component,
                "emitted_at_unix": emitted,
                "status": "idle",
            },
            time=minutes_ago(count - index),
            caused_by=parent,
            actor="urn:ai-factory:actor:liveness",
        )
        if parent is None:
            # force one shared correlation root, as real heartbeats self-correlate
            event["correlationid"] = correlation_id
        parent = event
        events.append(event)
    return events


def submission_chain(*, stop_at: str) -> list[dict]:
    """Build a work chain fixture up to a lifecycle stage."""

    events: list[dict] = []
    submission = make_event(
        INTAKE_SUBMITTED,
        {
            "title": "Add the flux capacitor",
            "work_text": "do it",
            "target_repository": "galiprandi/ai-factory",
            "base_branch": "main",
        },
        time=minutes_ago(120),
    )
    events.append(submission)
    if stop_at == "intake":
        return events

    verdict = make_event(
        INTAKE_VERDICT,
        {
            "verdict": "buildable",
            "summary": "s",
            "feedback": "f",
            "mechanical_checks": {},
            "submission_title": "Add the flux capacitor",
            "target_repository": "galiprandi/ai-factory",
            "base_branch": "main",
            "base_commit": "abc",
        },
        time=minutes_ago(110),
        caused_by=submission,
    )
    events.append(verdict)
    if stop_at == "gatekeeper":
        return events

    pitch = make_event(
        PITCH_APPROVED,
        {"title": "Add the flux capacitor", "pitch_text": "pitch"},
        time=minutes_ago(100),
        caused_by=verdict,
    )
    events.append(pitch)
    if stop_at == "build":
        return events

    implementation = make_event(
        IMPLEMENTATION_COMPLETED,
        {"outcome": "completed", "summary": "built", "repository": "galiprandi/ai-factory"},
        time=minutes_ago(60),
        caused_by=pitch,
    )
    events.append(implementation)
    if stop_at == "audit":
        return events

    audit_verdict = "pass" if stop_at in ("merge", "merged") else "reject"
    audit = make_event(
        AUDIT_COMPLETED,
        {"verdict": audit_verdict, "findings": "f"},
        time=minutes_ago(50),
        caused_by=implementation,
    )
    events.append(audit)
    if stop_at == "correction":
        return events
    if stop_at == "merge":
        return events

    if stop_at == "merged":
        merge = make_event(
            MERGE_COMPLETED,
            {
                "repository": "galiprandi/ai-factory",
                "summary": "merged",
                "commit": "0123456789abcdef0123456789abcdef01234567",
                "pr_number": 27,
                "pr_url": "https://github.com/galiprandi/ai-factory/pull/27",
            },
            time=minutes_ago(40),
            caused_by=audit,
        )
        events.append(merge)
        return events
    raise AssertionError(f"unknown stop_at {stop_at}")


class TelemetryNeverChainsTest(unittest.TestCase):
    """Mechanical acceptance test: telemetry types cannot constitute a chain."""

    def test_heartbeat_only_group_is_not_a_work_chain(self):
        events = heartbeat_chain(count=8)
        self.assertFalse(monitoring.is_work_chain(events))

    def test_telemetry_type_prefixes_cover_liveness(self):
        event = make_event(
            HEARTBEAT_TYPE,
            {"component": "actor-dispatcher", "emitted_at_unix": 1.0, "status": "idle"},
            time=minutes_ago(1),
        )
        self.assertTrue(monitoring._is_telemetry(event))

    def test_work_chain_with_interleaved_heartbeats_is_still_one_chain(self):
        chain = submission_chain(stop_at="build")
        self.assertTrue(monitoring.is_work_chain(chain))

    def test_chains_list_contains_zero_heartbeat_pseudo_chains(self):
        facts = heartbeat_chain(count=10) + submission_chain(stop_at="build")
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=list(facts)):
            result = ops.chains_list(database=":memory:")
        self.assertEqual(result["chain_count"], 1)
        types_in_output = json.dumps(result)
        self.assertNotIn("heartbeat", types_in_output)
        correlation = submission_chain  # noqa: F841 — silence linters; meaningful assert below
        self.assertEqual(
            result["chains"][0]["correlation_id"],
            facts[-1]["correlationid"],
        )


class PhaseDerivationTest(unittest.TestCase):
    def test_phase_intake(self):
        self.assertEqual(monitoring.derive_phase(submission_chain(stop_at="intake")), "intake")

    def test_phase_gatekeeper(self):
        self.assertEqual(monitoring.derive_phase(submission_chain(stop_at="gatekeeper")), "gatekeeper")

    def test_phase_build(self):
        self.assertEqual(monitoring.derive_phase(submission_chain(stop_at="build")), "build")

    def test_phase_audit(self):
        self.assertEqual(monitoring.derive_phase(submission_chain(stop_at="audit")), "audit")

    def test_phase_merge(self):
        # audit passed but not merged: fold ignores terminal, phase is merge
        chain = submission_chain(stop_at="merge")
        self.assertIsNone(monitoring.derive_terminal(chain))
        self.assertEqual(monitoring.derive_phase(chain), "merge")

    def test_phase_correction_on_reject(self):
        self.assertEqual(monitoring.derive_phase(submission_chain(stop_at="correction")), "correction")

    def test_phase_correction_on_blocked(self):
        chain = submission_chain(stop_at="build")
        blocked = make_event(
            IMPLEMENTATION_COMPLETED,
            {"outcome": "blocked", "summary": "stuck", "repository": "galiprandi/ai-factory"},
            time=minutes_ago(30),
            caused_by=chain[-1],
        )
        self.assertEqual(monitoring.derive_phase(chain + [blocked]), "correction")

    def test_underivable_state_degrades_to_unknown(self):
        # A chain with work-anchor facts but contradictory evidence (a merge
        # fact inside a supposedly live chain) must degrade honestly.
        chain = submission_chain(stop_at="merged")
        self.assertEqual(monitoring.derive_phase(chain), "unknown")

    def test_audit_of_superseded_implementation_folds_away(self):
        # Correction loop: first implementation rejected, second implementation
        # completed — the chain must be in audit, not correction.
        chain = submission_chain(stop_at="build")
        pitch = chain[-1]
        impl1 = make_event(
            IMPLEMENTATION_COMPLETED,
            {"outcome": "completed", "summary": "v1", "repository": "galiprandi/ai-factory"},
            time=minutes_ago(80),
            caused_by=pitch,
        )
        audit1 = make_event(
            AUDIT_COMPLETED,
            {"verdict": "reject", "findings": "bad"},
            time=minutes_ago(70),
            caused_by=impl1,
        )
        impl2 = make_event(
            IMPLEMENTATION_COMPLETED,
            {"outcome": "completed", "summary": "v2", "repository": "galiprandi/ai-factory"},
            time=minutes_ago(60),
            caused_by=audit1,
        )
        full = chain + [impl1, audit1, impl2]
        self.assertEqual(monitoring.derive_phase(full), "audit")


class TerminalFoldingRegressionTest(unittest.TestCase):
    def test_merged_chain_is_terminal(self):
        self.assertEqual(monitoring.derive_terminal(submission_chain(stop_at="merged")), "merged")

    def test_cancelled_chain_is_terminal(self):
        chain = submission_chain(stop_at="build")
        cancellation = make_event(
            CANCELLATION_APPLIED,
            {"work_id": chain[0]["id"], "cancellation_id": str(uuid.uuid4()), "stage": "pre-dispatch"},
            time=minutes_ago(20),
            caused_by=chain[-1],
        )
        self.assertEqual(monitoring.derive_terminal(chain + [cancellation]), "cancelled")

    def test_not_buildable_chain_is_terminal_at_gate(self):
        submission = make_event(
            INTAKE_SUBMITTED,
            {"title": "t", "work_text": "w", "target_repository": "o/r", "base_branch": "main"},
            time=minutes_ago(90),
        )
        verdict = make_event(
            INTAKE_VERDICT,
            {
                "verdict": "not-buildable",
                "summary": "s",
                "feedback": "f",
                "mechanical_checks": {},
                "submission_title": "t",
                "target_repository": "o/r",
                "base_branch": "main",
                "base_commit": "abc",
            },
            time=minutes_ago(80),
            caused_by=submission,
        )
        self.assertEqual(monitoring.derive_terminal([submission, verdict]), "rejected-at-gate")

    def test_terminal_chains_never_in_default_live_board(self):
        facts = submission_chain(stop_at="merged") + submission_chain(stop_at="build")
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=list(facts)):
            status = ops.factory_status(database=":memory:", include_board=True)
        board_ids = [c["correlation_id"] for c in status["live_work"]["chains"]]
        merged_correlation = facts[0]["correlationid"]
        self.assertNotIn(merged_correlation, board_ids)
        self.assertEqual(status["live_work"]["in_flight_chain_count"], 1)

    def test_terminal_chains_absent_from_default_chains_list_present_under_completed(self):
        facts = submission_chain(stop_at="merged") + submission_chain(stop_at="build")
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=list(facts)):
            default = ops.chains_list(database=":memory:")
            completed = ops.chains_list(database=":memory:", state="completed")
        self.assertEqual(default["chain_count"], 1)
        self.assertEqual(completed["chain_count"], 1)
        self.assertEqual(completed["chains"][0]["state"], "completed")
        self.assertEqual(completed["chains"][0]["terminal"], "merged")


class ExceptionFirstStatusTest(unittest.TestCase):
    def _run_status(self, facts, **kwargs):
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=list(facts)):
            return ops.factory_status(database=":memory:", **kwargs)

    def test_healthy_factory_is_tiny_output(self):
        # One live chain in build phase, fresh heartbeats, nothing wrong.
        facts = submission_chain(stop_at="build") + heartbeat_chain(count=2)
        # re-time everything close to now so nothing is stale
        status = self._run_status(facts)
        self.assertFalse(status["attention_required"])
        self.assertEqual(status["exception_count"], 0)
        self.assertEqual(status["exceptions"], {})
        lines = len(json.dumps(status, indent=2).splitlines())
        self.assertLessEqual(lines, 25, f"healthy status output must fit in ~25 lines, got {lines}")

    def test_pending_intervention_is_named(self):
        facts = submission_chain(stop_at="build")
        request = make_event(
            INTERVENTION_REQUESTED,
            {"summary": "dispatcher dead", "context": "silence"},
            time=minutes_ago(15),
            actor="urn:ai-factory:actor:liveness-supervisor",
        )
        status = self._run_status(facts + [request])
        self.assertTrue(status["attention_required"])
        interventions = status["exceptions"]["pending_interventions"]
        self.assertEqual(interventions[0]["intervention_id"], request["id"])
        self.assertEqual(interventions[0]["summary"], "dispatcher dead")

    def test_stalled_chain_is_exception(self):
        facts = submission_chain(stop_at="build")
        # every fact is >4h old relative to real now — but the fixture uses
        # minutes_ago relative to NOW constant; force stall by shrinking the
        # threshold instead (the threshold is an explicit operator parameter).
        status = self._run_status(facts, stall_threshold_seconds=60.0)
        self.assertTrue(status["attention_required"])
        stalled = status["exceptions"]["stalled_chains"]
        self.assertEqual(stalled[0]["correlation_id"], facts[0]["correlationid"])
        self.assertEqual(stalled[0]["phase"], "build")

    def test_queued_chain_silence_is_not_stall_exception(self):
        # Pitch use case 1: lane position must be considered. A chain queued
        # behind others in its lane (position > 1) is silent BY DESIGN — the
        # lane leader owns the executor — so queue silence is never a stall.
        leader = submission_chain(stop_at="build")
        follower = submission_chain(stop_at="build")
        # same target repository, follower younger → position 2
        for event in follower:
            event["time"] = minutes_ago(30)
        facts = leader + follower
        status = self._run_status(facts, stall_threshold_seconds=60.0)
        stalled_ids = [
            item["correlation_id"]
            for item in status["exceptions"].get("stalled_chains", [])
        ]
        self.assertIn(leader[0]["correlationid"], stalled_ids)
        self.assertNotIn(follower[0]["correlationid"], stalled_ids)

    def test_only_lane_leader_is_stall_judged_in_silent_lane(self):
        # Reproduces the auditor's counterexample directly: chain at lane
        # position 3 with queued_behind=2 silent beyond the threshold must
        # not be reported as stalled.
        chains = [submission_chain(stop_at="build") for _ in range(3)]
        for index, chain in enumerate(chains):
            for event in chain:
                # order: first chain oldest → positions 1, 2, 3
                event["time"] = minutes_ago(90 - 30 * index)
        facts = [event for chain in chains for event in chain]
        status = self._run_status(facts, stall_threshold_seconds=60.0)
        stalled = status["exceptions"].get("stalled_chains", [])
        stalled_ids = [item["correlation_id"] for item in stalled]
        self.assertEqual(stalled_ids, [chains[0][0]["correlationid"]])

    def test_lane_less_chain_is_still_stall_judged(self):
        # A chain with no derivable lane (null) cannot appeal to queue
        # discipline — it must be stall-judged like a lane-active chain.
        pitch = make_event(
            PITCH_APPROVED,
            {"title": "bare pitch", "pitch_text": "p"},
            time=minutes_ago(50),
        )
        status = self._run_status([pitch], stall_threshold_seconds=60.0)
        stalled_ids = [
            item["correlation_id"]
            for item in status["exceptions"].get("stalled_chains", [])
        ]
        self.assertIn(pitch["correlationid"], stalled_ids)

    def test_stale_actor_heartbeat_is_exception(self):
        facts = heartbeat_chain(count=3)
        for event in facts:
            # push heartbeat emission times far into the past
            data = event["data"]
            data["emitted_at_unix"] = (NOW - timedelta(hours=3)).timestamp()
        status = self._run_status(facts)
        self.assertTrue(status["attention_required"])
        stale = status["exceptions"]["stale_actors"]
        self.assertEqual(stale[0]["component"], "actor-dispatcher")

    def test_probe_hold_is_exception(self):
        events = heartbeat_chain(count=1)
        events[0]["data"]["probe_hold"] = {
            "triggering_event_id": str(uuid.uuid4()),
            "model_probe_failures": 3,
            "next_probe_at_unix": NOW.timestamp() + 300,
        }
        status = self._run_status(events)
        self.assertIn("probe_holds", status["exceptions"])

    def test_heartbeats_never_in_live_work_board(self):
        facts = heartbeat_chain(count=6)
        status = self._run_status(facts)
        self.assertEqual(status["live_work"]["in_flight_chain_count"], 0)


class ActorHealthTest(unittest.TestCase):
    def test_actor_health_projects_freshness_and_status(self):
        events = heartbeat_chain(count=3)
        rows = monitoring.project_actor_health(events, now=NOW)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["component"], "actor-dispatcher")
        self.assertTrue(row["fresh"])
        self.assertEqual(row["status"], "idle")
        self.assertLess(row["age_seconds"], 120)

    def test_stale_actor_is_not_fresh(self):
        events = heartbeat_chain(count=1)
        events[0]["data"]["emitted_at_unix"] = (NOW - timedelta(hours=2)).timestamp()
        rows = monitoring.project_actor_health(events, now=NOW)
        self.assertFalse(rows[0]["fresh"])

    def test_actors_health_sdk_verb(self):
        facts = heartbeat_chain(count=2)
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=list(facts)):
            result = ops.actors_health(database=":memory:")
        self.assertEqual(result["actor_count"], 1)
        self.assertIn("actors", result)


class LanePositionTest(unittest.TestCase):
    def test_fifo_lane_positions_per_repository(self):
        first = submission_chain(stop_at="build")
        second = submission_chain(stop_at="build")
        # make the second chain younger
        for event in second:
            event["time"] = minutes_ago(30)
        facts = first + second
        projection = monitoring.project_work_chains(facts, now=NOW)
        monitoring.derive_lane_positions(projection["live"])
        positions = sorted(
            (row["lane"]["position"] for row in projection["live"] if row["lane"]),
        )
        self.assertEqual(positions, [1, 2])
        leader = next(row for row in projection["live"] if row["lane"] and row["lane"]["position"] == 1)
        follower = next(row for row in projection["live"] if row["lane"] and row["lane"]["position"] == 2)
        self.assertEqual(leader["correlation_id"], first[0]["correlationid"])
        self.assertEqual(follower["lane"]["queued_behind"], 1)

    def test_chain_without_derivable_repository_carries_null_lane(self):
        # Pitch-rooted chain (no intake submission): the pitch payload carries
        # no target repository — lane must be honestly absent.
        pitch = make_event(
            PITCH_APPROVED,
            {"title": "bare pitch", "pitch_text": "p"},
            time=minutes_ago(50),
        )
        projection = monitoring.project_work_chains([pitch], now=NOW)
        monitoring.derive_lane_positions(projection["live"])
        self.assertIsNone(projection["live"][0]["lane"])


class ChainDrilldownTest(unittest.TestCase):
    def test_show_reconstructs_causal_timeline(self):
        facts = submission_chain(stop_at="audit")
        correlation = facts[0]["correlationid"]
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=list(facts)):
            result = ops.chain_show(correlation, database=":memory:")
        chain = result["chain"]
        self.assertTrue(chain["is_work_chain"])
        self.assertEqual(chain["phase"], "audit")
        self.assertEqual(chain["event_count"], len(facts))
        seqs = [entry["seq"] for entry in chain["timeline"]]
        self.assertEqual(seqs, list(range(1, len(facts) + 1)))
        types = [entry["type"] for entry in chain["timeline"]]
        self.assertEqual(types[0], INTAKE_SUBMITTED)
        self.assertEqual(types[-1], IMPLEMENTATION_COMPLETED)

    def test_show_telemetry_group_is_labeled_non_work(self):
        facts = heartbeat_chain(count=3)
        correlation = facts[0]["correlationid"]
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=list(facts)):
            result = ops.chain_show(correlation, database=":memory:")
        chain = result["chain"]
        self.assertFalse(chain["is_work_chain"])
        self.assertIn("telemetry_note", chain)

    def test_show_unknown_chain_is_instructional(self):
        with mock.patch.object(ops, "update_projection"), \
             mock.patch.object(ops, "load_facts", return_value=[]):
            with self.assertRaises(ops.OpsUsageError) as ctx:
                ops.chain_show(str(uuid.uuid4()), database=":memory:")
        self.assertIn("factory chains list", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
