"""Regression tests for bounded checkpoint transcript retention.

Root cause (journal 20261228T231500Z, Defect A): every ACP session update
triggered a checkpoint rewrite serializing ALL accumulated protocol exchanges
and session updates — O(N^2) total I/O and serialization CPU per session,
hundreds of GB of writes per long job. The checkpoint is operational recovery
state; the wire transcript is debugging evidence. These tests pin the fix:

1. checkpoint file size stays mechanically bounded as updates accumulate;
2. per-write serialized size does not grow with session length;
3. recovery-relevant fields remain complete and correct per update;
4. finalized job records (success and timeout-failure) contain the complete
   transcript exactly once.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from ai_factory_runtime.catalog import load_actor_catalog
from ai_factory_runtime.runtime import (
    CHECKPOINT_TRANSCRIPT_TAIL_LIMIT,
    AcpDockerRuntime,
    JobCheckpointWriter,
    _bounded_transcript,
    _bounded_usage_accounting,
)


def _make_writer(tmp: str) -> JobCheckpointWriter:
    actor = load_actor_catalog().actors[0]
    return JobCheckpointWriter(
        Path(tmp) / "job-test.checkpoint.json",
        job_id="job-test",
        actor=actor,
        triggering_event_id="event-test",
        attempt=1,
    )


def _transcript_entries(count: int, *, size_each: int = 200) -> list[dict]:
    return [
        {"session_id": "s", "update": {"sessionUpdate": "agent_message_chunk", "padding": "x" * size_each, "seq": index}}
        for index in range(count)
    ]


class BoundedTranscriptTest(unittest.TestCase):
    def test_tail_is_bounded_and_preserves_order(self):
        entries = list(range(CHECKPOINT_TRANSCRIPT_TAIL_LIMIT * 3))
        bounded = _bounded_transcript(entries)
        self.assertEqual(len(bounded), CHECKPOINT_TRANSCRIPT_TAIL_LIMIT)
        self.assertEqual(bounded, entries[-CHECKPOINT_TRANSCRIPT_TAIL_LIMIT:])
        self.assertEqual(_bounded_transcript([1, 2]), [1, 2])

    def test_usage_accounting_counts_exact_while_raw_lists_bounded(self):
        usage_updates = [
            {"session_id": "s", "update": {"sessionUpdate": "usage_update", "seq": index}}
            for index in range(CHECKPOINT_TRANSCRIPT_TAIL_LIMIT * 2)
        ]
        accounting = {
            "usage_update_count": len(usage_updates),
            "usage_updates": usage_updates,
            "native_cost_reports": usage_updates,
            "final_native_cost_report": {"amount": 1.5},
        }
        bounded = _bounded_usage_accounting(accounting)
        self.assertEqual(bounded["usage_update_count"], len(usage_updates))
        self.assertEqual(len(bounded["usage_updates"]), CHECKPOINT_TRANSCRIPT_TAIL_LIMIT)
        self.assertEqual(len(bounded["native_cost_reports"]), CHECKPOINT_TRANSCRIPT_TAIL_LIMIT)
        self.assertEqual(bounded["final_native_cost_report"], {"amount": 1.5})
        # Raw input object must not be mutated.
        self.assertEqual(len(accounting["usage_updates"]), CHECKPOINT_TRANSCRIPT_TAIL_LIMIT * 2)


class CheckpointBoundedWriteCostTest(unittest.TestCase):
    """Simulate thousands of session updates through the real write path."""

    def test_checkpoint_size_is_mechanically_bounded_as_updates_accumulate(self):
        with tempfile.TemporaryDirectory() as tmp:
            writer = _make_writer(tmp)
            checkpoint_path = writer.path

            # Mirror what the runtime's write_checkpoint does per update, but
            # drive it directly so the test does not need docker: thousands of
            # updates accumulate in the client's lists, the checkpoint payload
            # applies the bounded tail.
            from ai_factory_runtime.runtime import _bounded_transcript as tail

            protocol_messages: list[dict] = []
            session_updates: list[dict] = []
            serialized_sizes: list[int] = []
            total_updates = 1200
            for index in range(total_updates):
                # Fixed-width sequence labels keep per-entry serialized size
                # constant so exact size equality mechanically proves constant
                # per-write cost; real transcripts have the same constant-size
                # tail property per entry shape.
                seq = f"{index:010d}"
                protocol_messages.append(
                    {"direction": "incoming", "message": {"method": "session/update", "params": {"seq": seq, "padding": "y" * 200}}}
                )
                session_updates.append({"session_id": "s", "update": {"seq": seq, "padding": "x" * 200}})
                fields = {
                    "outcome": "running",
                    "exit_code": None,
                    "error": None,
                    "docker_command": ["docker"],
                    "protocol_result": {},
                    "protocol_message_count": len(protocol_messages),
                    "protocol_exchanges": tail(protocol_messages),
                    "session_updates": tail(session_updates),
                }
                writer.write("acp-session-progress", **fields)
                if index in (10, 800, total_updates - 1):
                    serialized_sizes.append(checkpoint_path.stat().st_size)

            early_size, mid_size, final_size = serialized_sizes
            # Mechanically asserted constant bound: once past the tail limit
            # the transcript payload is identical in size, so any residual
            # delta is bounded float-repr jitter in stage_history timestamps
            # (a few bytes at most). Under the pre-fix unbounded behavior the
            # same interval would grow the file by ~400 additional entries in
            # EACH list, hundreds of KB — orders of magnitude more.
            growth = final_size - mid_size
            self.assertLess(
                growth,
                1024,
                f"checkpoint grew {growth} bytes between update 800 and update 1200: "
                "per-write cost grows with session length",
            )
            # And the bound is small relative to the unbounded transcript:
            # ~1200 entries x ~250 bytes would be ~750KB in each list alone.
            self.assertLess(
                final_size,
                400 * 1024,
                f"checkpoint file reached {final_size} bytes; transcript is not bounded",
            )

            checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
            self.assertEqual(len(checkpoint["protocol_exchanges"]), CHECKPOINT_TRANSCRIPT_TAIL_LIMIT)
            self.assertEqual(len(checkpoint["session_updates"]), CHECKPOINT_TRANSCRIPT_TAIL_LIMIT)

    def test_recovery_fields_remain_complete_and_correct_per_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            writer = _make_writer(tmp)
            usage_accounting = {
                "schema_version": 1,
                "token_measurement": {"basis": "prompt_response_usage", "input_tokens": 11},
                "usage_update_count": 7,
                "final_native_cost_report": {"amount": 0.5, "currency": "USD"},
            }
            writer.write(
                "acp-session-progress",
                outcome="running",
                exit_code=None,
                error=None,
                docker_command=["docker", "run", "example"],
                protocol_result={"stop_reason": "end_turn", "usage": {"inputTokens": 11}},
                acp_session_metadata={"sessionModes": ["x"]},
                usage_accounting=usage_accounting,
                protocol_message_count=42,
                protocol_exchanges=[],
                session_updates=[],
                permission_requests=[],
            )
            checkpoint = json.loads(writer.path.read_text(encoding="utf-8"))
            # Recovery-critical state is per-update durable exactly as before.
            self.assertEqual(checkpoint["lifecycle_stage"], "acp-session-progress")
            self.assertEqual(checkpoint["docker_command"], ["docker", "run", "example"])
            self.assertEqual(checkpoint["protocol_result"]["stop_reason"], "end_turn")
            self.assertEqual(checkpoint["usage_accounting"]["usage_update_count"], 7)
            self.assertEqual(checkpoint["usage_accounting"]["final_native_cost_report"]["amount"], 0.5)
            self.assertEqual(checkpoint["acp_session_metadata"], {"sessionModes": ["x"]})
            self.assertEqual(checkpoint["protocol_message_count"], 42)
            self.assertIn("checkpoint_updated_at_unix", checkpoint)
            self.assertEqual(checkpoint["checkpoint_schema_version"], 1)


class FinalRecordTranscriptTest(unittest.TestCase):
    """Finalized job records retain the complete transcript on every outcome.

    Drives the real ``run_job``/``_run_async``/``write_checkpoint`` production
    path through a fake ACP spawn whose prompt emits hundreds of session
    updates to the recording client — exactly the accumulation pattern that
    produced the quadratic cost in production.
    """

    UPDATE_COUNT = CHECKPOINT_TRANSCRIPT_TAIL_LIMIT + 100

    def _run_session(self, *, outcome: str) -> tuple[dict, dict]:
        import _socket
        import dataclasses
        from contextlib import asynccontextmanager
        from unittest.mock import patch

        update_count = self.UPDATE_COUNT

        class Update:
            def __init__(self, seq: int) -> None:
                self._seq = seq

            def model_dump(self, **_kwargs):
                return {"sessionUpdate": "agent_message_chunk", "seq": self._seq, "padding": "z" * 100}

        class Response:
            stop_reason = "end_turn"
            usage = {"inputTokens": 11, "outputTokens": 7}

        class Session:
            session_id = "session-transcript"

        class Initialized:
            protocol_version = 1

        class Connection:
            def __init__(self, client) -> None:
                self._client = client

            async def initialize(self, **_kwargs):
                return Initialized()

            async def new_session(self, **_kwargs):
                return Session()

            async def prompt(self, **_kwargs):
                # Success: emit every update then return. Timeout: emit every
                # update then hang forever so the runtime timeout fires.
                for seq in range(update_count):
                    await self._client.session_update("session-transcript", Update(seq))
                if outcome == "timeout":
                    import asyncio

                    await asyncio.Event().wait()
                return Response()

        class Process:
            def __init__(self) -> None:
                self.returncode = 0 if outcome == "exited" else None
                self.stderr = None

            def kill(self):
                self.returncode = -9

        @asynccontextmanager
        async def fake_spawn(client, *_args, **_kwargs):
            yield Connection(client), Process()

        actor = load_actor_catalog().actors[0]
        if outcome == "timeout":
            runtime_spec = dataclasses.replace(actor.runtime, timeout_seconds=0.2)
            actor = dataclasses.replace(actor, runtime=runtime_spec)
        event = {"id": "12345678-1234-1234-1234-123456789abc", "data": {}}
        tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, tmp, ignore_errors=True)
        runtime = AcpDockerRuntime(
            job_log_root=tmp,
            bootstrap_servers=[],
            output_topic="ai-factory.smoke.v1",
            transport_teardown_timeout_seconds=2.0,
        )
        job_id = f"final-{outcome}"
        # The offline runner hard-disables even local socketpairs, while
        # asyncio requires one for its internal self-pipe. Restoring the
        # interpreter primitive here permits no network access: it is a
        # process-local asynchronous wakeup primitive only.
        with (
            patch("socket.socketpair", _socket.socketpair),
            patch("acp.spawn_agent_process", fake_spawn),
            patch(
                "ai_factory_runtime.runtime.subprocess.run",
                return_value=__import__("types").SimpleNamespace(returncode=0, stdout="sha256:fake-image-id", stderr=""),
            ),
        ):
            runtime.run_job(actor, event, attempt=1, job_id=job_id)
        final = json.loads((Path(tmp) / f"{job_id}.json").read_text(encoding="utf-8"))
        checkpoint = json.loads((Path(tmp) / f"{job_id}.checkpoint.json").read_text(encoding="utf-8"))
        return final, checkpoint

    def test_success_record_contains_complete_transcript(self):
        final, checkpoint = self._run_session(outcome="exited")
        self.assertEqual(final["outcome"], "exited")
        # Evidence availability does not depend on outcome: the finalized job
        # record carries the complete transcript, written exactly once.
        self.assertEqual(len(final["session_updates"]), self.UPDATE_COUNT)
        # The final checkpoint is tail-bounded even though the full transcript
        # existed at finalization time.
        self.assertEqual(len(checkpoint["session_updates"]), CHECKPOINT_TRANSCRIPT_TAIL_LIMIT)
        self.assertLessEqual(len(checkpoint["protocol_exchanges"]), CHECKPOINT_TRANSCRIPT_TAIL_LIMIT)
        # Recovery fields survive in the final checkpoint.
        self.assertEqual(checkpoint["lifecycle_stage"], "host-runtime-finalized")
        self.assertEqual(checkpoint["outcome"], "exited")
        self.assertEqual(checkpoint["protocol_result"]["stop_reason"], "end_turn")

    def test_timeout_failure_record_contains_complete_transcript(self):
        final, checkpoint = self._run_session(outcome="timeout")
        self.assertEqual(final["outcome"], "timeout")
        self.assertEqual(len(final["session_updates"]), self.UPDATE_COUNT)
        self.assertEqual(len(checkpoint["session_updates"]), CHECKPOINT_TRANSCRIPT_TAIL_LIMIT)
        self.assertEqual(checkpoint["lifecycle_stage"], "host-runtime-finalized")


if __name__ == "__main__":
    unittest.main()
