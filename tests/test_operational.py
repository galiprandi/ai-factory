"""Offline tests for the MP-24 persistent operational projection and SDK."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from uuid import UUID

from ai_factory_events import annotate_message, construct_event, serialize_event
from ai_factory_events.operational import (
    ProjectionDivergenceError,
    get_chain,
    in_flight,
    query_range,
    rebuild_projection,
    topology,
    update_projection,
)

SOURCE = "urn:ai-factory:producer:test"


def uid(n: int) -> str:
    return str(UUID(int=n))


def event(n: int, typ: str, actor: str, data: dict, caused_by=None, time=None):
    return construct_event(
        type=typ,
        source=SOURCE,
        actor=actor,
        data=data,
        caused_by=caused_by,
        id=uid(n),
        time=time or f"2026-02-0{1 + (n % 2)}T10:00:{n % 60:02d}Z",
    )


def annotated(doc, offset):
    return annotate_message(
        topic="ai-factory.events.v1",
        partition=0,
        offset=offset,
        key=None,
        value=serialize_event(doc),
    )


def sample_events():
    pitch = event(
        1,
        "ai_factory.pitch.approved.v1",
        "urn:ai-factory:actor:shaper.human",
        {"title": "t", "pitch_text": "pitch"},
        time="2026-02-01T10:00:00Z",
    )
    implementation = event(
        2,
        "ai_factory.implementation.completed.v2",
        "urn:ai-factory:actor:builder.novel-role",
        {
            "outcome": "completed",
            "summary": "done",
            "repository": "repo",
            "acp_session_metadata": {"session/prompt": {"stopReason": "end_turn", "usage": {"inputTokens": 1}}},
        },
        caused_by=pitch,
        time="2026-02-01T10:05:00Z",
    )
    active_pitch = event(
        3,
        "ai_factory.pitch.approved.v1",
        "urn:ai-factory:actor:shaper.human",
        {"title": "active", "pitch_text": "pitch"},
        time="2026-02-02T10:00:00Z",
    )
    return pitch, implementation, active_pitch


class OperationalProjectionTest(unittest.TestCase):
    def test_update_idempotent_rebuild_equivalent_and_novel_topology_emerges(self):
        docs = sample_events()
        messages = [annotated(doc, i) for i, doc in enumerate(docs)]

        def replay(topic, **kwargs):
            yield from messages

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "operational.sqlite"
            first = update_projection(db, replay=replay)
            self.assertEqual(first.fact_count, 3)
            second = update_projection(db, replay=replay)
            self.assertEqual(second.fact_count, 3)
            self.assertEqual(second.retained_overlap_count, 3)

            before = query_range(db)
            rebuilt = rebuild_projection(db, replay=replay)
            self.assertEqual(rebuilt.fact_count, 3)
            after = query_range(db)
            self.assertEqual(before, after)

            # A never-before-configured role appears solely because bus evidence says so.
            actors = before["actors"]["actors"]
            self.assertIn("urn:ai-factory:actor:builder.novel-role", {a["actor"] for a in actors})
            novel = next(a for a in actors if a["actor"].endswith("novel-role"))
            self.assertIn("builder.novel-role", novel["roles"])

            chain = get_chain(db, docs[0]["correlationid"])
            self.assertEqual(chain["state"], "completed")
            metadata = chain["events"][-1]["data"]["acp_session_metadata"]
            self.assertEqual(metadata["session/prompt"]["stopReason"], "end_turn")
            self.assertEqual(chain["jobs"][0]["visibility"], "terminal-completion-only")
            self.assertEqual(chain["jobs"][0]["acp_session_metadata"], metadata)

    def test_range_and_live_are_bus_bounded(self):
        docs = sample_events()
        messages = [annotated(doc, i) for i, doc in enumerate(docs)]

        def replay(topic, **kwargs):
            yield from messages

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "operational.sqlite"
            update_projection(db, replay=replay)
            day1 = query_range(db, start="2026-02-01T00:00:00Z", end="2026-02-01T23:59:59Z")
            self.assertEqual(day1["event_count"], 2)
            live = in_flight(db)
            self.assertIn(docs[2]["correlationid"], live["chains"])
            self.assertNotIn(docs[0]["correlationid"], live["chains"])
            self.assertIn("Actor-internal progress is not on the bus", live["visibility_note"])

    def test_overlap_mismatch_fails_closed_as_divergence(self):
        docs = sample_events()
        original = annotated(docs[0], 0)

        def replay_one(topic, **kwargs):
            yield original

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "operational.sqlite"
            update_projection(db, replay=replay_one)
            changed = dict(docs[0])
            changed["data"] = dict(docs[0]["data"], title="mutated")
            # Same immutable event id, different envelope: impossible for a valid
            # bus fact and therefore proof that derived state diverged.
            def replay_bad(topic, **kwargs):
                yield annotated(changed, 0)
            with self.assertRaises(ProjectionDivergenceError):
                update_projection(db, replay=replay_bad)

    def test_beyond_retention_facts_are_honestly_marked(self):
        docs = sample_events()
        all_messages = [annotated(doc, i) for i, doc in enumerate(docs)]

        def replay_all(topic, **kwargs):
            yield from all_messages

        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "operational.sqlite"
            update_projection(db, replay=replay_all)

            # Broker retention aged out the first two offsets: replay now only
            # retains the newest fact. Accumulated history must survive but be
            # honestly marked as beyond retention, never silently re-verified.
            def replay_window(topic, **kwargs):
                yield all_messages[2]

            update_projection(db, replay=replay_window)
            result = query_range(db)
            self.assertEqual(result["event_count"], 3)
            markings = {}
            for chain in result["chains"].values():
                for e in chain["events"]:
                    markings[e["id"]] = e["projection"]["retained_in_broker"]
            self.assertFalse(markings[docs[0]["id"]])
            self.assertFalse(markings[docs[1]["id"]])
            self.assertTrue(markings[docs[2]["id"]])
            aged = get_chain(db, docs[0]["correlationid"])["events"][0]
            self.assertIn("beyond current broker retention", aged["projection"]["history_note"])
            fresh = get_chain(db, docs[2]["correlationid"])["events"][0]
            self.assertIsNone(fresh["projection"]["history_note"])



if __name__ == "__main__":
    unittest.main()
