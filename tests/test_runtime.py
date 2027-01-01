"""Offline tests for ephemeral runtime command construction."""

from __future__ import annotations

import json
import os
import unittest
from contextlib import asynccontextmanager
from unittest.mock import patch

from ai_factory_runtime.catalog import load_actor_catalog
from ai_factory_runtime.runtime import AcpDockerRuntime


class RuntimeCommandTest(unittest.TestCase):
    def test_docker_command_is_ephemeral_nonprivileged_and_resource_limited(self):
        actor = load_actor_catalog().actors[0]
        runtime = AcpDockerRuntime(bootstrap_servers=[], output_topic="ai-factory.smoke.v1")
        args = runtime.docker_args(actor)
        self.assertIn("--rm", args)
        self.assertIn("-i", args)
        self.assertIn("--init", args)
        self.assertIn("no-new-privileges", args)
        self.assertIn("ALL", args)
        self.assertIn("--read-only", args)
        self.assertIn("0.25", args)
        self.assertIn("128m", args)
        self.assertIn("64", args)
        self.assertNotIn("--privileged", args)
        self.assertEqual(args[-2:], ["python", "/app/echo_agent.py"])

    def test_bootstrap_hostname_is_mapped_using_host_resolution(self):
        actor = load_actor_catalog().actors[0]
        runtime = AcpDockerRuntime(
            bootstrap_servers=["lenovo.local:9092"], output_topic="ai-factory.smoke.v1"
        )
        with patch("socket.gethostbyname", return_value="172.27.0.1"):
            args = runtime.docker_args(actor)
        index = args.index("--add-host")
        self.assertEqual(args[index + 1], "lenovo.local:172.27.0.1")

    def test_raw_key_named_auth_file_is_generically_redacted(self):
        import tempfile
        from pathlib import Path
        from ai_factory_runtime.catalog import AuthMountSpec
        from ai_factory_runtime.runtime import _redact_harness_auth

        secret_value = "raw-openai-compatible-test-secret-value"
        with tempfile.TemporaryDirectory() as tmp:
            auth = Path(tmp) / "openai-compatible-key"
            auth.write_text(secret_value + "\n", encoding="utf-8")
            serialized = json.dumps({"message": f"echoed {secret_value} here"})
            redacted = _redact_harness_auth(
                serialized,
                (AuthMountSpec(host_path=str(auth), container_path="/run/auth/openai-compatible-key"),),
            )
            self.assertNotIn(secret_value, redacted)
            self.assertIn("***REDACTED***", redacted)

    def test_delivery_command_uses_generic_catalog_auth_mounts_and_environment(self):
        import tempfile
        from pathlib import Path
        from ai_factory_runtime.delivery import DeliveryContext
        from ai_factory_runtime.routing import RoutingConfig

        catalog = load_actor_catalog()
        actor = catalog.actors[1]
        with tempfile.TemporaryDirectory() as tmp:
            auth = Path(tmp) / "credentials.toml"
            auth.write_text("api_key = 'test-secret-material'", encoding="utf-8")
            raw_key = Path(tmp) / "openai-compatible-credential"
            raw_key.write_text("test-raw-key-material\n", encoding="utf-8")
            mutable = json.loads(Path("contracts/actors/actor-catalog.v1.json").read_text(encoding="utf-8"))
            mutable["actors"][1]["runtime"]["auth_mounts"][0]["host_path"] = str(auth)
            mutable["actors"][1]["runtime"]["auth_mounts"][1]["host_path"] = str(raw_key)
            catalog_path = Path(tmp) / "catalog.json"
            catalog_path.write_text(json.dumps(mutable), encoding="utf-8")
            actor = load_actor_catalog(catalog_path).actors[1]
            delivery = DeliveryContext(
                workdir=Path(tmp) / "work",
                routing=RoutingConfig(target_repository="example/repo", base_branch="main"),
                branch="ai-factory/test",
                actor_name="ai-factory-builder",
                actor_email="ai-factory-builder@ai-factory.local",
                base_sha="0" * 40,
                prepare_receipt={},
                prompt="prompt",
            )
            runtime = AcpDockerRuntime(bootstrap_servers=[], output_topic="ai-factory.smoke.v1")
            args = runtime.docker_args(actor, delivery=delivery)
            self.assertIn(f"{auth}:/home/builder/.config/goose:ro", args)
            self.assertIn(f"{raw_key}:/run/auth/openai-compatible-credential:ro", args)
            self.assertNotIn("DEVIN_MODEL=swe-2-1-medium", args)
            self.assertNotIn("AI_FACTORY_KAFKA_BOOTSTRAP_SERVERS", " ".join(args))
            self.assertIn("--user", args)
            self.assertIn(f"/home/builder/.config:rw,exec,nosuid,size=32m,uid={os.getuid()},gid={os.getgid()}", args)


