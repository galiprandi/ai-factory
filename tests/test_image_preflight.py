"""Offline no-network tests for the self-healing actor image pre-flight.

These tests cover the image-prune incident fix (journal 20261230T003500Z and
the 2026-12-31/2027-01-01 recurrence): locally-built actor images vanish
from the Docker host when external cleanup prunes unreferenced images, and
before this machinery every job burned three doomed retries dying as generic
ACP connection errors. The tests never touch Docker and never build an
image: all docker interaction is replaced by controlled doubles at the
subprocess boundary, so the offline suite can mechanically prove the three
paths — image-present fast path, image-missing with successful rebuild,
image-missing with failed/unavailable rebuild producing the distinct
fast-failure outcome.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import _socket

from ai_factory_runtime.catalog import load_actor_catalog
from ai_factory_runtime.runtime import (
    AcpDockerRuntime,
    image_missing_failure_reason,
    image_present_locally,
    rebuild_actor_image,
    resolve_actor_build_script,
)

EVENT = {"id": "12345678-1234-1234-1234-123456789abc", "data": {}}


def completed(returncode: int = 0, stdout: str = "sha256:abc", stderr: str = "") -> SimpleNamespace:
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


class ImagePresenceTest(unittest.TestCase):
    def test_present_when_inspect_succeeds_with_id(self) -> None:
        with patch(
            "ai_factory_runtime.runtime.subprocess.run",
            return_value=completed(0, "sha256:abc\n"),
        ) as run:
            self.assertTrue(image_present_locally("some-image:tag"))
        cmd = run.call_args[0][0]
        self.assertEqual(cmd[:3], ["docker", "image", "inspect"])
        self.assertIn("some-image:tag", cmd)

    def test_absent_when_inspect_fails(self) -> None:
        with patch(
            "ai_factory_runtime.runtime.subprocess.run",
            return_value=completed(1, "", "Error: No such image"),
        ):
            self.assertFalse(image_present_locally("gone:tag"))

    def test_absent_when_inspect_times_out(self) -> None:
        import subprocess as subprocess_module

        def raising(*_args, **kwargs):
            raise subprocess_module.TimeoutExpired(cmd="docker", timeout=kwargs.get("timeout"))

        with patch("ai_factory_runtime.runtime.subprocess.run", side_effect=raising):
            self.assertFalse(image_present_locally("gone:tag"))


class BuildScriptResolutionTest(unittest.TestCase):
    def test_resolves_goose_acp_script_for_goose_image_actor(self) -> None:
        catalog = load_actor_catalog()
        goose_actor = next(actor for actor in catalog.actors if actor.runtime.image.startswith("ai-factory-goose-acp:"))
        script = resolve_actor_build_script(goose_actor)
        self.assertIsNotNone(script)
        self.assertEqual(script.name, "build-image.sh")
        self.assertEqual(script.parent.name, "goose_acp")

    def test_no_script_for_echo_fixture_image(self) -> None:
        catalog = load_actor_catalog()
        echo_actor = next(actor for actor in catalog.actors if actor.actor_identity_suffix == "fixture.echo")
        self.assertIsNone(resolve_actor_build_script(echo_actor))

    def test_rebuild_passes_pinned_image_as_single_argument_and_is_bounded(self) -> None:
        catalog = load_actor_catalog()
        goose_actor = next(actor for actor in catalog.actors if actor.runtime.image.startswith("ai-factory-goose-acp:"))
        script = resolve_actor_build_script(goose_actor)
        assert script is not None
        with patch(
            "ai_factory_runtime.runtime.subprocess.run",
            return_value=completed(0, "built"),
        ) as run:
            evidence = rebuild_actor_image(goose_actor, script)
        cmd, kwargs = run.call_args[0][0], run.call_args[1]
        self.assertEqual(cmd[0], "bash")
        self.assertEqual(cmd[1], str(script))
        # Exactly the catalog-pinned image reference is passed — never a
        # floating tag, never an external registry substitution.
        self.assertEqual(cmd[2], goose_actor.runtime.image)
        self.assertEqual(len(cmd), 3)
        self.assertIsNotNone(kwargs.get("timeout"))
        self.assertEqual(evidence["outcome"], "exited")
        self.assertEqual(evidence["returncode"], 0)


class ImagePreflightRunJobTest(unittest.TestCase):
    """End-to-end run_job pre-flight behavior through controlled subprocess doubles."""

    def make_runtime(self, tmp: str) -> AcpDockerRuntime:
        return AcpDockerRuntime(job_log_root=tmp, bootstrap_servers=[], output_topic="ai-factory.smoke.v1")

    def goose_actor(self):
        catalog = load_actor_catalog()
        return next(actor for actor in catalog.actors if actor.runtime.image.startswith("ai-factory-goose-acp:"))

    def echo_actor(self):
        catalog = load_actor_catalog()
        return next(actor for actor in catalog.actors if actor.actor_identity_suffix == "fixture.echo")

    def test_image_present_fast_path_never_rebuilds_and_launches(self) -> None:
        """Fast path: image present locally — no rebuild, launch proceeds."""

        from contextlib import asynccontextmanager

        class Response:
            stop_reason = "end_turn"
            usage = None

        class Session:
            session_id = "s"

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
            returncode = 0
            stderr = None

        @asynccontextmanager
        async def fake_spawn(*_args, **_kwargs):
            yield Connection(), Process()

        actor = self.goose_actor()
        docker_calls: list = []

        def fake_docker(cmd, **kwargs):
            docker_calls.append(list(cmd))
            return completed(0, "sha256:present\n")

        with tempfile.TemporaryDirectory() as tmp:
            runtime = self.make_runtime(tmp)
            with (
                patch("socket.socketpair", _socket.socketpair),
                patch("acp.spawn_agent_process", fake_spawn),
                patch("ai_factory_runtime.runtime.subprocess.run", side_effect=fake_docker),
                patch("ai_factory_runtime.runtime.probe_model_capacity", return_value={"ok": True, "skipped": False, "model": "offline-double"}),
            ):
                result = runtime.run_job(actor, EVENT, attempt=1, job_id="fastpath")
            self.assertEqual(result.outcome, "exited")
            final = json.loads((Path(tmp) / "fastpath.json").read_text(encoding="utf-8"))
            preflight = final["image_preflight"]
            self.assertTrue(preflight["initial_inspection_present"])
            self.assertIsNone(preflight["rebuild"])
            # No bash invocation ever happened on the fast path: the only
            # docker interactions are inspection plus container hygiene.
            self.assertFalse(any("build-image.sh" in " ".join(call) for call in docker_calls))

    def test_image_missing_successful_rebuild_then_launch(self) -> None:
        """Recovery path: image pruned -> exactly one bounded rebuild -> launch."""

        from contextlib import asynccontextmanager

        class Response:
            stop_reason = "end_turn"
            usage = None

        class Session:
            session_id = "s"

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
            returncode = 0
            stderr = None

        @asynccontextmanager
        async def fake_spawn(*_args, **_kwargs):
            yield Connection(), Process()

        actor = self.goose_actor()
        state = {"inspect_count": 0, "rebuild_count": 0}

        def fake_docker(cmd, **kwargs):
            cmd = list(cmd)
            if cmd[:3] == ["docker", "image", "inspect"]:
                state["inspect_count"] += 1
                # First inspection: pruned/absent. After the rebuild ran,
                # the image exists again — exactly the self-healing behavior.
                if state["rebuild_count"] == 0:
                    return completed(1, "", "Error: No such image")
                return completed(0, "sha256:rebuilt\n")
            return completed(0, "sha256:present\n")

        def fake_run(cmd, **kwargs):
            cmd = list(cmd)
            if cmd and cmd[0] == "bash":
                state["rebuild_count"] += 1
                self.assertIn("build-image.sh", cmd[1])
                self.assertIsNotNone(kwargs.get("timeout"))
                return completed(0, "built ai-factory-goose-acp:1.64.0")
            return fake_docker(cmd, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            runtime = self.make_runtime(tmp)
            with (
                patch("socket.socketpair", _socket.socketpair),
                patch("acp.spawn_agent_process", fake_spawn),
                patch("ai_factory_runtime.runtime.subprocess.run", side_effect=fake_run),
                patch("ai_factory_runtime.runtime.probe_model_capacity", return_value={"ok": True, "skipped": False, "model": "offline-double"}),
            ):
                result = runtime.run_job(actor, EVENT, attempt=1, job_id="rebuilt")
            self.assertEqual(result.outcome, "exited")
            # At most one rebuild attempt per job launch, exactly once here.
            self.assertEqual(state["rebuild_count"], 1)
            final = json.loads((Path(tmp) / "rebuilt.json").read_text(encoding="utf-8"))
            preflight = final["image_preflight"]
            self.assertFalse(preflight["initial_inspection_present"])
            self.assertIsNotNone(preflight["rebuild"])
            self.assertEqual(preflight["rebuild"]["returncode"], 0)
            self.assertTrue(preflight["post_rebuild_inspection_present"])

    def test_image_missing_failed_rebuild_fails_fast_with_distinct_reason(self) -> None:
        """Fast failure: rebuild exits nonzero -> image-missing, never a launch."""

        actor = self.goose_actor()
        launch_attempted = {"spawned": False}

        def fake_spawn(*_args, **_kwargs):
            launch_attempted["spawned"] = True
            raise AssertionError("the doomed launch must never be attempted")

        def fake_run(cmd, **kwargs):
            cmd = list(cmd)
            if cmd and cmd[0] == "bash":
                return completed(17, "", "sha256sum: checksum mismatch")
            if cmd[:3] == ["docker", "image", "inspect"]:
                return completed(1, "", "Error: No such image")
            return completed(0)

        with tempfile.TemporaryDirectory() as tmp:
            runtime = self.make_runtime(tmp)
            with (
                patch("acp.spawn_agent_process", fake_spawn),
                patch("ai_factory_runtime.runtime.subprocess.run", side_effect=fake_run),
                patch("ai_factory_runtime.runtime.probe_model_capacity", return_value={"ok": True, "skipped": False, "model": "offline-double"}),
            ):
                started_result = runtime.run_job(actor, EVENT, attempt=1, job_id="fastfail-rebuild")
            self.assertFalse(launch_attempted["spawned"], "a doomed launch was attempted")
            self.assertEqual(started_result.outcome, "image-missing")
            self.assertIsNotNone(started_result.error)
            self.assertIn("pinned actor image", str(started_result.error))
            self.assertIn("status 17", str(started_result.error))
            # Distinct from ACP connection errors: the failure reason names
            # the image custody problem and the operator action verbatim.
            self.assertIn("not an ACP/agent failure", str(started_result.error))
            self.assertNotIn("Connection closed", str(started_result.error))
            final = json.loads((Path(tmp) / "fastfail-rebuild.json").read_text(encoding="utf-8"))
            self.assertEqual(final["outcome"], "image-missing")
            self.assertEqual(final["image_preflight"]["rebuild"]["returncode"], 17)
            checkpoint = json.loads((Path(tmp) / "fastfail-rebuild.checkpoint.json").read_text(encoding="utf-8"))
            self.assertEqual(checkpoint["lifecycle_stage"], "image-preflight-failed")
            # The fast failure is fast: no launch, no transport, no timeout
            # budget consumed — the job record is written immediately.
            self.assertLess(final["duration_seconds"], 30.0)

    def test_image_missing_without_build_script_fails_fast(self) -> None:
        """Fast failure: no rebuild available (echo fixture image) -> image-missing."""

        actor = self.echo_actor()
        launch_attempted = {"spawned": False}

        def fake_spawn(*_args, **_kwargs):
            launch_attempted["spawned"] = True
            raise AssertionError("the doomed launch must never be attempted")

        def fake_run(cmd, **kwargs):
            cmd = list(cmd)
            if cmd[:3] == ["docker", "image", "inspect"]:
                return completed(1, "", "Error: No such image")
            return completed(0)

        with tempfile.TemporaryDirectory() as tmp:
            runtime = self.make_runtime(tmp)
            with (
                patch("acp.spawn_agent_process", fake_spawn),
                patch("ai_factory_runtime.runtime.subprocess.run", side_effect=fake_run),
                patch("ai_factory_runtime.runtime.probe_model_capacity", return_value={"ok": True, "skipped": False, "model": "offline-double"}),
            ):
                result = runtime.run_job(actor, EVENT, attempt=1, job_id="fastfail-noscript")
            self.assertFalse(launch_attempted["spawned"], "a doomed launch was attempted")
            self.assertEqual(result.outcome, "image-missing")
            self.assertIn("no repository-owned build script exists", str(result.error))
            final = json.loads((Path(tmp) / "fastfail-noscript.json").read_text(encoding="utf-8"))
            self.assertIsNone(final["image_preflight"]["rebuild"])
            self.assertFalse(final["image_preflight"]["image_present"])

    def test_image_missing_rebuild_timeout_fails_fast(self) -> None:
        """Fast failure: rebuild exceeding its bounded timeout is aborted, never looped."""

        import subprocess as subprocess_module

        actor = self.goose_actor()
        rebuild_count = {"n": 0}

        def fake_run(cmd, **kwargs):
            cmd = list(cmd)
            if cmd and cmd[0] == "bash":
                rebuild_count["n"] += 1
                raise subprocess_module.TimeoutExpired(cmd=cmd, timeout=kwargs.get("timeout"))
            if cmd[:3] == ["docker", "image", "inspect"]:
                return completed(1, "", "Error: No such image")
            return completed(0)

        with tempfile.TemporaryDirectory() as tmp:
            runtime = self.make_runtime(tmp)
            with patch("ai_factory_runtime.runtime.subprocess.run", side_effect=fake_run):
                result = runtime.run_job(actor, EVENT, attempt=1, job_id="fastfail-timeout")
            self.assertEqual(result.outcome, "image-missing")
            self.assertIn("exceeded its bounded timeout", str(result.error))
            self.assertEqual(rebuild_count["n"], 1)

    def test_failure_reason_is_precise_and_actionable(self) -> None:
        """The failure reason distinguishes image custody from ACP failures."""

        actor = self.goose_actor()
        reason = image_missing_failure_reason(actor, {"rebuild": None})
        self.assertIn("absent from the local Docker host", reason)
        self.assertIn("never launched", reason)
        self.assertIn("build-image.sh", reason)
        self.assertNotEqual(reason, "ConnectionError")


if __name__ == "__main__":
    unittest.main()
