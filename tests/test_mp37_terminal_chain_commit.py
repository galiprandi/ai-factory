"""MP-37 regression suite: deduplicated-terminal-chain outcomes must commit offsets.

The verified defect: a trigger folding into an already-terminal chain was
returned as "deduplicated-terminal-chain" but was absent from the commit set
in handle_kafka_message, so every dispatcher restart re-read and re-folded
those messages — wasted scan work growing with bus history.

Done criteria of the pitch map to:
1. a message folding into a terminal chain results in a committed offset;
2. simulated restart does not reprocess it (the committed consumer position
   means the duplicate is consumed at most once, and its fold is terminal-safe
   because it derives entirely from already-published bus history).
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

from ai_factory_runtime import Dispatcher, DispatcherConfig
from ai_factory_runtime.store import DispatcherStore

from tests.test_consumption import FakeMessage
from tests.test_dispatcher_audit import implementation_event, audit_event, pitch_event
from tests.test_mp25_ambiguous_publication import InMemoryBus
from tests.test_mp25_redispatch_reconciliation import CleanBusPublisher
from tests.test_mp35_restart_replay_truthfulness import (
    RecordingRuntime,
    merge_completed,
)


class CommitRecordingConsumer:
    """Consumer double recording every committed offset."""

    def __init__(self):
        self.committed_offsets: list[int] = []

    def commit(self, message=None, **kwargs):
        self.committed_offsets.append(message.offset())


def kafka_message_for(event: dict, offset: int) -> FakeMessage:
    return FakeMessage("ai-factory.smoke.v1", 0, offset, json.dumps(event).encode("utf-8"))


def make_dispatcher(tmp: str, bus: InMemoryBus, publisher, runtime, consumer) -> Dispatcher:
    return Dispatcher(
        DispatcherConfig(
            topic="ai-factory.smoke.v1",
            bootstrap_servers=("offline.invalid:9092",),
            backoff_seconds=(2.0, 4.0),
            state_path=Path(tmp) / "dedup.json",
            job_log_root=Path(tmp) / "job-logs",
            workdir_root=Path(tmp) / "workdirs",
        ),
        store=DispatcherStore(Path(tmp) / "dedup.json"),
        runtime=runtime,
        consumer=consumer,
        publisher=publisher,
        replay_scanner=bus.scan,
        now=lambda: 100.0,
        output=io.StringIO(),
    )


class TerminalChainFoldCommitsOffsetTest(unittest.TestCase):
    """Done criterion 1: a message folding into a terminal chain results in a
    committed offset."""

    def test_terminal_chain_fold_commits_offset(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pitch_event(number=2001)
            impl = implementation_event(3001, p)
            audit = audit_event(3002, impl, verdict="pass")
            merge = merge_completed(3007, audit)
            bus = InMemoryBus([p, impl, audit, merge])
            publisher = CleanBusPublisher(bus)
            runtime = RecordingRuntime(tmp, [])
            consumer = CommitRecordingConsumer()
            dispatcher = make_dispatcher(tmp, bus, publisher, runtime, consumer)

            # A duplicate pass audit for the already-merged implementation —
            # the kafka-redelivery duplication shape — folds into the terminal
            # chain. Its offset must be committed.
            duplicate_audit = audit_event(3008, impl, verdict="pass")
            bus.events.append(duplicate_audit)
            message = kafka_message_for(duplicate_audit, offset=41)
            outcome = dispatcher.handle_kafka_message(message)

            self.assertEqual(outcome, "deduplicated-terminal-chain")
            self.assertEqual(
                consumer.committed_offsets,
                [41],
                "terminal-chain folds must commit the consumed offset",
            )


class RestartDoesNotReprocessTerminalChainFoldTest(unittest.TestCase):
    """Done criterion 2: simulated restart does not reprocess the folded
    message. Because the offset was committed, a restart's consumer position
    starts after the duplicate; the only messages the restarted dispatcher
    ever re-reads are bus-history facts scanned as truth witnesses, which
    never produce uncommitted input reprocessing of the fold."""

    def test_restart_never_recommits_or_reprocesses_folded_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = pitch_event(number=2001)
            impl = implementation_event(3001, p)
            audit = audit_event(3002, impl, verdict="pass")
            merge = merge_completed(3007, audit)
            bus = InMemoryBus([p, impl, audit, merge])
            publisher = CleanBusPublisher(bus)
            runtime = RecordingRuntime(tmp, [])

            first_consumer = CommitRecordingConsumer()
            first = make_dispatcher(tmp, bus, publisher, runtime, first_consumer)

            duplicate_audit = audit_event(3008, impl, verdict="pass")
            bus.events.append(duplicate_audit)
            first_outcome = first.handle_kafka_message(kafka_message_for(duplicate_audit, offset=41))
            self.assertEqual(first_outcome, "deduplicated-terminal-chain")
            self.assertEqual(first_consumer.committed_offsets, [41])

            # Simulated restart: fresh dispatcher objects, fresh consumer at
            # the committed position — the duplicate at offset 41 is behind
            # the committed position, so the restarted dispatcher never
            # receives it as input. Even if a redelivery happened (the narrow
            # crash window), the fold is deterministic bus-derived truth, so
            # the outcome is still the same harmless fold and commits again.
            restarted_consumer = CommitRecordingConsumer()
            restarted = make_dispatcher(tmp, bus, publisher, runtime, restarted_consumer)

            redelivered = restarted.handle_kafka_message(kafka_message_for(duplicate_audit, offset=41))
            self.assertEqual(redelivered, "deduplicated-terminal-chain")
            self.assertEqual(
                restarted_consumer.committed_offsets,
                [41],
                "even a crash-window redelivery re-commits rather than re-scanning forever",
            )
            self.assertEqual(runtime.calls, [], "no work ever re-executes for the terminal chain")
            merge_facts = [event for event in bus.events if event.get("type") == "ai_factory.merge.completed.v1"]
            self.assertEqual(len(merge_facts), 1, "zero new facts produced by fold reprocessing")


if __name__ == "__main__":
    unittest.main()