if __name__ == "__main__":
    unittest.main()


class RuntimeDurabilityTest(unittest.TestCase):
    def test_post_capture_teardown_sigkill_does_not_invalidate_session(self):
        """ACP completion remains logically successful when teardown kills the process."""
        import asyncio
        import tempfile
        from contextlib import asynccontextmanager
        from pathlib import Path

        class Response:
            stop_reason = "end_turn"
            usage = {"inputTokens": 11, "outputTokens": 7}

        class Session:
            session_id = "session-test"

        class Initialized:
            protocol_version = 1

        class Connection:
            async def initialize(self, **_kwargs):
                return Initialized()

            async def new_session(self, **_kwargs):
                return Session()

            async def prompt(self, **_kwargs):
                return Response()

        class Process:
            returncode = -9
            stderr = None

        @asynccontextmanager
        async def fake_spawn(*_args, **_kwargs):
            yield Connection(), Process()

        actor = load_actor_catalog().actors[0]
        event = {"id": "12345678-1234-1234-1234-123456789abc", "data": {}}
        with tempfile.TemporaryDirectory() as tmp:
            runtime = AcpDockerRuntime(job_log_root=tmp, bootstrap_servers=[], output_topic="ai-factory.smoke.v1")
            import socket
            import _socket

            # The offline runner hard-disables even local socketpairs, while
            # asyncio requires one for its internal self-pipe. Restoring the
            # interpreter primitive here permits no network access: it is a
            # process-local asynchronous wakeup primitive only.
            with (
                patch("socket.socketpair", _socket.socketpair),
                patch("acp.spawn_agent_process", fake_spawn),
                patch("ai_factory_runtime.runtime.image_present_locally", return_value=True),
            ):
                result = runtime.run_job(actor, event, attempt=1, job_id="durability-test")
            self.assertEqual(result.outcome, "exited")
            self.assertEqual(result.exit_code, -9)
            self.assertTrue(result.session_completed)
            final = json.loads((Path(tmp) / "durability-test.json").read_text())
            checkpoint = json.loads((Path(tmp) / "durability-test.checkpoint.json").read_text())
            self.assertTrue(final["teardown_death_after_completion"])
            self.assertEqual(final["protocol_result"]["stop_reason"], "end_turn")
            self.assertEqual(final["usage_accounting"]["token_measurement"]["input_tokens"], 11)
            self.assertEqual(checkpoint["lifecycle_stage"], "host-runtime-finalized")
            self.assertEqual(checkpoint["protocol_result"]["usage"], {"inputTokens": 11, "outputTokens": 7})

    def test_usage_checkpoint_extraction_skips_checkpoint_only_when_final_exists(self):
        import json as _json
        import tempfile
        from pathlib import Path
        from scripts.economics.extract_usage_evidence import scan_roots

        base = {
            "job_id": "job-partial",
            "triggering_event_id": "12345678-1234-1234-1234-123456789abc",
            "actor_identity": "urn:ai-factory:actor:builder.test",
            "protocol_exchanges": [],
            "session_updates": [
                {"session_id": "s", "update": {"sessionUpdate": "usage_update", "usage": {"inputTokens": 3, "outputTokens": 2}}}
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "job-partial.checkpoint.json").write_text(_json.dumps(base), encoding="utf-8")
            measured, _raw, _skipped = scan_roots([root])
            self.assertEqual(len(measured), 1)
            self.assertEqual(measured[0]["artifact_kind"], "incremental-checkpoint")
            (root / "job-partial.json").write_text(_json.dumps(base), encoding="utf-8")
            measured, _raw, _skipped = scan_roots([root])
            self.assertEqual(len(measured), 1)
            self.assertNotIn("artifact_kind", measured[0])


class _StubbornProcess:
    """Agent-process double reproducing the forensic unresponsive conditions.

    The stubborn agent is mid-turn forever (``prompt`` never returns), keeps
    its stdout/stderr pipes open, never observes stdin EOF, and ignores
    SIGTERM. Only SIGKILL can end it. ``kill_is_effective=False`` models a
    runtime that performs no effective kill at all — behaviorally identical
    to the pre-fix code path, which never killed anything on the timeout
    path.
    """

    def __init__(self, *, kill_is_effective: bool = True) -> None:
        self.returncode = None
        self.stderr = None
        self.kill_is_effective = kill_is_effective
        self.kill_calls = 0
        self.terminate_calls = 0
        self.events: list[str] = []
        self.exited = None  # bound to the running loop inside the spawn fake

    def bind_loop(self) -> None:
        import asyncio

        if self.exited is None:
            self.exited = asyncio.Event()

    def kill(self) -> None:
        self.kill_calls += 1
        self.events.append("process-kill")
        if self.kill_is_effective:
            self.returncode = -9
            self.exited.set()

    def terminate(self) -> None:
        self.terminate_calls += 1
        self.events.append("process-terminate-ignored")

    async def wait(self):
        await self.exited.wait()
        return self.returncode


class _StubbornConnection:
    """Connection double whose prompt never returns (agent stuck mid-turn)."""

    def __init__(self, process: _StubbornProcess) -> None:
        self._process = process

    async def initialize(self, **_kwargs):
        class Initialized:
            protocol_version = 1

        return Initialized()

    async def new_session(self, **_kwargs):
        class Session:
            session_id = "session-stubborn"

        return Session()

    async def prompt(self, **_kwargs):
        import asyncio

        self._process.events.append("prompt-hangs-forever")
        await asyncio.Event().wait()
        raise AssertionError("unreachable: the stubborn agent never responds")


class _SuccessfulConnection:
    """Connection double that completes the session normally."""

    async def initialize(self, **_kwargs):
        class Initialized:
            protocol_version = 1

        return Initialized()

    async def new_session(self, **_kwargs):
        class Session:
            session_id = "session-ok"

        return Session()

    async def prompt(self, **_kwargs):
        class Response:
            stop_reason = "end_turn"
            usage = {"inputTokens": 11, "outputTokens": 7}

        return Response()


class RuntimeBoundedTeardownTest(unittest.TestCase):
    """Regression coverage for the 2026-12-28 teardown-ordering deadlock.

    Every spawn fake in this class models the installed ``acp`` transport
    exit ordering exactly as the forensic case established it: the graceful
    connection close runs BEFORE the library's own subprocess teardown
    (stdin close -> terminate -> kill) and cannot return until the child's
    stdio reaches EOF — which only happens when the child process dies.
    Pre-fix, nothing on the timeout path ever killed the process, so the
    close and the kill waited on each other forever: a 5.5-hour silent
    dispatcher wedge.
    """

    JOB_ID = "stubborn-timeout"

    @staticmethod
    def _stubborn_actor(timeout_seconds: float):
        import dataclasses

        actor = load_actor_catalog().actors[0]
        runtime_spec = dataclasses.replace(actor.runtime, timeout_seconds=timeout_seconds)
        return dataclasses.replace(actor, runtime=runtime_spec)

    @staticmethod
    def _make_runtime(job_log_root, **bounds):
        """Construct the runtime, passing only teardown-budget overrides the
        installed runtime accepts.

        This keeps the regression mechanically faithful when the test file is
        applied to the pre-fix code path: the pre-fix constructor accepts no
        bound overrides, so the tests then run with the pre-fix unbounded
        behavior and fail by observing the deadlock itself, never by
        tripping over the new constructor surface.
        """

        import inspect

        parameters = inspect.signature(AcpDockerRuntime.__init__).parameters
        accepted = {name: value for name, value in bounds.items() if name in parameters}
        return AcpDockerRuntime(
            job_log_root=job_log_root,
            bootstrap_servers=[],
            output_topic="ai-factory.smoke.v1",
            **accepted,
        )

    @staticmethod
    def _make_stubborn_spawn(*, kill_is_effective: bool = True, close_never_completes: bool = False):
        """Spawn fake with the library's inverted (deadlocking) exit ordering."""

        spawned: list[_StubbornProcess] = []

        @asynccontextmanager
        async def fake_spawn(*_args, **_kwargs):
            import asyncio

            process = _StubbornProcess(kill_is_effective=kill_is_effective)
            process.bind_loop()
            spawned.append(process)
            try:
                yield _StubbornConnection(process), process
            finally:
                # Faithful model of the acp exit path that produced the
                # deadlock: the graceful connection close executes before any
                # subprocess teardown and parks until the process dies and
                # the pipe reaches EOF.
                process.events.append("transport-close-started")
                if close_never_completes:
                    await asyncio.Event().wait()
                else:
                    await process.exited.wait()
                process.events.append("transport-close-returned")

        return fake_spawn, spawned

    @staticmethod
    def _docker_run_recorder(docker_calls: list, *, returncode: int = 0):
        from types import SimpleNamespace

        def fake_run(cmd, **kwargs):
            docker_calls.append((list(cmd), dict(kwargs)))
            return SimpleNamespace(
                returncode=returncode,
                stdout="ai-factory-job-container",
                stderr="",
            )

        return fake_run

    def _run_job_in_daemon_thread(self, runtime, actor, job_id):
        """Run one job in a joinable daemon thread.

        The daemon-thread guard is what makes the regression mechanically
        assertable: if the failure path ever wedges again, the test fails in
        bounded wall-clock time instead of hanging the offline suite the way
        the real factory hung for 5.5 hours.
        """

        import threading
        import time

        event = {"id": "12345678-1234-1234-1234-123456789abc", "data": {}}
        holder = {}

        def run() -> None:
            holder["result"] = runtime.run_job(actor, event, attempt=1, job_id=job_id)

        started = time.monotonic()
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        thread.join(timeout=10.0)
        return thread, time.monotonic() - started, holder

    def test_stubborn_agent_timeout_completes_failure_path_bounded(self):
        """A timed-out unresponsive agent now fails fast, recorded, cleaned up.

        Conditions match the forensic case exactly: the agent is mid-turn,
        never returns a prompt response, never observes stdin EOF, keeps the
        transport pipe open, and ignores SIGTERM. The failure path must
        record the timeout outcome, reach the final checkpoint stage,
        force-remove exactly the job container once, and return in seconds.
        """
        import shutil
        import tempfile
        import _socket
        from pathlib import Path

        fake_spawn, spawned = self._make_stubborn_spawn()
        actor = self._stubborn_actor(timeout_seconds=0.05)
        docker_calls: list = []
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)

        runtime = self._make_runtime(
            tmp,
            process_kill_wait_seconds=0.2,
            transport_teardown_timeout_seconds=2.0,
        )

        with (
            patch("socket.socketpair", _socket.socketpair),
            patch("acp.spawn_agent_process", fake_spawn),
            patch(
                "ai_factory_runtime.runtime.subprocess.run",
                side_effect=self._docker_run_recorder(docker_calls),
            ),
        ):
            thread, elapsed, holder = self._run_job_in_daemon_thread(runtime, actor, self.JOB_ID)

        self.assertFalse(
            thread.is_alive(),
            "REGRESSION (teardown-ordering deadlock): the timeout failure path "
            "did not complete; the dispatcher would wedge silently again",
        )
        self.assertLess(
            elapsed,
            5.0,
            f"failure path must complete in seconds, took {elapsed:.2f}s",
        )
        result = holder["result"]
        self.assertEqual(result.outcome, "timeout")
        self.assertIsNone(result.exit_code)
        self.assertIn("timeout_seconds", str(result.error))

        final = json.loads((Path(tmp) / f"{self.JOB_ID}.json").read_text(encoding="utf-8"))
        checkpoint = json.loads((Path(tmp) / f"{self.JOB_ID}.checkpoint.json").read_text(encoding="utf-8"))
        self.assertEqual(final["outcome"], "timeout")
        self.assertFalse(final["transport_teardown_exceeded_bound"])
        self.assertEqual(final["timeout_container_cleanup"]["returncode"], 0)
        self.assertEqual(checkpoint["lifecycle_stage"], "host-runtime-finalized")
        stages = [entry["stage"] for entry in checkpoint["stage_history"]]
        self.assertIn("acp-session-incomplete", stages)
        self.assertIn("acp-transport-teardown-returned", stages)

        # Container hygiene: exactly one force-removal of exactly this job's
        # uniquely named container, never any other workload. (The pre-flight
        # image inspection is filtered out: it is read-only daemon state, not
        # workload mutation.)
        self.assertEqual(
            [cmd for cmd, _kwargs in docker_calls if cmd[:2] != ["docker", "image"]],
            [["docker", "rm", "-f", f"ai-factory-job-{self.JOB_ID}"]],
        )

        # The fix itself, asserted as ordering evidence: the process was
        # killed BEFORE the graceful transport close began, and the close
        # only returned because of that kill.
        process = spawned[0]
        self.assertGreaterEqual(process.kill_calls, 1)
        self.assertIn("prompt-hangs-forever", process.events)
        self.assertLess(
            process.events.index("process-kill"),
            process.events.index("transport-close-started"),
        )
        self.assertIn("transport-close-returned", process.events)

    def test_regression_fixture_reproduces_the_prefixed_deadlock(self):
        """The fixture reproduces the real deadlock when nothing kills the agent.

        With an ineffective kill — behaviorally identical to the pre-fix
        runtime, which performed no process kill at all on the timeout path —
        the same failure path wedges inside the transport close forever.
        Applied to the pre-fix code, the main regression test fails exactly
        this way (run_job never returns); the join-timeout guard keeps this
        demonstration bounded for the suite. The transport teardown bound is
        raised here so the demonstration isolates the kill-first mechanism:
        the hang persists precisely because no effective kill breaks the
        circular wait.
        """
        import shutil
        import tempfile
        import _socket

        fake_spawn, spawned = self._make_stubborn_spawn(kill_is_effective=False)
        actor = self._stubborn_actor(timeout_seconds=0.05)
        docker_calls: list = []
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)

        runtime = self._make_runtime(
            tmp,
            process_kill_wait_seconds=0.1,
            transport_teardown_timeout_seconds=3600.0,
        )

        import threading
        import time

        event = {"id": "12345678-1234-1234-1234-123456789abc", "data": {}}
        holder = {}

        def run() -> None:
            holder["result"] = runtime.run_job(actor, event, attempt=1, job_id="prefixed-wedge")

        started = time.monotonic()
        thread = threading.Thread(target=run, daemon=True)
        with (
            patch("socket.socketpair", _socket.socketpair),
            patch("acp.spawn_agent_process", fake_spawn),
            patch(
                "ai_factory_runtime.runtime.subprocess.run",
                side_effect=self._docker_run_recorder(docker_calls),
            ),
        ):
            thread.start()
            thread.join(timeout=3.0)
        elapsed = time.monotonic() - started

        self.assertTrue(
            thread.is_alive(),
            "the no-kill fixture must deadlock (the pre-fix code path); "
            f"it returned after {elapsed:.2f}s instead",
        )
        process = spawned[0]
        self.assertGreaterEqual(process.kill_calls, 1)
        self.assertIn("prompt-hangs-forever", process.events)
        self.assertIn("transport-close-started", process.events)
        self.assertNotIn("transport-close-returned", process.events)
        # The kill-first container removal still happened before the wedge.
        # (The pre-flight image inspection is filtered out: read-only daemon
        # state, not workload mutation.)
        self.assertEqual(
            [cmd for cmd, _kwargs in docker_calls if cmd[:2] != ["docker", "image"]],
            [["docker", "rm", "-f", "ai-factory-job-prefixed-wedge"]],
        )

    def test_transport_exit_is_bounded_when_close_never_completes(self):
        """Backstop bound: even a wedged graceful close cannot wedge the factory.

        The process dies and the container is removed, but the transport
        close itself never returns. The runtime must still finish the failure
        path inside its bounded teardown budget and record that the bound was
        exceeded, with all captured evidence retained.
        """
        import shutil
        import tempfile
        import time
        import _socket
        from pathlib import Path

        fake_spawn, spawned = self._make_stubborn_spawn(close_never_completes=True)
        actor = self._stubborn_actor(timeout_seconds=0.05)
        docker_calls: list = []
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)

        runtime = self._make_runtime(
            tmp,
            process_kill_wait_seconds=0.1,
            transport_teardown_timeout_seconds=0.2,
        )

        with (
            patch("socket.socketpair", _socket.socketpair),
            patch("acp.spawn_agent_process", fake_spawn),
            patch(
                "ai_factory_runtime.runtime.subprocess.run",
                side_effect=self._docker_run_recorder(docker_calls),
            ),
        ):
            thread, elapsed, holder = self._run_job_in_daemon_thread(runtime, actor, "wedge-close")

        self.assertFalse(
            thread.is_alive(),
            "REGRESSION: the bounded transport exit did not complete; the "
            "failure path would wedge behind a never-returning close again",
        )
        self.assertLess(elapsed, 5.0, f"bounded teardown took {elapsed:.2f}s")
        result = holder["result"]
        self.assertEqual(result.outcome, "timeout")
        final = json.loads((Path(tmp) / "wedge-close.json").read_text(encoding="utf-8"))
        checkpoint = json.loads((Path(tmp) / "wedge-close.checkpoint.json").read_text(encoding="utf-8"))
        self.assertTrue(final["transport_teardown_exceeded_bound"])
        self.assertEqual(final["timeout_container_cleanup"]["returncode"], 0)
        self.assertEqual(checkpoint["lifecycle_stage"], "host-runtime-finalized")
        process = spawned[0]
        self.assertGreaterEqual(process.kill_calls, 1)
        self.assertIn("transport-close-started", process.events)
        self.assertNotIn("transport-close-returned", process.events)

    def test_spawn_startup_is_bounded_when_transport_never_enters(self):
        """A spawn that never completes is bounded too, and recorded as failure."""

        import asyncio
        import shutil
        import tempfile
        import time
        import _socket
        from pathlib import Path

        class HangingEnterSpawn:
            async def __aenter__(self):
                await asyncio.Event().wait()
                raise AssertionError("unreachable")

            async def __aexit__(self, *_args):
                return False

        actor = self._stubborn_actor(timeout_seconds=0.05)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        runtime = self._make_runtime(tmp, spawn_startup_timeout_seconds=0.1)

        with (
            patch("socket.socketpair", _socket.socketpair),
            patch("acp.spawn_agent_process", lambda *_args, **_kwargs: HangingEnterSpawn()),
            patch("ai_factory_runtime.runtime.image_present_locally", return_value=True),
        ):
            thread, elapsed, holder = self._run_job_in_daemon_thread(runtime, actor, "wedge-spawn")

        self.assertFalse(
            thread.is_alive(),
            "REGRESSION: a never-entering transport wedged the job path; the "
            "spawn startup bound did not fire",
        )
        self.assertLess(elapsed, 5.0, f"bounded spawn took {elapsed:.2f}s")
        result = holder["result"]
        self.assertEqual(result.outcome, "protocol-error")
        self.assertIn("container spawn failed", str(result.error))
        checkpoint = json.loads((Path(tmp) / "wedge-spawn.checkpoint.json").read_text(encoding="utf-8"))
        self.assertEqual(checkpoint["lifecycle_stage"], "host-runtime-finalized")

    def test_failed_job_kill_wait_is_bounded_when_wait_never_returns(self):
        """Focused bound: the kill->wait step cannot hang on a zombie process."""

        import asyncio
        import shutil
        import tempfile
        import time

        class ZombieProcess:
            def __init__(self):
                self.returncode = None
                self.kill_calls = 0

            def kill(self):
                self.kill_calls += 1
                self.returncode = -9

            async def wait(self):
                await asyncio.Event().wait()
                return self.returncode

        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)

        async def scenario():
            runtime = self._make_runtime(tmp, process_kill_wait_seconds=0.1)
            process = ZombieProcess()
            started = time.monotonic()
            cleanup = await runtime._force_teardown_failed_job(process, "bounded-kill")
            return process, time.monotonic() - started, cleanup

        import _socket

        # Same documented offline-runner exception as the durability test:
        # asyncio requires one process-local socketpair for its internal
        # self-pipe wakeup primitive; this restores exactly that primitive
        # and permits no network access.
        with (
            patch("socket.socketpair", _socket.socketpair),
            patch(
                "ai_factory_runtime.runtime.subprocess.run",
                side_effect=self._docker_run_recorder([]),
            ),
        ):
            process, elapsed, cleanup = asyncio.run(scenario())

        self.assertLess(elapsed, 2.0, f"kill wait took {elapsed:.2f}s")
        self.assertEqual(process.kill_calls, 1)
        self.assertEqual(cleanup["returncode"], 0)

    def test_container_removal_passes_explicit_bound_and_records_docker_errors(self):
        """Focused bound: docker rm -f carries an explicit timeout and fails soft."""

        import subprocess as subprocess_module

        calls: list = []

        def fake_run(cmd, **kwargs):
            calls.append((list(cmd), dict(kwargs)))
            raise subprocess_module.TimeoutExpired(cmd, timeout=kwargs.get("timeout"))

        runtime = self._make_runtime(
            "unused-job-logs", container_remove_timeout_seconds=0.25
        )
        with patch("ai_factory_runtime.runtime.subprocess.run", side_effect=fake_run):
            cleanup = runtime._remove_job_container("bounded-remove")

        self.assertEqual(
            calls[0][0],
            ["docker", "rm", "-f", "ai-factory-job-bounded-remove"],
        )
        self.assertEqual(calls[0][1]["timeout"], 0.25)
        self.assertEqual(set(cleanup), {"error"})
        self.assertIn("TimeoutExpired", cleanup["error"])

    def test_stderr_collection_is_bounded_and_success_path_is_unchanged(self):
        """Focused bound: a never-EOF stderr cannot stall completion; no kill on success."""

        import shutil
        import tempfile
        import time
        import _socket
        from pathlib import Path

        class NeverEofStderr:
            async def read(self):
                import asyncio

                await asyncio.Event().wait()
                return b""

        class SuccessfulProcess:
            returncode = 0
            stderr = None
            kill_calls = 0

            def kill(self):
                self.kill_calls += 1

        process = SuccessfulProcess()
        process.stderr = NeverEofStderr()

        @asynccontextmanager
        async def fake_spawn(*_args, **_kwargs):
            yield _SuccessfulConnection(), process

        actor = self._stubborn_actor(timeout_seconds=5.0)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        runtime = self._make_runtime(tmp, stderr_collect_timeout_seconds=0.1)
        event = {"id": "12345678-1234-1234-1234-123456789abc", "data": {}}

        with (
            patch("socket.socketpair", _socket.socketpair),
            patch("acp.spawn_agent_process", fake_spawn),
            patch("ai_factory_runtime.runtime.image_present_locally", return_value=True),
        ):
            started = time.monotonic()
            result = runtime.run_job(actor, event, attempt=1, job_id="stderr-wedge")
            elapsed = time.monotonic() - started

        self.assertLess(elapsed, 5.0, f"stderr collection took {elapsed:.2f}s")
        self.assertEqual(result.outcome, "exited")
        self.assertTrue(result.session_completed)
        self.assertEqual(process.kill_calls, 0)
        final = json.loads((Path(tmp) / "stderr-wedge.json").read_text(encoding="utf-8"))
        self.assertEqual(final["container_stderr"], "")
        self.assertEqual(final["protocol_result"]["stop_reason"], "end_turn")
        self.assertFalse(final["transport_teardown_exceeded_bound"])
